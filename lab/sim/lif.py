"""NeuroLab 唯一的 LIF（漏电积分-放电）参考实现。

本模块是 NeuroLab 中唯一允许存在的 LIF 实现：将来的 marimo 页面、网站实验页
与任何分析脚本都只能调用这里，不得再写第二套方程（A6-1 约定）。

## 模型方程

    tau_m * dV/dt = -(V - E_L) + R_m * I_e(t)

- V：膜电位（mV）；t：时间（ms）
- E_L = v_rest：漏电反转电位 / 静息电位（mV）
- tau_m：膜时间常数（ms），tau_m = R_m * C_m
- R_m：膜电阻（MΩ）
- I_e：外加电流（nA）
- 单位约定：1 MΩ × 1 nA = 1 mV，因此代码内无需换算 SI 量纲

## 阈值、重置与不应期

- V < V_th 时按上式演化；一旦 V 达到 V_th 即记为一次放电（spike）；
- 放电瞬间 V 重置为 V_reset，并在 t_ref 内钳制在 V_reset（绝对不应期），
  不应期内不积分、不产生新放电；
- 不应期结束后从 V_reset 继续积分。

## 默认参数来源

默认值取 NEST Simulator `iaf_psc_alpha` 的官方默认参数（2026-11 查阅）：

    E_L = -70 mV, C_m = 250 pF, tau_m = 10 ms, t_ref = 2 ms,
    V_th = -55 mV, V_reset = -70 mV, I_e = 0 pA

由 tau_m = R_m * C_m 推得 R_m = 10 ms / 250 pF = 40 MΩ；重置电位与静息
电位同为 -70 mV 也沿用该默认。

方程、阈值判定、不应期语义与数值方法参考：

- NEST `iaf_psc_alpha` 文档（含 exact integration 说明）：
  https://nest-simulator.readthedocs.io/en/stable/models/iaf_psc_alpha.html
- Rotter S, Diesmann M (1999) Exact simulation of time-invariant linear
  systems with applications to neuronal modeling. Biol Cybern 81:381-402.
  DOI: 10.1007/s004220050570
- Morrison A, Straube S, Plesser H E, Diesmann M (2007) Exact subthreshold
  integration with continuous spike times in discrete time neural network
  simulations. Neural Computation 19(1):47-79.
  DOI: 10.1162/neco.2007.19.1.47

`LIFParams` 中的"护栏范围"只是防止离谱输入（负时间常数、阈值低于静息电位等）
的合理性边界，默认值都落在范围内；它不是对真实神经元的生理普查结论。

## 数值方法

1. 每步内电流视为常量（标量=全程恒定，数组=分段常量），用指数精确解推进：

       V_inf = E_L + R_m * I
       V(t+dt) = V_inf + (V(t) - V_inf) * exp(-dt / tau_m)

   对恒定输入没有截断误差（与 NEST 的 exact integration 同类）。
2. 阈值穿越时刻用解析解回代，不做线性插值：

       t* = t - tau_m * ln((V_th - V_inf) / (V(t) - V_inf))

   因此放电时刻不受时间网格分辨率限制；不应期从 t* 起算，剩余时间继续精确推进。
3. 由于上面两点，恒定电流下数值结果与解析解的差异只剩 float64 舍入，
   测试容限取 1e-9（理由见 docs/LIF_MODEL.md）。

## 已知限制

- 单房室、无适应、无突触动力学、无噪声（这些属于后续工作包）；
- 输入电流按"每步常量"解释，输入变化很快时应减小 dt_ms；
- 不建模 NEST 的 V_min（电位下界）；极端强电流下电位可远低于 V_reset。
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass

import numpy as np

__all__ = [
    "DEFAULT_DT_MS",
    "LIFParams",
    "LIFResult",
    "analytic_isi_ms",
    "analytic_rate_hz",
    "rheobase_current_na",
    "simulate",
    "steady_state_voltage_mv",
]

# 默认时间步长（ms）：取 tau_m（10 ms）的 1/100，足够细，同时 1 s 仿真只需 1 万步。
DEFAULT_DT_MS = 0.1

# 参数护栏范围：只用于拦截离谱输入，不代表生理取值范围（见模块文档）。
_TAU_RANGE_MS = (1.0, 100.0)
_R_M_RANGE_MOHM = (1.0, 1000.0)
_V_REST_RANGE_MV = (-90.0, -40.0)
_V_THRESHOLD_RANGE_MV = (-70.0, -20.0)
_V_RESET_RANGE_MV = (-90.0, -20.0)
_T_REFRACTORY_RANGE_MS = (0.0, 20.0)

# 单个时间步内允许处理的放电次数上限，仅用于防止数值异常导致死循环。
_MAX_SPIKES_PER_STEP = 1000


@dataclass(frozen=True)
class LIFParams:
    """LIF 参数（默认值来自 NEST iaf_psc_alpha，见模块文档）。

    tau_m_ms        膜时间常数（ms），必须 > 0
    r_m_mohm        膜电阻（MΩ），必须 > 0
    v_rest_mv       静息 / 漏电反转电位 E_L（mV）
    v_threshold_mv  放电阈值 V_th（mV），必须高于 v_rest_mv
    v_reset_mv      重置电位（mV），必须低于 v_threshold_mv
    t_refractory_ms 绝对不应期（ms），可为 0
    """

    tau_m_ms: float = 10.0
    r_m_mohm: float = 40.0
    v_rest_mv: float = -70.0
    v_threshold_mv: float = -55.0
    v_reset_mv: float = -70.0
    t_refractory_ms: float = 2.0

    def __post_init__(self) -> None:
        values = {
            "tau_m_ms": self.tau_m_ms,
            "r_m_mohm": self.r_m_mohm,
            "v_rest_mv": self.v_rest_mv,
            "v_threshold_mv": self.v_threshold_mv,
            "v_reset_mv": self.v_reset_mv,
            "t_refractory_ms": self.t_refractory_ms,
        }
        for name, value in values.items():
            if not math.isfinite(value):
                raise ValueError(f"{name} 必须是有限数值，收到 {value!r}")

        self._check_range("tau_m_ms", self.tau_m_ms, _TAU_RANGE_MS)
        self._check_range("r_m_mohm", self.r_m_mohm, _R_M_RANGE_MOHM)
        self._check_range("v_rest_mv", self.v_rest_mv, _V_REST_RANGE_MV)
        self._check_range("v_threshold_mv", self.v_threshold_mv, _V_THRESHOLD_RANGE_MV)
        self._check_range("v_reset_mv", self.v_reset_mv, _V_RESET_RANGE_MV)
        self._check_range("t_refractory_ms", self.t_refractory_ms, _T_REFRACTORY_RANGE_MS)

        if not self.v_rest_mv < self.v_threshold_mv:
            raise ValueError(
                "v_threshold_mv 必须高于 v_rest_mv，否则基强度不为正、模型不会放电："
                f"v_rest_mv={self.v_rest_mv}, v_threshold_mv={self.v_threshold_mv}"
            )
        if not self.v_reset_mv < self.v_threshold_mv:
            raise ValueError(
                "v_reset_mv 必须低于 v_threshold_mv，否则重置后立即再次放电："
                f"v_reset_mv={self.v_reset_mv}, v_threshold_mv={self.v_threshold_mv}"
            )

    @staticmethod
    def _check_range(name: str, value: float, bounds: tuple[float, float]) -> None:
        low, high = bounds
        if not low <= value <= high:
            raise ValueError(
                f"{name}={value} 超出护栏范围 [{low}, {high}]；"
                "如确需越界，请先在 docs/LIF_MODEL.md 记录依据并调整常量"
            )


@dataclass(frozen=True)
class LIFResult:
    """一次仿真的结果（t_ms 与 v_mv 等长，单位为 ms 与 mV）。"""

    params: LIFParams
    t_ms: np.ndarray
    v_mv: np.ndarray
    spike_times_ms: np.ndarray
    dt_ms: float

    @property
    def spike_count(self) -> int:
        """放电次数。"""
        return int(self.spike_times_ms.size)

    @property
    def isi_ms(self) -> np.ndarray:
        """相邻放电的间隔（ms）；不足两次放电时为空数组。"""
        return np.diff(self.spike_times_ms)

    @property
    def mean_rate_hz(self) -> float:
        """按「首个到末个放电」计算的稳态放电率（Hz）；不足两次放电时为 0。

        这样避开首末窗口的边界效应，可与解析稳态放电率直接比较。
        """
        if self.spike_times_ms.size < 2:
            return 0.0
        span_ms = float(self.spike_times_ms[-1] - self.spike_times_ms[0])
        return 1000.0 * (self.spike_times_ms.size - 1) / span_ms


def rheobase_current_na(params: LIFParams) -> float:
    """基强度（rheobase，nA）：使稳态电位恰好达到阈值的最小恒定电流。

    由 E_L + R_m * I = V_th 得 I_rh = (V_th - E_L) / R_m。
    默认参数下为 ( -55 - (-70) ) mV / 40 MΩ = 0.375 nA。
    """
    return (params.v_threshold_mv - params.v_rest_mv) / params.r_m_mohm


def steady_state_voltage_mv(params: LIFParams, current_na: float) -> float:
    """恒定电流下的稳态膜电位 V_inf = E_L + R_m * I（mV）。"""
    return params.v_rest_mv + params.r_m_mohm * float(current_na)


def analytic_isi_ms(params: LIFParams, current_na: float) -> float | None:
    """恒定电流下稳态重复放电的解析 ISI（ms）；不放电时返回 None。

    从 V_reset 开始充电，解 V(t) = V_th：

        V_inf = E_L + R_m * I
        ISI = t_ref + tau_m * ln((V_inf - V_reset) / (V_inf - V_th))

    要求 V_inf > V_th（电流严格大于基强度）；V_inf <= V_th 时永远不到阈值，
    返回 None，而不是返回 inf 或 nan。
    """
    v_inf = steady_state_voltage_mv(params, current_na)
    if v_inf <= params.v_threshold_mv:
        return None
    charge_ms = params.tau_m_ms * math.log(
        (v_inf - params.v_reset_mv) / (v_inf - params.v_threshold_mv)
    )
    return charge_ms + params.t_refractory_ms


def analytic_rate_hz(params: LIFParams, current_na: float) -> float:
    """恒定电流下的解析稳态放电率（Hz）；不放电时为 0.0。"""
    isi = analytic_isi_ms(params, current_na)
    return 0.0 if isi is None else 1000.0 / isi


def simulate(
    params: LIFParams,
    current_na: float | Sequence[float] | np.ndarray,
    *,
    duration_ms: float,
    dt_ms: float = DEFAULT_DT_MS,
    v0_mv: float | None = None,
) -> LIFResult:
    """用精确积分模拟一个 LIF 神经元。

    参数：
        params: LIFParams。
        current_na: 标量表示全程恒定电流；一维数组表示分段常量电流，
            第 k 个值作用于 [t_k, t_k + dt)（单位 nA）。
        duration_ms: 仿真时长（ms），需至少容纳一个时间步。
        dt_ms: 时间步长（ms），默认 0.1；要求 <= tau_m / 10。
        v0_mv: 初始膜电位（mV），默认 v_rest；必须低于阈值。

    返回 LIFResult。参数非法抛 ValueError；数值保护触发抛 RuntimeError。
    """
    if not math.isfinite(duration_ms) or duration_ms <= 0.0:
        raise ValueError(f"duration_ms 必须是正的有限数值，收到 {duration_ms!r}")
    if not math.isfinite(dt_ms) or dt_ms <= 0.0:
        raise ValueError(f"dt_ms 必须是正的有限数值，收到 {dt_ms!r}")
    if dt_ms > params.tau_m_ms / 10.0:
        raise ValueError(
            f"dt_ms={dt_ms} 相对于 tau_m_ms={params.tau_m_ms} 太大；"
            "请使用 <= tau_m / 10 的步长（默认 0.1 ms）"
        )

    n_steps = int(math.floor(duration_ms / dt_ms + 1e-12))
    if n_steps < 1:
        raise ValueError(
            f"duration_ms={duration_ms} 不足一个时间步 dt_ms={dt_ms}；请增大时长或减小步长"
        )
    t_ms = np.arange(n_steps + 1, dtype=float) * dt_ms

    if np.ndim(current_na) == 0:
        currents = np.full(n_steps, float(current_na), dtype=float)
    else:
        currents = np.asarray(current_na, dtype=float)
        if currents.ndim != 1:
            raise ValueError(f"current_na 必须是一维数组或标量，收到 {currents.ndim} 维")
        if currents.size != n_steps:
            raise ValueError(
                f"current_na 长度应为 {n_steps}（与时间步数一致），收到 {currents.size}"
            )
    if not np.all(np.isfinite(currents)):
        raise ValueError("current_na 含 NaN 或 Inf")

    tau_ms = params.tau_m_ms
    r_m_mohm = params.r_m_mohm
    v_rest_mv = params.v_rest_mv
    v_threshold_mv = params.v_threshold_mv
    v_reset_mv = params.v_reset_mv
    t_refractory_ms = params.t_refractory_ms

    v_mv = v_rest_mv if v0_mv is None else float(v0_mv)
    if not math.isfinite(v_mv) or v_mv >= v_threshold_mv:
        raise ValueError(
            f"v0_mv 必须是低于阈值 {v_threshold_mv} mV 的有限数值，收到 {v0_mv!r}"
        )

    v_trace = np.empty(n_steps + 1, dtype=float)
    v_trace[0] = v_mv
    spike_times: list[float] = []
    refractory_until = -math.inf

    for k in range(n_steps):
        t_step_end = float(t_ms[k + 1])
        current = float(currents[k])
        v_inf = v_rest_mv + r_m_mohm * current
        t_cursor = float(t_ms[k])
        guard = 0

        while t_cursor < t_step_end:
            guard += 1
            if guard > _MAX_SPIKES_PER_STEP:
                raise RuntimeError(
                    f"第 {k} 步内放电次数超过保护上限 {_MAX_SPIKES_PER_STEP}；"
                    "请减小 dt_ms 或检查输入电流是否过大"
                )

            # 不应期内电位钳制在 V_reset，直接推进到不应期结束或步末
            if t_cursor < refractory_until:
                t_cursor = min(refractory_until, t_step_end)
                v_mv = v_reset_mv
                if t_cursor >= t_step_end:
                    break

            v_start = v_mv
            dt_eff = t_step_end - t_cursor
            v_end = v_inf + (v_start - v_inf) * math.exp(-dt_eff / tau_ms)

            if v_end < v_threshold_mv:
                v_mv = v_end
                t_cursor = t_step_end
                continue

            # 达到阈值：要求 v_start < V_th < v_inf，才能用解析解回代穿越时刻
            if not (v_start < v_threshold_mv < v_inf):
                raise RuntimeError(
                    "阈值判定出现意外状态："
                    f"v_start={v_start}, v_inf={v_inf}, v_threshold={v_threshold_mv}"
                )
            ratio = (v_threshold_mv - v_inf) / (v_start - v_inf)
            if not 0.0 < ratio < 1.0:
                raise RuntimeError(f"阈值穿越求解失败：ratio={ratio}")
            t_cross = t_cursor - tau_ms * math.log(ratio)
            if not (t_cursor < t_cross <= t_step_end + 1e-12):
                raise RuntimeError(
                    f"阈值穿越时刻越界：t_cross={t_cross}, 区间=[{t_cursor}, {t_step_end}]"
                )

            spike_times.append(t_cross)
            v_mv = v_reset_mv
            refractory_until = t_cross + t_refractory_ms
            t_cursor = t_cross

        v_trace[k + 1] = v_mv

    return LIFResult(
        params=params,
        t_ms=t_ms,
        v_mv=v_trace,
        spike_times_ms=np.asarray(spike_times, dtype=float),
        dt_ms=dt_ms,
    )
