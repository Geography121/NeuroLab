"""LIF 科学计算核心的自动测试（标准库 unittest；不依赖 pytest，不导入 Django）。

运行：
    cd d:\\NeuroLab
    .venv-lab\\Scripts\\python.exe -m unittest discover -s lab/tests -t . -v

分组：
- AnalyticFormulaTest          解析公式本身（基强度、ISI、不放电边界、单调性）；
- SubthresholdBehaviourTest    稳态不超阈值时不放电，轨迹符合解析解；
- SuprathresholdBehaviourTest  超阈值重复放电，ISI / 放电率 / 计数与解析解一致；
- NumericalMethodTest          数值方法性质（步长无关、分段电流、t_ref=0、重置低于静息）；
- ValidationTest               非法输入拒绝、无 NaN/Inf、模块不依赖 Django。

容限说明：
本实现的每步推进（指数精确解）与阈值穿越时刻（解析回代）对恒定电流都无截断
误差，因此与解析解的差异只剩 float64 舍入（实测相对误差约 1e-15）。容限取 1e-9，
既留出约 6 个数量级安全余量，又能抓住真实错误：若改用 0.1 ms 网格上的线性插值，
ISI 误差会达到 1e-3 量级，远超该容限。
"""

import math
import pathlib
import unittest

import numpy as np

from lab.sim import lif as lif_module
from lab.sim.lif import (
    DEFAULT_DT_MS,
    LIFParams,
    analytic_isi_ms,
    analytic_rate_hz,
    rheobase_current_na,
    simulate,
    steady_state_voltage_mv,
)

REL_TOL = 1e-9
ABS_VOLTAGE_TOL_MV = 1e-9


class AnalyticFormulaTest(unittest.TestCase):
    """解析公式：默认参数来自 NEST iaf_psc_alpha（见模块文档）。"""

    def setUp(self) -> None:
        self.params = LIFParams()

    def test_rheobase_is_threshold_offset_over_resistance(self):
        """基强度 = (V_th - E_L) / R_m = 15 mV / 40 MΩ = 0.375 nA。"""
        self.assertAlmostEqual(rheobase_current_na(self.params), 0.375, places=12)
        self.assertAlmostEqual(
            steady_state_voltage_mv(self.params, 0.375), self.params.v_threshold_mv, places=12
        )

    def test_analytic_isi_matches_closed_form(self):
        """I = 0.5 nA 时 V_inf = -50 mV，ISI = tau*ln(20/5) + t_ref = 15.8629... ms。"""
        expected = 10.0 * math.log(20.0 / 5.0) + 2.0
        self.assertAlmostEqual(analytic_isi_ms(self.params, 0.5), expected, places=12)

    def test_analytic_isi_is_none_at_or_below_rheobase(self):
        """稳态不超过阈值时解析 ISI 为 None、放电率为 0，而不是 inf / nan。"""
        self.assertIsNone(analytic_isi_ms(self.params, 0.375))
        self.assertIsNone(analytic_isi_ms(self.params, 0.0))
        self.assertIsNone(analytic_isi_ms(self.params, -0.2))
        self.assertEqual(analytic_rate_hz(self.params, 0.3), 0.0)

    def test_analytic_rate_increases_with_current(self):
        """f-I 曲线在超阈值区间单调递增（LIF 的基本性质）。"""
        currents = [0.4, 0.5, 0.75, 1.0, 2.0]
        rates = [analytic_rate_hz(self.params, current) for current in currents]
        self.assertTrue(all(rate > 0.0 for rate in rates))
        self.assertTrue(all(later > earlier for earlier, later in zip(rates, rates[1:])))


class SubthresholdBehaviourTest(unittest.TestCase):
    """要求 1：稳态电位不超过阈值时，恒定输入下不应放电。"""

    def setUp(self) -> None:
        self.params = LIFParams()

    def test_no_spikes_below_rheobase(self):
        """0 ~ 0.99 倍基强度、持续 2 s 均无放电。"""
        for current in (0.0, 0.1, 0.2, 0.3, 0.37):
            with self.subTest(current_na=current):
                result = simulate(self.params, current, duration_ms=2000.0)
                self.assertEqual(result.spike_count, 0)
                self.assertEqual(result.mean_rate_hz, 0.0)

    def test_membrane_relaxes_to_analytic_steady_state(self):
        """长时间后膜电位收敛到 V_inf = E_L + R_m I，误差 < 1e-9 mV。"""
        current = 0.3
        result = simulate(self.params, current, duration_ms=1000.0)
        expected = steady_state_voltage_mv(self.params, current)
        self.assertAlmostEqual(result.v_mv[-1], expected, delta=ABS_VOLTAGE_TOL_MV)

    def test_voltage_trace_matches_analytic_solution(self):
        """多个时刻的膜电位与 V_inf + (V0 - V_inf) exp(-t/tau) 逐点一致。"""
        current = 0.25
        tau_ms = self.params.tau_m_ms
        v_inf = steady_state_voltage_mv(self.params, current)
        v0 = self.params.v_rest_mv
        result = simulate(self.params, current, duration_ms=100.0)
        for t_check in (0.5, 1.0, 2.0, 5.0, 10.0, 50.0):
            index = int(round(t_check / result.dt_ms))
            expected = v_inf + (v0 - v_inf) * math.exp(-t_check / tau_ms)
            with self.subTest(t_ms=t_check):
                self.assertAlmostEqual(result.v_mv[index], expected, delta=ABS_VOLTAGE_TOL_MV)


class SuprathresholdBehaviourTest(unittest.TestCase):
    """要求 2 与 3：超过基强度应重复放电，且与解析 ISI / 放电率交叉校验。"""

    def setUp(self) -> None:
        self.params = LIFParams()

    def test_repetitive_firing_above_rheobase(self):
        """0.5 nA（1.33 倍基强度）在 500 ms 内应稳定重复放电。"""
        result = simulate(self.params, 0.5, duration_ms=500.0)
        self.assertGreaterEqual(result.spike_count, 30)
        self.assertTrue(np.all(np.diff(result.spike_times_ms) > 0.0))

    def test_first_spike_time_matches_analytic(self):
        """从静息电位起，首个放电时刻由同一解析式给出。"""
        current = 1.0
        v_inf = steady_state_voltage_mv(self.params, current)
        expected = self.params.tau_m_ms * math.log(
            (v_inf - self.params.v_rest_mv) / (v_inf - self.params.v_threshold_mv)
        )
        result = simulate(self.params, current, duration_ms=100.0)
        self.assertAlmostEqual(result.spike_times_ms[0], expected, delta=REL_TOL * expected)

    def test_isi_matches_analytic_for_several_currents(self):
        """5 个电流下，所有 ISI 与解析式的最大相对误差 < 1e-9。"""
        for current in (0.4, 0.5, 0.75, 1.0, 2.0):
            with self.subTest(current_na=current):
                expected = analytic_isi_ms(self.params, current)
                result = simulate(self.params, current, duration_ms=1000.0)
                self.assertGreater(result.isi_ms.size, 10)
                relative_error = np.abs(result.isi_ms - expected) / expected
                self.assertLess(float(relative_error.max()), REL_TOL)

    def test_mean_rate_matches_analytic(self):
        """首末放电之间的平均放电率与解析稳态放电率一致（相对误差 < 1e-9）。"""
        for current in (0.5, 1.0, 2.0):
            with self.subTest(current_na=current):
                expected = analytic_rate_hz(self.params, current)
                result = simulate(self.params, current, duration_ms=1000.0)
                self.assertGreater(result.spike_count, 2)
                self.assertAlmostEqual(result.mean_rate_hz / expected, 1.0, delta=REL_TOL)

    def test_spike_count_matches_analytic_prediction(self):
        """窗口内放电次数与解析预测完全一致（由首个放电时刻 + 恒定 ISI 推出）。"""
        for current, duration_ms in ((0.5, 1000.0), (0.75, 500.0), (2.0, 300.0)):
            with self.subTest(current_na=current, duration_ms=duration_ms):
                isi_ms = analytic_isi_ms(self.params, current)
                v_inf = steady_state_voltage_mv(self.params, current)
                first_spike_ms = self.params.tau_m_ms * math.log(
                    (v_inf - self.params.v_rest_mv) / (v_inf - self.params.v_threshold_mv)
                )
                predicted = int(math.floor((duration_ms - first_spike_ms) / isi_ms + 1e-12)) + 1
                result = simulate(self.params, current, duration_ms=duration_ms)
                self.assertEqual(result.spike_count, predicted)

    def test_refractory_period_is_clamped_to_reset(self):
        """放电后 t_ref 内的采样点电位等于 V_reset，且 ISI 不小于 t_ref。"""
        current = 1.0
        result = simulate(self.params, current, duration_ms=300.0)
        self.assertGreater(result.spike_count, 5)
        for spike_ms in result.spike_times_ms[:5]:
            probe_ms = spike_ms + self.params.t_refractory_ms / 2.0
            index = int(np.searchsorted(result.t_ms, probe_ms, side="right") - 1)
            with self.subTest(spike_ms=spike_ms):
                self.assertAlmostEqual(
                    result.v_mv[index], self.params.v_reset_mv, delta=ABS_VOLTAGE_TOL_MV
                )
        self.assertTrue(np.all(result.isi_ms >= self.params.t_refractory_ms))


class NumericalMethodTest(unittest.TestCase):
    """数值方法性质：精确格式应给出与 dt 无关的放电时刻。"""

    def setUp(self) -> None:
        self.params = LIFParams()

    def test_spike_times_are_independent_of_dt(self):
        """dt = 0.1 ms 与 0.001 ms 的放电时刻一致到 1e-9 ms。

        指数精确解 + 解析穿越时刻对恒定电流没有截断误差，所以结果不应随 dt 漂移；
        这条测试同时防止以后有人把穿越时刻改成线性插值（那样会随 dt 产生 O(dt) 偏差）。
        """
        coarse = simulate(self.params, 0.75, duration_ms=200.0, dt_ms=0.1)
        fine = simulate(self.params, 0.75, duration_ms=200.0, dt_ms=1e-3)
        shared = min(coarse.spike_count, fine.spike_count)
        self.assertGreater(shared, 5)
        self.assertTrue(
            np.allclose(
                coarse.spike_times_ms[:shared],
                fine.spike_times_ms[:shared],
                rtol=0.0,
                atol=1e-9,
            )
        )

    def test_constant_array_current_matches_scalar(self):
        """全程恒定的数组电流应与标量电流给出相同结果。"""
        duration_ms = 200.0
        n_steps = int(round(duration_ms / DEFAULT_DT_MS))
        scalar = simulate(self.params, 0.75, duration_ms=duration_ms)
        array = simulate(self.params, np.full(n_steps, 0.75), duration_ms=duration_ms)
        self.assertEqual(scalar.spike_count, array.spike_count)
        self.assertTrue(
            np.allclose(scalar.spike_times_ms, array.spike_times_ms, rtol=0.0, atol=1e-12)
        )
        self.assertTrue(np.allclose(scalar.v_mv, array.v_mv, rtol=0.0, atol=1e-12))

    def test_zero_refractory_matches_analytic(self):
        """t_ref = 0 时同样满足解析 ISI（覆盖无不应期分支）。"""
        params = LIFParams(t_refractory_ms=0.0)
        for current in (0.5, 1.0):
            with self.subTest(current_na=current):
                expected = analytic_isi_ms(params, current)
                result = simulate(params, current, duration_ms=300.0)
                self.assertGreater(result.isi_ms.size, 5)
                relative_error = np.abs(result.isi_ms - expected) / expected
                self.assertLess(float(relative_error.max()), REL_TOL)

    def test_reset_below_rest_is_supported(self):
        """V_reset 可低于静息电位；除首个 ISI 外均应与解析式一致。"""
        params = LIFParams(v_reset_mv=-60.0, t_refractory_ms=1.0)
        expected = analytic_isi_ms(params, 1.0)
        result = simulate(params, 1.0, duration_ms=300.0)
        self.assertGreater(result.isi_ms.size, 5)
        relative_error = np.abs(result.isi_ms[1:] - expected) / expected
        self.assertLess(float(relative_error.max()), REL_TOL)


class ValidationTest(unittest.TestCase):
    """边界防护：非法参数与输入必须显式报错，不能静默给出错误结果。"""

    def test_invalid_params_are_rejected(self):
        with self.assertRaises(ValueError):
            LIFParams(tau_m_ms=0.0)
        with self.assertRaises(ValueError):
            LIFParams(r_m_mohm=0.0)
        with self.assertRaises(ValueError):
            LIFParams(v_threshold_mv=-70.0)
        with self.assertRaises(ValueError):
            LIFParams(v_reset_mv=-50.0)
        with self.assertRaises(ValueError):
            LIFParams(tau_m_ms=float("nan"))
        with self.assertRaises(ValueError):
            LIFParams(t_refractory_ms=-1.0)

    def test_invalid_run_arguments_are_rejected(self):
        params = LIFParams()
        with self.assertRaises(ValueError):
            simulate(params, 0.5, duration_ms=0.0)
        with self.assertRaises(ValueError):
            simulate(params, 0.5, duration_ms=10.0, dt_ms=2.0)
        with self.assertRaises(ValueError):
            simulate(params, 0.5, duration_ms=10.0, v0_mv=-50.0)
        with self.assertRaises(ValueError):
            simulate(params, np.zeros(3), duration_ms=10.0)
        with self.assertRaises(ValueError):
            simulate(params, 0.5, duration_ms=10.0, dt_ms=float("inf"))
        with self.assertRaises(ValueError):
            simulate(params, float("nan"), duration_ms=10.0)

    def test_trace_contains_no_nan_or_inf(self):
        result = simulate(LIFParams(), 0.5, duration_ms=200.0)
        self.assertTrue(np.all(np.isfinite(result.t_ms)))
        self.assertTrue(np.all(np.isfinite(result.v_mv)))
        self.assertTrue(np.all(np.isfinite(result.spike_times_ms)))

    def test_module_does_not_depend_on_django(self):
        """lab/sim 属于实验环境，源码中不得出现 Django 导入（D36 隔离约定）。"""
        source = pathlib.Path(lif_module.__file__).read_text(encoding="utf-8").lower()
        self.assertNotIn("import django", source)
        self.assertNotIn("from django", source)


if __name__ == "__main__":
    unittest.main()
