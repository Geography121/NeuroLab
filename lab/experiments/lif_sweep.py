"""P2-1：LIF 一维 `current_na` 扫描（f-I Sweep）。

本模块只做一件事：固定 LIF 模型与其他条件，只系统改变 `current_na`，
逐点调用 `lab.sim.lif.simulate` 得到 summary，画出 f-I 曲线，并把结果保存成
一条不可覆盖、可复查的 Sweep 记录：

    data/sweeps/<sweep-id>/
    ├─ sweep.json      记录（最后写入，存在即代表完整）
    └─ fi_curve.png    f-I 图

科学量只调用现有 API（`simulate`、`LIFResult.mean_rate_hz`、`analytic_rate_hz`、
`rheobase_current_na`），不复制解析公式、不写第二套 LIF，也不 import Django。
`lab/experiments/lif_run.py` 的 Run schema 与 verify 语义不变；Sweep 不自动
为扫描点创建 Run。

rate 语义（与 `NeuroLab_v03_Plan.md` §12 一致）：

- `window_rate_hz = 1000 * spike_count / duration_ms`，任何 spike 数都可计算；
- `steady_state_rate_hz` 直接取 `LIFResult.mean_rate_hz`，**只在 `ok` 时写数值**，
  不足 2 spike 时为 `null`，不写 0.0 冒充稳态；
- `analytic_rate_hz` 直接调用 `lab.sim.lif.analytic_rate_hz`；
- `rate_status`：0 spike → `no_spike`；1 spike → `insufficient_spikes`；≥2 → `ok`。

命令行（必须用 `.venv-lab`，不要用网站环境 `.venv`）：

    cd d:\\NeuroLab
    .\\.venv-lab\\Scripts\\python.exe -m lab.experiments.lif_sweep run --grid 0.0:1.0:0.05
    .\\.venv-lab\\Scripts\\python.exe -m lab.experiments.lif_sweep verify data\\sweeps\\<sweep-id>

字段、摘要算法与失败语义见 `docs/SWEEP_RECORD.md`。
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import platform
import re
import secrets
import shutil
import struct
import sys
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import matplotlib
import numpy as np

from lab.sim.lif import (
    DEFAULT_DT_MS,
    LIFParams,
    LIFResult,
    analytic_rate_hz,
    rheobase_current_na,
    simulate,
)

__all__ = [
    "CURRENT_DECIMALS",
    "DEFAULT_SWEEPS_ROOT",
    "LIFSweepRecord",
    "MAX_ABSOLUTE_CURRENT_NA",
    "MAX_GRID_POINTS",
    "MAX_TOTAL_STEPS",
    "MODEL_ID",
    "MODEL_IMPLEMENTATION",
    "MODEL_SCIENCE_REVISION",
    "RATE_STATUS_INSUFFICIENT",
    "RATE_STATUS_NO_SPIKE",
    "RATE_STATUS_OK",
    "SWEEP_FIGURE_NAME",
    "SWEEP_JSON_NAME",
    "SWEEP_SCHEMA_VERSION",
    "SweepExistsError",
    "SweepFormatError",
    "SweepVerificationReport",
    "create_lif_sweep",
    "current_grid_from_expression",
    "main",
    "validate_current_grid",
    "verify_lif_sweep",
]

SWEEP_SCHEMA_VERSION = "neurolab.sweep/1"

MODEL_ID = "lif"
MODEL_NAME = "漏电积分-放电（LIF）"
MODEL_IMPLEMENTATION = "lab.sim.lif"
# 方程最后一次通过科学验收的工作包；实际代码版本以 source_sha256 为准。
MODEL_SCIENCE_REVISION = "A6-1"

SCANNED_PARAMETER_NAME = "current_na"
SCANNED_PARAMETER_UNIT = "nA"

RATE_STATUS_NO_SPIKE = "no_spike"
RATE_STATUS_INSUFFICIENT = "insufficient_spikes"
RATE_STATUS_OK = "ok"
_RATE_STATUSES = (RATE_STATUS_NO_SPIKE, RATE_STATUS_INSUFFICIENT, RATE_STATUS_OK)

# 默认保护常量：只用于拦截误输的巨大网格，不是对外承诺的协议。
# 具体数值同时写进 docs/SWEEP_RECORD.md，并由测试覆盖。
MAX_GRID_POINTS = 100
MAX_TOTAL_STEPS = 2_000_000
MAX_ABSOLUTE_CURRENT_NA = 10.0
CURRENT_DECIMALS = 12

_REPO_ROOT = Path(__file__).resolve().parents[2]
_MODEL_SOURCE_PATH = _REPO_ROOT / "lab" / "sim" / "lif.py"
DEFAULT_SWEEPS_ROOT = _REPO_ROOT / "data" / "sweeps"

_SWEEP_ID_RE = re.compile(r"^[0-9]{8}T[0-9]{12}Z-[0-9a-f]{8}$")
_MAX_SWEEP_ID_ATTEMPTS = 5

_FIGURE_WIDTH_IN = 7.2
_FIGURE_HEIGHT_IN = 4.2
_FIGURE_DPI = 150
_FIGURE_WIDTH_PX = int(round(_FIGURE_WIDTH_IN * _FIGURE_DPI))
_FIGURE_HEIGHT_PX = int(round(_FIGURE_HEIGHT_IN * _FIGURE_DPI))
_FIGURE_X_SAMPLES = 400

SWEEP_JSON_NAME = "sweep.json"
SWEEP_FIGURE_NAME = "fi_curve.png"


class SweepExistsError(FileExistsError):
    """目标 Sweep 目录已存在；调用方必须使用新的 sweep-id，绝不覆盖旧记录。"""


class SweepFormatError(ValueError):
    """Sweep 记录缺失、JSON 结构不对或字段无法重建。"""


@dataclass(frozen=True)
class LIFSweepRecord:
    """一条成功保存的 f-I Sweep。

    sweep_dir 只有在全部产物写完并完成重命名后才存在；sweep_json 是完整标记。
    """

    sweep_id: str
    sweep_dir: Path
    sweep_json: Path
    figure_png: Path
    spec_sha256: str
    result_sha256: str
    n_points: int
    spike_counts: tuple[int, ...]
    rate_statuses: tuple[str, ...]


@dataclass(frozen=True)
class SweepVerificationReport:
    """`verify_lif_sweep` 的逐项检查结果；全部通过时 ok 为 True。"""

    sweep_id: str
    sweep_dir: Path
    checks: dict[str, bool]
    errors: tuple[str, ...] = ()

    @property
    def ok(self) -> bool:
        return bool(self.checks) and all(self.checks.values())

    @property
    def failed_checks(self) -> tuple[str, ...]:
        return tuple(name for name, passed in self.checks.items() if not passed)


# ---------------------------------------------------------------------------
# 基础设施：时间、sweep-id、哈希、JSON
# ---------------------------------------------------------------------------


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _as_utc(value: datetime | None) -> datetime:
    if value is None:
        return _utc_now()
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("created_at 必须是带时区的 datetime（推荐 datetime.now(timezone.utc)）")
    return value.astimezone(timezone.utc)


def _iso_utc(value: datetime) -> str:
    return value.isoformat(timespec="microseconds").replace("+00:00", "Z")


def _new_sweep_id(now: datetime) -> str:
    """UTC 时间戳（微秒）+ 8 位随机后缀；后缀只用于目录唯一性，不参与计算。"""

    stamp = now.strftime("%Y%m%dT%H%M%S%fZ")
    return f"{stamp}-{secrets.token_hex(4)}"


def _validate_sweep_id(sweep_id: str) -> None:
    if not isinstance(sweep_id, str) or not _SWEEP_ID_RE.fullmatch(sweep_id):
        raise ValueError(
            "sweep_id 必须形如 20261110T123456123456Z-1a2b3c4d"
            "（UTC 时间戳 + 8 位小写十六进制）"
        )


def _choose_sweep_id(now: datetime, sweeps_root: Path) -> str:
    for _ in range(_MAX_SWEEP_ID_ATTEMPTS):
        candidate = _new_sweep_id(now)
        if not (sweeps_root / candidate).exists():
            return candidate
    raise RuntimeError(
        f"连续 {_MAX_SWEEP_ID_ATTEMPTS} 次生成的 sweep-id 都已存在；"
        f"请检查 {sweeps_root} 是否有异常"
    )


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _sha256_bytes(payload: bytes) -> str:
    return hashlib.sha256(payload).hexdigest()


def _canonical_json_bytes(payload: Any) -> bytes:
    return json.dumps(
        payload,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    ).encode("utf-8")


def _write_json(path: Path, payload: Any, *, indent: int | None) -> None:
    text = json.dumps(
        payload,
        ensure_ascii=False,
        indent=indent,
        separators=(",", ": ") if indent is not None else (",", ":"),
        allow_nan=False,
    )
    with path.open("w", encoding="utf-8", newline="\n") as handle:
        handle.write(text)
        handle.write("\n")


def _reject_json_constant(value: str) -> None:
    raise ValueError(f"JSON 中不允许 {value}（结果必须是有限数值）")


def _read_json(path: Path) -> Any:
    try:
        with path.open("r", encoding="utf-8") as handle:
            return json.load(handle, parse_constant=_reject_json_constant)
    except FileNotFoundError as exc:
        raise SweepFormatError(f"缺少文件：{path}") from exc
    except UnicodeDecodeError as exc:
        raise SweepFormatError(f"{path} 不是 UTF-8 文本：{exc}") from exc
    except json.JSONDecodeError as exc:
        raise SweepFormatError(f"{path} 不是合法 JSON：{exc}") from exc
    except ValueError as exc:
        raise SweepFormatError(f"{path} 含非法数值：{exc}") from exc


def _require_mapping(value: Any, label: str) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise SweepFormatError(f"{label} 必须是 JSON 对象，实际是 {type(value).__name__}")
    return value


def _require_list(value: Any, label: str) -> list[Any]:
    if not isinstance(value, list):
        raise SweepFormatError(f"{label} 必须是 JSON 数组，实际是 {type(value).__name__}")
    return value


def _require_number(value: Any, label: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise SweepFormatError(f"{label} 必须是数值，实际是 {value!r}")
    number = float(value)
    if not math.isfinite(number):
        raise SweepFormatError(f"{label} 必须是有限数值，实际是 {value!r}")
    return number


def _require_int(value: Any, label: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise SweepFormatError(f"{label} 必须是整数，实际是 {value!r}")
    return int(value)


def _require_text(value: Any, label: str) -> str:
    if not isinstance(value, str):
        raise SweepFormatError(f"{label} 必须是字符串，实际是 {value!r}")
    return value


def _number_array(values: Any, label: str) -> np.ndarray:
    items = _require_list(values, label)
    return np.asarray(
        [_require_number(item, f"{label}[]") for item in items], dtype=float
    )


def _png_dimensions(path: Path) -> tuple[int, int]:
    with path.open("rb") as handle:
        header = handle.read(24)
    if len(header) < 24 or not header.startswith(b"\x89PNG\r\n\x1a\n"):
        raise SweepFormatError(f"{path} 不是 PNG 文件")

    width, height = struct.unpack(">II", header[16:24])
    return int(width), int(height)


# ---------------------------------------------------------------------------
# 输入网格：校验与表达式解析
# ---------------------------------------------------------------------------


def _normalize_current(value: Any) -> float:
    """把输入电流规范化为 12 位小数的有限浮点数。"""

    if isinstance(value, bool) or isinstance(value, (str, bytes)):
        raise ValueError(f"current_na 必须是数值，收到 {value!r}")
    try:
        current = float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"current_na 必须是数值，收到 {value!r}") from exc
    if not math.isfinite(current):
        raise ValueError(f"current_na 必须是有限数值，收到 {value!r}")
    normalized = round(current, CURRENT_DECIMALS)
    return 0.0 if normalized == 0.0 else normalized


def _step_count(duration_ms: float, dt_ms: float) -> int:
    duration = float(duration_ms)
    dt = float(dt_ms)
    if not math.isfinite(duration) or duration <= 0.0:
        raise ValueError(f"duration_ms 必须是正的有限数值，收到 {duration_ms!r}")
    if not math.isfinite(dt) or dt <= 0.0:
        raise ValueError(f"dt_ms 必须是正的有限数值，收到 {dt_ms!r}")
    n_steps = int(math.floor(duration / dt + 1e-12))
    if n_steps < 1:
        raise ValueError(
            f"duration_ms={duration} 不足一个时间步 dt_ms={dt}；请增大时长或减小步长"
        )
    return n_steps


def validate_current_grid(
    values: Iterable[Any],
    *,
    duration_ms: float,
    dt_ms: float,
    max_points: int = MAX_GRID_POINTS,
    max_total_steps: int = MAX_TOTAL_STEPS,
    max_abs_current_na: float = MAX_ABSOLUTE_CURRENT_NA,
) -> tuple[float, ...]:
    """校验并规范化一维 `current_na` 网格，返回 12 位小数的递增元组。

    规则（够用即可，不做通用扫描语言）：非空、全部为有限数值、归一后严格递增
    （同时拒绝重复点与乱序）、`|I| <= max_abs_current_na`、点数与总步数有上限。
    任何一条不满足都抛 `ValueError`，调用方不得在此之前创建任何目录。
    """

    if values is None:
        raise ValueError("电流网格不能为空；请提供至少一个 current_na 数值")
    try:
        raw = list(values)
    except TypeError as exc:
        raise ValueError("电流网格必须是数值序列，例如 [0.0, 0.1, 0.2]") from exc
    if not raw:
        raise ValueError("电流网格不能为空；请提供至少一个 current_na 数值")

    normalized = tuple(_normalize_current(value) for value in raw)

    for previous, current in zip(normalized, normalized[1:]):
        if current == previous:
            raise ValueError(
                f"电流网格含重复点 {current}（按 {CURRENT_DECIMALS} 位小数归一后判断）；"
                "请去掉重复值"
            )
        if current < previous:
            raise ValueError(
                f"电流网格必须严格递增：{current} 出现在 {previous} 之后；请按从小到大排列"
            )

    for current in normalized:
        if abs(current) > max_abs_current_na:
            raise ValueError(
                f"电流 {current} nA 超出保守窗口 |I| <= {max_abs_current_na} nA；"
                "如确需越界，请先在 docs/SWEEP_RECORD.md 记录依据并调整常量"
            )

    if len(normalized) > max_points:
        raise ValueError(
            f"电流网格点数 {len(normalized)} 超过上限 {max_points}；请增大步长或缩小区间"
        )

    n_steps = _step_count(duration_ms, dt_ms)
    total_steps = len(normalized) * n_steps
    if total_steps > max_total_steps:
        raise ValueError(
            f"电流网格总步数 {len(normalized)} × {n_steps} = {total_steps} "
            f"超过上限 {max_total_steps}；请减少点数、缩短时长或增大 dt_ms"
        )

    return normalized


def current_grid_from_expression(
    expression: str,
    *,
    duration_ms: float,
    dt_ms: float,
    max_points: int = MAX_GRID_POINTS,
    max_total_steps: int = MAX_TOTAL_STEPS,
    max_abs_current_na: float = MAX_ABSOLUTE_CURRENT_NA,
) -> tuple[float, ...]:
    """把 `start:stop:step` 网格表达式展开为数值元组（含端点）。

    例：`0.1:1.0:0.05` → 0.1、0.15、…、1.0。展开结果交给
    `validate_current_grid` 校验，和 Python 接口走同一套规则。
    """

    if not isinstance(expression, str):
        raise ValueError(f"电流网格表达式必须是字符串，收到 {expression!r}")
    parts = [part.strip() for part in expression.split(":")]
    if len(parts) != 3 or any(part == "" for part in parts):
        raise ValueError(
            f"电流网格表达式必须形如 start:stop:step（例如 0.1:1.0:0.05），收到 {expression!r}"
        )
    try:
        start, stop, step = (float(part) for part in parts)
    except ValueError as exc:
        raise ValueError(f"电流网格表达式含非数值：{expression!r}") from exc
    for label, value in (("起点", start), ("终点", stop), ("步长", step)):
        if not math.isfinite(value):
            raise ValueError(f"电流网格表达式的{label}必须是有限数值：{expression!r}")
    if step <= 0.0:
        raise ValueError(f"电流网格步长必须为正数，收到 {step}")
    if stop < start:
        raise ValueError(f"电流网格终点 {stop} 不能小于起点 {start}")

    # 先用浮点估算点数并拦截巨大网格，避免误输时先展开出百万个元素。
    estimate = int(math.floor((stop - start) / step + 1e-9)) + 1
    if estimate > max_points:
        raise ValueError(
            f"电流网格表达式将展开为 {estimate} 点，超过上限 {max_points}；"
            "请增大步长或缩小区间"
        )

    values = [
        round(start + index * step, CURRENT_DECIMALS) for index in range(estimate)
    ]
    while len(values) > 1 and values[-1] > stop + 1e-9:
        values.pop()
    return validate_current_grid(
        values,
        duration_ms=duration_ms,
        dt_ms=dt_ms,
        max_points=max_points,
        max_total_steps=max_total_steps,
        max_abs_current_na=max_abs_current_na,
    )


# ---------------------------------------------------------------------------
# 逐点 summary 与摘要
# ---------------------------------------------------------------------------


def _rate_status_for(spike_count: int) -> str:
    """由 spike 数决定 rate_status；三者必须严格一致，verify 会据此复检。"""

    if spike_count <= 0:
        return RATE_STATUS_NO_SPIKE
    if spike_count == 1:
        return RATE_STATUS_INSUFFICIENT
    return RATE_STATUS_OK


def _parameters_dict(params: LIFParams) -> dict[str, float]:
    return {
        "tau_m_ms": float(params.tau_m_ms),
        "r_m_mohm": float(params.r_m_mohm),
        "v_rest_mv": float(params.v_rest_mv),
        "v_threshold_mv": float(params.v_threshold_mv),
        "v_reset_mv": float(params.v_reset_mv),
        "t_refractory_ms": float(params.t_refractory_ms),
    }


def _point_payload(
    params: LIFParams,
    current_na: float,
    result: LIFResult,
    duration_ms: float,
) -> dict[str, Any]:
    """从一个 `LIFResult` 派生一个扫描点的 summary。

    `steady_state_rate_hz` 只在 `ok`（≥2 spike）时取 `LIFResult.mean_rate_hz`；
    不足 2 spike 时写 `null`，绝不写 0.0 冒充稳态 0 Hz。
    """

    spike_count = int(result.spike_count)
    status = _rate_status_for(spike_count)
    return {
        "current_na": float(current_na),
        "spike_count": spike_count,
        "window_rate_hz": float(1000.0 * spike_count / duration_ms),
        "steady_state_rate_hz": (
            float(result.mean_rate_hz) if status == RATE_STATUS_OK else None
        ),
        "rate_status": status,
        "analytic_rate_hz": float(analytic_rate_hz(params, current_na)),
    }


def _simulate_grid(
    params: LIFParams,
    values: Sequence[float],
    *,
    duration_ms: float,
    dt_ms: float,
    v0_mv: float,
) -> list[dict[str, Any]]:
    """逐点调用唯一的 LIF 实现；不复制方程，也不做每点重复仿真。"""

    points: list[dict[str, Any]] = []
    for current in values:
        result = simulate(params, current, duration_ms=duration_ms, dt_ms=dt_ms, v0_mv=v0_mv)
        points.append(_point_payload(params, current, result, duration_ms))
    return points


def _spec_payload(
    *,
    params: LIFParams,
    values: Sequence[float],
    duration_ms: float,
    dt_ms: float,
    initial_voltage_mv: float,
    source_sha256: str,
) -> dict[str, Any]:
    """决定整条 Sweep 数值结果的全部输入；用于 spec_sha256 与复现核对。"""

    return {
        "model": {
            "id": MODEL_ID,
            "implementation": MODEL_IMPLEMENTATION,
            "source_sha256": source_sha256,
        },
        "parameters": _parameters_dict(params),
        "simulation": {
            "duration_ms": float(duration_ms),
            "dt_ms": float(dt_ms),
            "v0_mv": float(initial_voltage_mv),
        },
        "input": {
            "kind": "constant",
            "stochastic": False,
            "seed": None,
        },
        "scanned_parameter": {
            "name": SCANNED_PARAMETER_NAME,
            "unit": SCANNED_PARAMETER_UNIT,
            "values": [float(value) for value in values],
        },
    }


def _spec_sha256(payload: dict[str, Any]) -> str:
    return _sha256_bytes(_canonical_json_bytes(payload))


def _points_sha256(points: Sequence[dict[str, Any]]) -> str:
    """结果摘要：`neurolab.sweep.points/1` 前缀 + points[] 的规范化 JSON。"""

    digest = hashlib.sha256()
    digest.update(b"neurolab.sweep.points/1\x00")
    digest.update(_canonical_json_bytes(list(points)))
    return digest.hexdigest()


def _model_source_display_path() -> str:
    try:
        return _MODEL_SOURCE_PATH.relative_to(_REPO_ROOT).as_posix()
    except ValueError:
        return _MODEL_SOURCE_PATH.name


def _environment_payload() -> dict[str, str]:
    return {
        "python": platform.python_version(),
        "numpy": str(np.__version__),
        "matplotlib": str(matplotlib.__version__),
        "platform": platform.platform(),
    }


# ---------------------------------------------------------------------------
# f-I 图
# ---------------------------------------------------------------------------


def _write_figure_png(
    path: Path,
    *,
    points: Sequence[dict[str, Any]],
    params: LIFParams,
    grid: Sequence[float],
    duration_ms: float,
    dt_ms: float,
    sweep_id: str,
    source_sha256: str,
) -> None:
    """绘制 f-I 曲线；页脚与 PNG 元数据都带 sweep_id。

    主语义：`ok` 点的数值稳态放电率（实心标记 + 连线）与解析放电率曲线（实线）。
    `no_spike` / `insufficient_spikes` 只画在 y=0 附近的空心标记，不连线。
    """

    from matplotlib.backends.backend_agg import FigureCanvasAgg
    from matplotlib.figure import Figure

    old_fonts = list(matplotlib.rcParams["font.sans-serif"])
    old_minus = bool(matplotlib.rcParams["axes.unicode_minus"])
    matplotlib.rcParams["font.sans-serif"] = [
        "Microsoft YaHei",
        "SimHei",
        "DejaVu Sans",
    ]
    matplotlib.rcParams["axes.unicode_minus"] = False
    try:
        fig = Figure(figsize=(_FIGURE_WIDTH_IN, _FIGURE_HEIGHT_IN), dpi=_FIGURE_DPI)
        FigureCanvasAgg(fig)
        ax = fig.add_subplot(1, 1, 1)

        currents = np.asarray(grid, dtype=float)
        span = float(currents[-1] - currents[0]) if currents.size > 1 else 0.0
        pad = max(0.05, 0.08 * span)
        x_min = float(currents[0] - pad)
        x_max = float(currents[-1] + pad)
        rheobase = float(rheobase_current_na(params))

        xs = np.linspace(x_min, x_max, _FIGURE_X_SAMPLES)
        analytic = np.asarray(
            [analytic_rate_hz(params, float(x)) for x in xs], dtype=float
        )
        ax.plot(xs, analytic, color="#1d4ed8", linewidth=1.3, label="解析放电率")

        ok_points = [p for p in points if p["rate_status"] == RATE_STATUS_OK]
        if ok_points:
            ax.plot(
                [p["current_na"] for p in ok_points],
                [p["steady_state_rate_hz"] for p in ok_points],
                color="#dc2626",
                linewidth=1.0,
                marker="o",
                markersize=5.0,
                label=f"数值稳态放电率（{len(ok_points)} 点）",
            )

        no_spike_points = [
            p for p in points if p["rate_status"] == RATE_STATUS_NO_SPIKE
        ]
        if no_spike_points:
            ax.plot(
                [p["current_na"] for p in no_spike_points],
                [0.0] * len(no_spike_points),
                linestyle="none",
                marker="s",
                markersize=5.5,
                markerfacecolor="none",
                markeredgecolor="#6b7280",
                label="0 spike（不参与趋势）",
            )

        one_spike_points = [
            p for p in points if p["rate_status"] == RATE_STATUS_INSUFFICIENT
        ]
        if one_spike_points:
            ax.plot(
                [p["current_na"] for p in one_spike_points],
                [0.0] * len(one_spike_points),
                linestyle="none",
                marker="^",
                markersize=6.0,
                markerfacecolor="none",
                markeredgecolor="#d97706",
                label="1 spike（稳态率不适用）",
            )

        ax.axhline(0.0, color="#9ca3af", linewidth=0.6)

        rates: list[float] = [
            float(p["steady_state_rate_hz"]) for p in ok_points
        ]
        rates.extend(float(value) for value in analytic[np.isfinite(analytic)])
        y_max = max([1.0] + rates) * 1.12
        ax.set_ylim(-0.04 * y_max, y_max)

        if x_min <= rheobase <= x_max:
            ax.axvline(rheobase, color="#6b7280", linestyle="--", linewidth=0.9)
            ax.annotate(
                f"基强度 {rheobase:.3f} nA",
                xy=(rheobase, y_max * 0.98),
                xytext=(4, 0),
                textcoords="offset points",
                fontsize=8,
                color="#374151",
                rotation=90,
                va="top",
            )

        ax.set_xlim(x_min, x_max)
        ax.set_xlabel("注入电流 I（nA）")
        ax.set_ylabel("放电率 f（Hz）")
        ax.set_title(
            f"LIF f-I 曲线 — 扫描 current_na（{len(points)} 点）", fontsize=10
        )
        ax.grid(alpha=0.25)
        ax.legend(loc="upper left", fontsize=8, frameon=False)

        counts = {
            status: sum(1 for p in points if p["rate_status"] == status)
            for status in _RATE_STATUSES
        }
        fig.text(
            0.005,
            0.005,
            f"sweep_id: {sweep_id}  |  duration: {duration_ms:g} ms  |  "
            f"dt: {dt_ms:g} ms  |  lif.py sha256: {source_sha256[:12]}  |  "
            f"0 spike: {counts[RATE_STATUS_NO_SPIKE]}, "
            f"1 spike: {counts[RATE_STATUS_INSUFFICIENT]}, "
            f"ok: {counts[RATE_STATUS_OK]}",
            fontsize=6.5,
            color="#4b5563",
        )
        fig.subplots_adjust(left=0.10, right=0.98, top=0.90, bottom=0.18)
        fig.savefig(
            path,
            format="png",
            dpi=_FIGURE_DPI,
            metadata={
                "Software": "NeuroLab P2-1",
                "Title": "LIF f-I curve",
                "Description": (
                    f"sweep_id={sweep_id}; model=lif; scanned=current_na; "
                    f"source_sha256={source_sha256}"
                ),
            },
        )
    finally:
        matplotlib.rcParams["font.sans-serif"] = old_fonts
        matplotlib.rcParams["axes.unicode_minus"] = old_minus


# ---------------------------------------------------------------------------
# 记录与创建
# ---------------------------------------------------------------------------


def _build_sweep_document(
    *,
    sweep_id: str,
    created_at: datetime,
    params: LIFParams,
    grid: Sequence[float],
    duration_ms: float,
    dt_ms: float,
    initial_voltage_mv: float,
    points: Sequence[dict[str, Any]],
    source_sha256: str,
    spec_sha256: str,
    result_sha256: str,
    figure_sha256: str,
) -> dict[str, Any]:
    """构造 `sweep.json`；只含机器可复核字段，不含任何人工解释字段。"""

    return {
        "schema_version": SWEEP_SCHEMA_VERSION,
        "sweep_id": sweep_id,
        "created_at_utc": _iso_utc(created_at),
        "model": {
            "id": MODEL_ID,
            "name": MODEL_NAME,
            "implementation": MODEL_IMPLEMENTATION,
            "science_revision": MODEL_SCIENCE_REVISION,
            "definition_doc": "docs/LIF_MODEL.md",
            "source_path": _model_source_display_path(),
            "source_sha256": source_sha256,
            "source_sha256_scope": "lab/sim/lif.py 的全部字节",
            "parameters": _parameters_dict(params),
            "units": {
                "voltage": "mV",
                "time": "ms",
                "current": "nA",
                "resistance": "MOhm",
            },
        },
        "scanned_parameter": {
            "name": SCANNED_PARAMETER_NAME,
            "unit": SCANNED_PARAMETER_UNIT,
            "values": [float(value) for value in grid],
            "n_points": len(grid),
        },
        "fixed": {
            "duration_ms": float(duration_ms),
            "dt_ms": float(dt_ms),
            "n_steps": _step_count(duration_ms, dt_ms),
            "initial_voltage_mv": float(initial_voltage_mv),
            "input": {
                "kind": "constant",
                "stochastic": False,
                "seed": None,
            },
        },
        "rheobase_current_na": float(rheobase_current_na(params)),
        "points": [dict(point) for point in points],
        "reproducibility": {
            "deterministic": True,
            "spec_sha256": spec_sha256,
            "spec_sha256_scope": (
                "sha256(规范化 JSON{model,parameters,simulation,input,scanned_parameter})；"
                "见 docs/SWEEP_RECORD.md §6.1"
            ),
            "result_sha256": result_sha256,
            "result_sha256_scope": (
                "sha256('neurolab.sweep.points/1\\0' + 规范化 JSON(points[]))；"
                "见 docs/SWEEP_RECORD.md §6.2"
            ),
            "verify_command": (
                ".venv-lab\\Scripts\\python.exe -m lab.experiments.lif_sweep "
                f"verify data\\sweeps\\{sweep_id}"
            ),
        },
        "artifacts": {
            "figure": {
                "path": SWEEP_FIGURE_NAME,
                "format": "png",
                "sha256": figure_sha256,
                "width_px": _FIGURE_WIDTH_PX,
                "height_px": _FIGURE_HEIGHT_PX,
                "description": (
                    "f-I 曲线：数值稳态放电率点、解析放电率曲线、"
                    "0/1 spike 空心标记与基强度参考线"
                ),
            }
        },
        "environment": _environment_payload(),
    }


def create_lif_sweep(
    *,
    params: LIFParams | None = None,
    currents: Iterable[Any] | None = None,
    duration_ms: float = 1000.0,
    dt_ms: float = DEFAULT_DT_MS,
    v0_mv: float | None = None,
    sweeps_root: str | os.PathLike[str] | None = None,
    created_at: datetime | None = None,
    sweep_id: str | None = None,
) -> LIFSweepRecord:
    """扫描一维 `current_na` 并保存到 `data/sweeps/<sweep-id>/`（不覆盖已有 Sweep）。

    `tau_m`、`t_ref`、`duration_ms`、`dt_ms`、`v0_mv` 等在一条 Sweep 内是固定条件；
    比较不同固定条件 = 另建一条独立 Sweep。

    失败时不会留下最终 Sweep 目录，也不会留下 `.staging-*`；`sweep.json`
    最后写入，是「这条 Sweep 完整」的标记。
    """

    params = LIFParams() if params is None else params
    if not isinstance(params, LIFParams):
        raise ValueError("params 必须是 lab.sim.lif.LIFParams 实例")
    duration = float(duration_ms)
    dt = float(dt_ms)

    # 先校验网格与仿真设置；此阶段不创建任何目录。
    grid = validate_current_grid(currents, duration_ms=duration, dt_ms=dt)
    initial = float(params.v_rest_mv if v0_mv is None else v0_mv)

    now = _as_utc(created_at)
    root = Path(sweeps_root) if sweeps_root is not None else DEFAULT_SWEEPS_ROOT
    if sweep_id is None:
        sweep_id = _choose_sweep_id(now, root)
    else:
        _validate_sweep_id(sweep_id)
        if (root / sweep_id).exists():
            raise SweepExistsError(
                f"Sweep 目录已存在，拒绝覆盖：{root / sweep_id}；请使用新的 sweep-id"
            )
    sweep_dir = root / sweep_id

    source_sha = _sha256_file(_MODEL_SOURCE_PATH)

    # 所有仿真先完成：任何数值失败都发生在创建目录之前。
    points = _simulate_grid(
        params, grid, duration_ms=duration, dt_ms=dt, v0_mv=initial
    )
    spec_sha = _spec_sha256(
        _spec_payload(
            params=params,
            values=grid,
            duration_ms=duration,
            dt_ms=dt,
            initial_voltage_mv=initial,
            source_sha256=source_sha,
        )
    )
    result_sha = _points_sha256(points)

    root.mkdir(parents=True, exist_ok=True)
    staging = root / f".staging-{sweep_id}-{secrets.token_hex(4)}"
    staging.mkdir()
    moved = False
    try:
        figure_path = staging / SWEEP_FIGURE_NAME
        _write_figure_png(
            figure_path,
            points=points,
            params=params,
            grid=grid,
            duration_ms=duration,
            dt_ms=dt,
            sweep_id=sweep_id,
            source_sha256=source_sha,
        )
        figure_sha = _sha256_file(figure_path)

        document = _build_sweep_document(
            sweep_id=sweep_id,
            created_at=now,
            params=params,
            grid=grid,
            duration_ms=duration,
            dt_ms=dt,
            initial_voltage_mv=initial,
            points=points,
            source_sha256=source_sha,
            spec_sha256=spec_sha,
            result_sha256=result_sha,
            figure_sha256=figure_sha,
        )
        sweep_json_path = staging / SWEEP_JSON_NAME
        _write_json(sweep_json_path, document, indent=2)

        try:
            os.rename(staging, sweep_dir)
        except OSError as exc:
            if sweep_dir.exists():
                raise SweepExistsError(
                    f"Sweep 目录已存在，拒绝覆盖：{sweep_dir}；请使用新的 sweep-id"
                ) from exc
            raise
        moved = True
    finally:
        if not moved:
            shutil.rmtree(staging, ignore_errors=True)

    return LIFSweepRecord(
        sweep_id=sweep_id,
        sweep_dir=sweep_dir,
        sweep_json=sweep_dir / SWEEP_JSON_NAME,
        figure_png=sweep_dir / SWEEP_FIGURE_NAME,
        spec_sha256=spec_sha,
        result_sha256=result_sha,
        n_points=len(points),
        spike_counts=tuple(int(point["spike_count"]) for point in points),
        rate_statuses=tuple(str(point["rate_status"]) for point in points),
    )


# ---------------------------------------------------------------------------
# 复查
# ---------------------------------------------------------------------------

_POINT_FIELDS = (
    "current_na",
    "spike_count",
    "window_rate_hz",
    "steady_state_rate_hz",
    "rate_status",
    "analytic_rate_hz",
)

_TOP_LEVEL_FIELDS = (
    "schema_version",
    "sweep_id",
    "created_at_utc",
    "model",
    "scanned_parameter",
    "fixed",
    "rheobase_current_na",
    "points",
    "reproducibility",
    "artifacts",
    "environment",
)

_SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
_ISO_UTC_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{6}Z$")
_FAILED = object()


def _resolve_sweep_dir(target: str | os.PathLike[str]) -> Path:
    path = Path(target)
    return path.parent if path.is_file() else path


def _require_sha256(value: Any, label: str) -> str:
    text = _require_text(value, label)
    if not _SHA256_RE.fullmatch(text):
        raise SweepFormatError(f"{label} 必须是 64 位小写十六进制，实际是 {text!r}")
    return text


def _parameters_from_record(model: dict[str, Any]) -> LIFParams:
    raw = _require_mapping(model.get("parameters"), "model.parameters")
    expected = set(_parameters_dict(LIFParams()))
    if set(raw) != expected:
        raise SweepFormatError(
            f"model.parameters 字段必须是 {sorted(expected)}，实际是 {sorted(raw)}"
        )
    values = {
        key: _require_number(raw[key], f"model.parameters.{key}") for key in expected
    }
    try:
        params = LIFParams(**values)
    except (TypeError, ValueError) as exc:
        raise SweepFormatError(f"model.parameters 无法构造 LIFParams：{exc}") from exc
    for key, value in values.items():
        if float(getattr(params, key)) != value:
            raise SweepFormatError(
                f"model.parameters.{key}={value} 不是 LIFParams 能表示的取值"
            )
    return params


def _check_sweep_id(document: dict[str, Any], sweep_dir: Path) -> str:
    sweep_id = _require_text(document["sweep_id"], "sweep_id")
    _validate_sweep_id(sweep_id)
    if sweep_id != sweep_dir.name:
        raise SweepFormatError(
            f"sweep_id={sweep_id} 与目录名 {sweep_dir.name} 不一致；记录可能被移动过"
        )
    return sweep_id


def _check_model_metadata(model_value: Any) -> dict[str, Any]:
    model = _require_mapping(model_value, "model")
    expected = {
        "id": MODEL_ID,
        "name": MODEL_NAME,
        "implementation": MODEL_IMPLEMENTATION,
        "science_revision": MODEL_SCIENCE_REVISION,
        "definition_doc": "docs/LIF_MODEL.md",
    }
    for key, expected_value in expected.items():
        if model.get(key) != expected_value:
            raise SweepFormatError(
                f"model.{key} 必须是 {expected_value!r}，实际是 {model.get(key)!r}"
            )
    _require_sha256(model.get("source_sha256"), "model.source_sha256")
    units = _require_mapping(model.get("units"), "model.units")
    if units != {
        "voltage": "mV",
        "time": "ms",
        "current": "nA",
        "resistance": "MOhm",
    }:
        raise SweepFormatError(f"model.units 不符合当前约定：{units!r}")
    return model


def _check_fixed(fixed_value: Any) -> tuple[float, float, float]:
    fixed = _require_mapping(fixed_value, "fixed")
    duration = _require_number(fixed["duration_ms"], "fixed.duration_ms")
    dt = _require_number(fixed["dt_ms"], "fixed.dt_ms")
    n_steps = _require_int(fixed["n_steps"], "fixed.n_steps")
    v0 = _require_number(fixed["initial_voltage_mv"], "fixed.initial_voltage_mv")
    computed = _step_count(duration, dt)
    if n_steps != computed:
        raise SweepFormatError(
            f"fixed.n_steps={n_steps} 与 duration_ms/dt_ms 推出的 {computed} 不一致"
        )
    input_spec = _require_mapping(fixed["input"], "fixed.input")
    if (
        input_spec.get("kind") != "constant"
        or input_spec.get("stochastic") is not False
        or input_spec.get("seed") is not None
    ):
        raise SweepFormatError("fixed.input 必须是确定性恒定直流输入（kind=constant、stochastic=false、seed=null）")
    return duration, dt, v0


def _check_grid(
    document: dict[str, Any], duration_ms: float, dt_ms: float
) -> tuple[float, ...]:
    scanned = _require_mapping(document["scanned_parameter"], "scanned_parameter")
    if (
        scanned.get("name") != SCANNED_PARAMETER_NAME
        or scanned.get("unit") != SCANNED_PARAMETER_UNIT
    ):
        raise SweepFormatError(
            "scanned_parameter 必须是 current_na（nA）；其他参数的扫描不在 P2-1 范围内"
        )
    grid = validate_current_grid(
        _require_list(scanned["values"], "scanned_parameter.values"),
        duration_ms=duration_ms,
        dt_ms=dt_ms,
    )
    n_points = _require_int(scanned["n_points"], "scanned_parameter.n_points")
    if n_points != len(grid):
        raise SweepFormatError(
            f"scanned_parameter.n_points={n_points} 与 values 长度 {len(grid)} 不一致"
        )
    return grid


def _check_points(
    document: dict[str, Any], grid: Sequence[float]
) -> list[dict[str, Any]]:
    raw_points = _require_list(document["points"], "points")
    if len(raw_points) != len(grid):
        raise SweepFormatError(
            f"points 有 {len(raw_points)} 项，而电流网格有 {len(grid)} 个点；两者必须一一对应"
        )
    points: list[dict[str, Any]] = []
    for index, (raw, current) in enumerate(zip(raw_points, grid)):
        point = _require_mapping(raw, f"points[{index}]")
        if set(point) != set(_POINT_FIELDS):
            raise SweepFormatError(
                f"points[{index}] 字段必须是 {list(_POINT_FIELDS)}，实际是 {sorted(point)}"
            )
        stored_current = _require_number(point["current_na"], f"points[{index}].current_na")
        if stored_current != current:
            raise SweepFormatError(
                f"points[{index}].current_na={stored_current} 与网格第 {index} 点 {current} 不一致"
            )
        points.append(point)
    return points


def _check_recomputed_points(
    points: Sequence[dict[str, Any]],
    grid: Sequence[float],
    params: LIFParams,
    *,
    duration_ms: float,
    dt_ms: float,
    v0_mv: float,
) -> None:
    """用当前 `lab.sim.lif` 逐点复算，要求每个字段与记录逐位相同。

    这里复用的是创建时同一个 `simulate` 与同一个 summary 构造，所以任何
    数据被改动、或 `lif.py` 与记录不一致，都会在这里暴露。
    """

    for index, (stored, current) in enumerate(zip(points, grid)):
        result = simulate(
            params, current, duration_ms=duration_ms, dt_ms=dt_ms, v0_mv=v0_mv
        )
        expected = _point_payload(params, current, result, duration_ms)
        for field in _POINT_FIELDS:
            if stored[field] != expected[field]:
                raise SweepFormatError(
                    f"points[{index}].{field}={stored[field]!r} 与复算值 "
                    f"{expected[field]!r} 不一致（I={current} nA）"
                )


def _check_rheobase(document: dict[str, Any], params: LIFParams) -> float:
    stored = _require_number(document["rheobase_current_na"], "rheobase_current_na")
    computed = float(rheobase_current_na(params))
    if stored != computed:
        raise SweepFormatError(
            f"rheobase_current_na={stored} 与当前模型算出的 {computed} 不一致"
        )
    return stored


def _check_reproducibility(
    document: dict[str, Any],
    *,
    params: LIFParams,
    grid: Sequence[float],
    duration_ms: float,
    dt_ms: float,
    v0_mv: float,
    source_sha256: str,
    points: Sequence[dict[str, Any]],
) -> None:
    repro = _require_mapping(document["reproducibility"], "reproducibility")
    if repro.get("deterministic") is not True:
        raise SweepFormatError("reproducibility.deterministic 必须是 true")

    spec_expected = _spec_sha256(
        _spec_payload(
            params=params,
            values=grid,
            duration_ms=duration_ms,
            dt_ms=dt_ms,
            initial_voltage_mv=v0_mv,
            source_sha256=source_sha256,
        )
    )
    spec_stored = _require_sha256(
        repro.get("spec_sha256"), "reproducibility.spec_sha256"
    )
    if spec_stored != spec_expected:
        raise SweepFormatError(
            f"spec_sha256={spec_stored} 与按记录重算的 {spec_expected} 不一致；"
            "模型参数、仿真设置或电流网格被改动过"
        )

    result_expected = _points_sha256(points)
    result_stored = _require_sha256(
        repro.get("result_sha256"), "reproducibility.result_sha256"
    )
    if result_stored != result_expected:
        raise SweepFormatError(
            f"result_sha256={result_stored} 与按记录重算的 {result_expected} 不一致；"
            "points[] 被改动过"
        )

    verify_command = _require_text(
        repro.get("verify_command"), "reproducibility.verify_command"
    )
    if "lif_sweep verify" not in verify_command:
        raise SweepFormatError(
            "reproducibility.verify_command 必须记录 lif_sweep verify 的调用方式"
        )


def _check_artifact_metadata(document: dict[str, Any]) -> str:
    artifacts = _require_mapping(document["artifacts"], "artifacts")
    figure = _require_mapping(artifacts.get("figure"), "artifacts.figure")
    if figure.get("path") != SWEEP_FIGURE_NAME or figure.get("format") != "png":
        raise SweepFormatError(
            f"artifacts.figure 必须是 {SWEEP_FIGURE_NAME}（png）"
        )
    if figure.get("width_px") != _FIGURE_WIDTH_PX or figure.get("height_px") != _FIGURE_HEIGHT_PX:
        raise SweepFormatError(
            f"artifacts.figure 记录的尺寸必须是 {_FIGURE_WIDTH_PX}×{_FIGURE_HEIGHT_PX}，"
            f"实际记录为 {figure.get('width_px')}×{figure.get('height_px')}"
        )
    return _require_sha256(figure.get("sha256"), "artifacts.figure.sha256")


def _check_figure_file(sweep_dir: Path) -> None:
    figure_path = sweep_dir / SWEEP_FIGURE_NAME
    if not figure_path.is_file():
        raise SweepFormatError(f"缺少图文件：{figure_path}")
    width, height = _png_dimensions(figure_path)
    if (width, height) != (_FIGURE_WIDTH_PX, _FIGURE_HEIGHT_PX):
        raise SweepFormatError(
            f"图尺寸 {width}×{height} 与约定的 {_FIGURE_WIDTH_PX}×{_FIGURE_HEIGHT_PX} 不一致"
        )


def _check_figure_sha256(sweep_dir: Path, expected: str) -> None:
    actual = _sha256_file(sweep_dir / SWEEP_FIGURE_NAME)
    if actual != expected:
        raise SweepFormatError(
            f"fi_curve.png 的 sha256={actual} 与记录的 {expected} 不一致；图被替换过"
        )


def _check_files_only_expected(sweep_dir: Path) -> None:
    expected = sorted([SWEEP_JSON_NAME, SWEEP_FIGURE_NAME])
    actual = sorted(entry.name for entry in sweep_dir.iterdir())
    if actual != expected:
        raise SweepFormatError(
            f"Sweep 目录内容必须是 {expected}，实际是 {actual}；"
            "Sweep 记录不可追加或改写，请新建 Sweep"
        )


def _check_environment(document: dict[str, Any]) -> None:
    environment = _require_mapping(document["environment"], "environment")
    for key in ("python", "numpy", "matplotlib", "platform"):
        _require_text(environment.get(key), f"environment.{key}")


def _require_existing_file(path: Path) -> Path:
    if not path.is_file():
        raise SweepFormatError(f"缺少文件：{path}")
    return path


def _check_structure(document: dict[str, Any]) -> None:
    missing = [field for field in _TOP_LEVEL_FIELDS if field not in document]
    extra = [field for field in document if field not in _TOP_LEVEL_FIELDS]
    if missing or extra:
        raise SweepFormatError(f"顶层字段不符：缺少 {missing}，多余 {extra}")
    if document["schema_version"] != SWEEP_SCHEMA_VERSION:
        raise SweepFormatError(
            f"schema_version 必须是 {SWEEP_SCHEMA_VERSION}，"
            f"实际是 {document.get('schema_version')!r}"
        )
    created = _require_text(document["created_at_utc"], "created_at_utc")
    if not _ISO_UTC_RE.fullmatch(created):
        raise SweepFormatError(
            f"created_at_utc 必须形如 2026-11-10T12:34:56.123456Z，实际是 {created!r}"
        )


def _check_source_sha256(stored: str) -> None:
    if not _MODEL_SOURCE_PATH.is_file():
        raise SweepFormatError(f"找不到模型实现：{_MODEL_SOURCE_PATH}")
    actual = _sha256_file(_MODEL_SOURCE_PATH)
    if actual != stored:
        raise SweepFormatError(
            f"{_model_source_display_path()} 的 sha256={actual} 与记录的 {stored} 不一致；"
            "模型实现已变动，旧 Sweep 不能按当前代码复算"
        )


def verify_lif_sweep(target: str | os.PathLike[str]) -> SweepVerificationReport:
    """只读地复查一条 Sweep，返回逐项检查结果（不修改任何文件）。

    覆盖：JSON 结构与 schema、目录名与 sweep_id 一致、模型实现未变、网格可重建、
    逐点 summary 可复算、spec/result 摘要可重算、图存在且尺寸与 sha256 匹配、
    目录内没有多余文件。
    """

    sweep_dir = _resolve_sweep_dir(target)
    checks: dict[str, bool] = {}
    errors: list[str] = []

    def fail(name: str, message: str) -> None:
        checks[name] = False
        errors.append(f"{name}：{message}")

    def guard(name: str, func):
        try:
            value = func()
        except (
            SweepFormatError,
            ValueError,
            OSError,
            RuntimeError,
            KeyError,
            TypeError,
        ) as exc:
            fail(name, str(exc) or exc.__class__.__name__)
            return _FAILED
        checks[name] = True
        return value

    def build_report() -> SweepVerificationReport:
        return SweepVerificationReport(
            sweep_id=sweep_dir.name,
            sweep_dir=sweep_dir,
            checks=dict(checks),
            errors=tuple(errors),
        )

    if (
        guard(
            "sweep_json_exists",
            lambda: _require_existing_file(sweep_dir / SWEEP_JSON_NAME),
        )
        is _FAILED
    ):
        return build_report()

    document = guard(
        "sweep_json_readable",
        lambda: _require_mapping(_read_json(sweep_dir / SWEEP_JSON_NAME), "sweep.json"),
    )
    if document is _FAILED:
        return build_report()

    guard("schema_structure", lambda: _check_structure(document))
    guard("sweep_id_matches_directory", lambda: _check_sweep_id(document, sweep_dir))

    model = guard("model_metadata", lambda: _check_model_metadata(document["model"]))
    if model is not _FAILED:
        source_sha = model["source_sha256"]
        guard("model_source_unchanged", lambda: _check_source_sha256(source_sha))

    params = _FAILED
    if model is not _FAILED:
        params = guard("model_parameters", lambda: _parameters_from_record(model))

    fixed = guard("fixed_conditions", lambda: _check_fixed(document["fixed"]))
    grid: Any = _FAILED
    points: Any = _FAILED
    duration = dt = v0 = math.nan
    if fixed is not _FAILED:
        duration, dt, v0 = fixed
        grid = guard("current_grid", lambda: _check_grid(document, duration, dt))
        if grid is not _FAILED:
            points = guard("points_match_grid", lambda: _check_points(document, grid))

    if params is not _FAILED and grid is not _FAILED and points is not _FAILED:
        guard(
            "point_summaries_recomputed",
            lambda: _check_recomputed_points(
                points,
                grid,
                params,
                duration_ms=duration,
                dt_ms=dt,
                v0_mv=v0,
            ),
        )

    if params is not _FAILED:
        guard("rheobase_recomputed", lambda: _check_rheobase(document, params))

    if (
        params is not _FAILED
        and grid is not _FAILED
        and points is not _FAILED
        and model is not _FAILED
    ):
        guard(
            "reproducibility_hashes",
            lambda: _check_reproducibility(
                document,
                params=params,
                grid=grid,
                duration_ms=duration,
                dt_ms=dt,
                v0_mv=v0,
                source_sha256=model["source_sha256"],
                points=points,
            ),
        )

    figure_sha = guard(
        "artifacts_metadata", lambda: _check_artifact_metadata(document)
    )
    guard("figure_present", lambda: _check_figure_file(sweep_dir))
    if figure_sha is not _FAILED:
        guard("figure_sha256", lambda: _check_figure_sha256(sweep_dir, figure_sha))
    guard("files_only_expected", lambda: _check_files_only_expected(sweep_dir))
    guard("environment_recorded", lambda: _check_environment(document))

    return build_report()


# ---------------------------------------------------------------------------
# 命令行
# ---------------------------------------------------------------------------


def _print_created(record: LIFSweepRecord) -> None:
    print(f"Sweep 已保存：{record.sweep_dir}")
    print(f"  sweep.json     {record.sweep_json}")
    print(f"  f-I 图         {record.figure_png}")
    print(f"  点数           {record.n_points}")
    print(f"  spike 数       {list(record.spike_counts)}")
    print(f"  rate_status    {list(record.rate_statuses)}")
    print(f"  spec_sha256    {record.spec_sha256}")
    print(f"  result_sha256  {record.result_sha256}")
    print("复查：")
    print(
        "  .\\.venv-lab\\Scripts\\python.exe -m lab.experiments.lif_sweep "
        f"verify {record.sweep_dir}"
    )


def _print_report(report: SweepVerificationReport) -> None:
    print(f"Sweep: {report.sweep_dir}")
    for name, passed in report.checks.items():
        print(f"  [{'通过' if passed else '失败'}] {name}")
    if report.ok:
        print("结论：全部检查通过。")
        return
    print("结论：复查未通过。", file=sys.stderr)
    for error in report.errors:
        print(f"  - {error}", file=sys.stderr)


def _cmd_run(args: argparse.Namespace) -> int:
    try:
        params = LIFParams(
            tau_m_ms=args.tau_m_ms, t_refractory_ms=args.t_refractory_ms
        )
        grid = current_grid_from_expression(
            args.grid, duration_ms=args.duration_ms, dt_ms=args.dt_ms
        )
        record = create_lif_sweep(
            params=params,
            currents=grid,
            duration_ms=args.duration_ms,
            dt_ms=args.dt_ms,
            v0_mv=args.v0_mv,
            sweeps_root=args.sweeps_root,
        )
    except (ValueError, OSError, RuntimeError) as exc:
        print(f"失败：{exc}", file=sys.stderr)
        return 1
    _print_created(record)
    return 0


def _cmd_verify(args: argparse.Namespace) -> int:
    report = verify_lif_sweep(args.sweep)
    _print_report(report)
    return 0 if report.ok else 1


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m lab.experiments.lif_sweep",
        description="LIF 一维 current_na 扫描（f-I Sweep）：创建与复查",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    run_parser = subparsers.add_parser(
        "run", help="新建一条 Sweep（绝不覆盖已有记录）"
    )
    run_parser.add_argument(
        "--grid", required=True, help="电流网格，形如 0.0:1.0:0.05（含端点，单位 nA）"
    )
    run_parser.add_argument(
        "--duration-ms", type=float, default=1000.0, help="每点仿真时长（ms），默认 1000"
    )
    run_parser.add_argument(
        "--dt-ms",
        type=float,
        default=DEFAULT_DT_MS,
        help=f"时间步（ms），默认 {DEFAULT_DT_MS}",
    )
    run_parser.add_argument(
        "--tau-m-ms", type=float, default=LIFParams().tau_m_ms, help="膜时间常数（ms）"
    )
    run_parser.add_argument(
        "--t-refractory-ms",
        type=float,
        default=LIFParams().t_refractory_ms,
        help="不应期（ms）",
    )
    run_parser.add_argument(
        "--v0-mv", type=float, default=None, help="初始膜电位（mV），默认 v_rest"
    )
    run_parser.add_argument(
        "--sweeps-root", default=None, help="Sweep 根目录，默认 data/sweeps"
    )
    run_parser.set_defaults(handler=_cmd_run)

    verify_parser = subparsers.add_parser("verify", help="只读复查已保存的 Sweep")
    verify_parser.add_argument(
        "sweep", help="Sweep 目录（也可以直接指向其中的 sweep.json）"
    )
    verify_parser.set_defaults(handler=_cmd_verify)

    args = parser.parse_args(argv)
    return int(args.handler(args))


if __name__ == "__main__":
    sys.exit(main())

