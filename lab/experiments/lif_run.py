"""A6-2：把一次 LIF 实验完整保存为可复现的运行记录。

本模块只调用 `lab.sim.lif`（NeuroLab 唯一的 LIF 实现），不复制方程、不重算
解析公式，也不 import Django。一次成功运行产生一个独立目录：

    data/runs/<run-id>/
    ├─ run.json                  参数、模型版本、输入、spike 与分析、复现摘要
    ├─ trace.json                完整时间与膜电位数组（数值结果）
    └─ membrane_potential.png    膜电位曲线 + spike 标记（含 run_id 页脚）

`run.json` 最后写入，是「运行完整」的标记；`trace.json` 与 PNG 的 SHA256
都记录在 `run.json.artifacts` 中，所以三个文件能对应到同一次 run。

写入流程先在本目录的 `.staging-*` 临时目录完成，成功后一次性重命名为
`<run-id>`。任何一步失败都会删除临时目录，不会留下看似完整的运行。
已有 run 目录永不覆盖；每次运行使用新的 run-id（UTC 时间戳 + 随机后缀）。

复现性：恒定电流输入没有随机过程，`lab.sim.lif` 也是确定性实现，因此：

- `run.json.simulation.input` 明确记录 `stochastic: false`、`seed: null`；
- 保存前用相同参数再模拟一次，逐元素比较时间、膜电位与 spike 时刻；
- `reproducibility.spec_sha256` 是「模型源码 + 参数 + 仿真设置 + 输入」的摘要；
- `reproducibility.result_sha256` 是「时间 + 膜电位 + spike 时刻」的摘要；
- 可用 `verify` 子命令重新模拟并核对上述摘要与文件哈希。

命令行（必须用 `.venv-lab`，不要用网站环境 `.venv`）：

    cd d:\\NeuroLab
    .\\.venv-lab\\Scripts\\python.exe -m lab.experiments.lif_run run --current-na 0.5 --duration-ms 1000
    .\\.venv-lab\\Scripts\\python.exe -m lab.experiments.lif_run verify data\\runs\\<run-id>

JSON 字段、摘要算法与失败语义见 `docs/RUN_RECORD.md`。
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
import sys
from collections.abc import Sequence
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
    analytic_isi_ms,
    analytic_rate_hz,
    rheobase_current_na,
    simulate,
    steady_state_voltage_mv,
)

__all__ = [
    "DEFAULT_RUNS_ROOT",
    "LIFRunRecord",
    "MODEL_ID",
    "MODEL_IMPLEMENTATION",
    "MODEL_SCIENCE_REVISION",
    "RUN_SCHEMA_VERSION",
    "RunExistsError",
    "RunFormatError",
    "TRACE_SCHEMA_VERSION",
    "VerificationReport",
    "create_lif_run",
    "main",
    "verify_lif_run",
]

RUN_SCHEMA_VERSION = "neurolab.run/1"
TRACE_SCHEMA_VERSION = "neurolab.trace/1"

MODEL_ID = "lif"
MODEL_NAME = "漏电积分-放电（LIF）"
MODEL_IMPLEMENTATION = "lab.sim.lif"
# 方程最后一次通过科学验收的工作包；实际代码版本以 source_sha256 为准。
MODEL_SCIENCE_REVISION = "A6-1"

_REPO_ROOT = Path(__file__).resolve().parents[2]
_MODEL_SOURCE_PATH = _REPO_ROOT / "lab" / "sim" / "lif.py"
DEFAULT_RUNS_ROOT = _REPO_ROOT / "data" / "runs"

_RUN_ID_RE = re.compile(r"^[0-9]{8}T[0-9]{12}Z-[0-9a-f]{8}$")
_MAX_RUN_ID_ATTEMPTS = 5

_FIGURE_WIDTH_IN = 7.2
_FIGURE_HEIGHT_IN = 4.2
_FIGURE_DPI = 150
_FIGURE_WIDTH_PX = int(round(_FIGURE_WIDTH_IN * _FIGURE_DPI))
_FIGURE_HEIGHT_PX = int(round(_FIGURE_HEIGHT_IN * _FIGURE_DPI))

_RUN_JSON_NAME = "run.json"
_TRACE_JSON_NAME = "trace.json"
_FIGURE_NAME = "membrane_potential.png"


class RunExistsError(FileExistsError):
    """目标 run 目录已存在；调用方必须使用新的 run-id，绝不覆盖旧实验。"""


class RunFormatError(ValueError):
    """运行记录缺失、JSON 结构不对或字段无法重建。"""


@dataclass(frozen=True)
class LIFRunRecord:
    """一次成功保存的 LIF 运行。

    run_dir 只有在全部产物写完并完成重命名后才存在；run_json 是完整标记。
    """

    run_id: str
    run_dir: Path
    run_json: Path
    trace_json: Path
    figure_png: Path
    spec_sha256: str
    result_sha256: str
    spike_count: int
    mean_rate_hz: float


@dataclass(frozen=True)
class VerificationReport:
    """`verify_lif_run` 的逐项检查结果；全部通过时 ok 为 True。"""

    run_id: str
    run_dir: Path
    checks: dict[str, bool]

    @property
    def ok(self) -> bool:
        return bool(self.checks) and all(self.checks.values())

    @property
    def failed_checks(self) -> tuple[str, ...]:
        return tuple(name for name, passed in self.checks.items() if not passed)


# ---------------------------------------------------------------------------
# 基础设施：时间、run-id、哈希、JSON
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


def _new_run_id(now: datetime) -> str:
    """UTC 时间戳（微秒）+ 8 位随机后缀；后缀只用于目录唯一性，不参与计算。"""

    stamp = now.strftime("%Y%m%dT%H%M%S%fZ")
    return f"{stamp}-{secrets.token_hex(4)}"


def _validate_run_id(run_id: str) -> None:
    if not isinstance(run_id, str) or not _RUN_ID_RE.fullmatch(run_id):
        raise ValueError(
            "run_id 必须形如 20261108T123456123456Z-1a2b3c4d（UTC 时间戳 + 8 位小写十六进制）"
        )


def _choose_run_id(now: datetime, runs_root: Path) -> str:
    for _ in range(_MAX_RUN_ID_ATTEMPTS):
        candidate = _new_run_id(now)
        if not (runs_root / candidate).exists():
            return candidate
    raise RuntimeError(
        f"连续 {_MAX_RUN_ID_ATTEMPTS} 次生成的 run-id 都已存在；请检查 {runs_root} 是否有异常"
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


def _result_sha256(
    t_ms: np.ndarray, v_mv: np.ndarray, spike_times_ms: np.ndarray
) -> str:
    """数值结果摘要：三段数组各自「长度（8 字节小端）+ 小端 float64 原始字节」。

    前缀固定为 `neurolab.trace/1\\0`。算法写在 docs/RUN_RECORD.md §5，
    修改时必须同时升级 schema 版本并重跑 A6-2 测试。
    """

    digest = hashlib.sha256()
    digest.update(b"neurolab.trace/1\x00")
    for array in (t_ms, v_mv, spike_times_ms):
        data = np.ascontiguousarray(array, dtype="<f8")
        digest.update(int(data.size).to_bytes(8, "little"))
        digest.update(data.tobytes())
    return digest.hexdigest()


def _parameters_dict(params: LIFParams) -> dict[str, float]:
    return {
        "tau_m_ms": float(params.tau_m_ms),
        "r_m_mohm": float(params.r_m_mohm),
        "v_rest_mv": float(params.v_rest_mv),
        "v_threshold_mv": float(params.v_threshold_mv),
        "v_reset_mv": float(params.v_reset_mv),
        "t_refractory_ms": float(params.t_refractory_ms),
    }


def _spec_payload(
    *,
    params: LIFParams,
    current_na: float,
    duration_ms: float,
    dt_ms: float,
    initial_voltage_mv: float,
    source_sha256: str,
) -> dict[str, Any]:
    """决定数值结果的全部输入；用于 spec_sha256 与复现核对。"""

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
            "current_na": float(current_na),
        },
    }


def _spec_sha256(payload: dict[str, Any]) -> str:
    return _sha256_bytes(_canonical_json_bytes(payload))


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
    except json.JSONDecodeError as exc:
        raise RunFormatError(f"{path} 不是合法 JSON：{exc}") from exc
    except UnicodeDecodeError as exc:
        raise RunFormatError(f"{path} 不是 UTF-8 文本：{exc}") from exc
    except ValueError as exc:
        raise RunFormatError(f"{path} 含非法数值：{exc}") from exc


def _require_mapping(value: Any, label: str) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise RunFormatError(f"{label} 必须是 JSON 对象，实际是 {type(value).__name__}")
    return value


def _require_list(value: Any, label: str) -> list[Any]:
    if not isinstance(value, list):
        raise RunFormatError(f"{label} 必须是 JSON 数组，实际是 {type(value).__name__}")
    return value


def _require_number(value: Any, label: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise RunFormatError(f"{label} 必须是数值，实际是 {value!r}")
    number = float(value)
    if not math.isfinite(number):
        raise RunFormatError(f"{label} 必须是有限数值，实际是 {value!r}")
    return number


# ---------------------------------------------------------------------------
# 运行与分析
# ---------------------------------------------------------------------------


def _validate_constant_current(current_na: Any) -> float:
    if np.ndim(current_na) != 0:
        raise ValueError(
            "A6-2 只支持恒定标量电流；时变电流的记录格式留待后续工作包，"
            "不要在这里传入数组"
        )
    try:
        current = float(current_na)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"current_na 必须是数值，收到 {current_na!r}") from exc
    if not math.isfinite(current):
        raise ValueError(f"current_na 必须是有限数值，收到 {current_na!r}")
    return current


def _simulate_twice(
    params: LIFParams,
    current_na: float,
    *,
    duration_ms: float,
    dt_ms: float,
    v0_mv: float,
) -> tuple[LIFResult, dict[str, Any]]:
    """主运行 + 一次完全相同的重跑；逐元素比较以证明确定性。"""

    primary = simulate(
        params, current_na, duration_ms=duration_ms, dt_ms=dt_ms, v0_mv=v0_mv
    )
    repeat = simulate(
        params, current_na, duration_ms=duration_ms, dt_ms=dt_ms, v0_mv=v0_mv
    )

    time_identical = bool(np.array_equal(primary.t_ms, repeat.t_ms))
    voltage_identical = bool(np.array_equal(primary.v_mv, repeat.v_mv))
    spikes_identical = bool(np.array_equal(primary.spike_times_ms, repeat.spike_times_ms))
    identical = time_identical and voltage_identical and spikes_identical

    voltage_diff = (
        float(np.max(np.abs(primary.v_mv - repeat.v_mv))) if primary.v_mv.size else 0.0
    )
    time_diff = (
        float(np.max(np.abs(primary.t_ms - repeat.t_ms))) if primary.t_ms.size else 0.0
    )
    if primary.spike_times_ms.size == repeat.spike_times_ms.size:
        spike_diff = (
            float(np.max(np.abs(primary.spike_times_ms - repeat.spike_times_ms)))
            if primary.spike_times_ms.size
            else 0.0
        )
    else:
        spike_diff = math.inf

    stats: dict[str, Any] = {
        "repeat_count": 1,
        "compared_traces": 2,
        "identical": identical,
        "time_identical": time_identical,
        "voltage_identical": voltage_identical,
        "spike_times_identical": spikes_identical,
        "max_abs_time_diff_ms": time_diff,
        "max_abs_voltage_diff_mv": voltage_diff,
        "max_abs_spike_time_diff_ms": spike_diff,
    }
    if not identical:
        raise RuntimeError(
            "相同参数重复运行结果不一致；拒绝保存这次运行。"
            f"time={time_identical}, voltage={voltage_identical}, spikes={spikes_identical}, "
            f"max_dv={voltage_diff} mV, max_dt={spike_diff} ms"
        )
    return primary, stats


def _analysis_payload(result: LIFResult, current_na: float) -> dict[str, Any]:
    params = result.params
    spikes = np.asarray(result.spike_times_ms, dtype=float)
    isi = np.asarray(result.isi_ms, dtype=float)
    analytic_isi = analytic_isi_ms(params, current_na)
    analytic_rate = analytic_rate_hz(params, current_na)
    v_inf = steady_state_voltage_mv(params, current_na)

    isi_abs_error: float | None = None
    isi_rel_error: float | None = None
    if analytic_isi is not None and isi.size:
        errors = np.abs(isi - analytic_isi)
        isi_abs_error = float(np.max(errors))
        isi_rel_error = float(np.max(errors / analytic_isi))

    return {
        "spike_count": int(spikes.size),
        "spike_times_ms": [float(value) for value in spikes],
        "isi_ms": [float(value) for value in isi],
        "first_spike_ms": float(spikes[0]) if spikes.size else None,
        "last_spike_ms": float(spikes[-1]) if spikes.size else None,
        "mean_rate_hz": float(result.mean_rate_hz),
        "rheobase_current_na": float(rheobase_current_na(params)),
        "steady_state_voltage_mv": float(v_inf),
        "is_suprathreshold": bool(analytic_isi is not None),
        "analytic_isi_ms": float(analytic_isi) if analytic_isi is not None else None,
        "analytic_rate_hz": float(analytic_rate),
        "isi_max_abs_error_vs_analytic_ms": isi_abs_error,
        "isi_max_rel_error_vs_analytic": isi_rel_error,
    }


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


def _write_figure_png(
    path: Path,
    result: LIFResult,
    *,
    run_id: str,
    current_na: float,
    source_sha256: str,
) -> None:
    """绘制膜电位与 spike；页脚与 PNG 元数据都带 run_id。"""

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
        grid = fig.add_gridspec(2, 1, height_ratios=(4.0, 1.0), hspace=0.08)
        trace_ax = fig.add_subplot(grid[0])
        raster_ax = fig.add_subplot(grid[1], sharex=trace_ax)

        t_ms = result.t_ms
        v_mv = result.v_mv
        spikes = result.spike_times_ms
        threshold = float(result.params.v_threshold_mv)
        rest = float(result.params.v_rest_mv)

        trace_ax.plot(t_ms, v_mv, color="#1d4ed8", linewidth=1.1, label="膜电位 V(t)")
        trace_ax.axhline(
            threshold,
            color="#dc2626",
            linestyle="--",
            linewidth=0.9,
            label=f"阈值 {threshold:.1f} mV",
        )
        trace_ax.axhline(
            rest,
            color="#6b7280",
            linestyle=":",
            linewidth=0.9,
            label=f"静息 {rest:.1f} mV",
        )
        if spikes.size:
            trace_ax.plot(
                spikes,
                np.full(spikes.shape, threshold),
                linestyle="none",
                marker="o",
                markersize=3.2,
                color="#dc2626",
                label=f"spike（{spikes.size} 次）",
            )
        trace_ax.set_ylabel("膜电位 V（mV）")
        trace_ax.set_title(
            f"LIF 膜电位与放电 — I = {current_na:.3f} nA，dt = {result.dt_ms:g} ms",
            fontsize=10,
        )
        trace_ax.grid(alpha=0.25)
        trace_ax.legend(loc="upper right", fontsize=8, frameon=False)

        raster_ax.eventplot(
            [spikes] if spikes.size else [np.array([], dtype=float)],
            colors="#dc2626",
            lineoffsets=0.0,
            linelengths=0.8,
        )
        raster_ax.set_ylim(-1.0, 1.0)
        raster_ax.set_yticks([])
        raster_ax.set_ylabel("spike", rotation=0, labelpad=18, fontsize=8)
        raster_ax.set_xlabel("时间 t（ms）")
        raster_ax.grid(axis="x", alpha=0.2)
        raster_ax.set_xlim(float(t_ms[0]), float(t_ms[-1]))

        fig.text(
            0.005,
            0.005,
            f"run_id: {run_id}  |  spikes: {spikes.size}  |  "
            f"mean rate: {result.mean_rate_hz:.2f} Hz",
            fontsize=6.5,
            color="#4b5563",
        )
        fig.subplots_adjust(
            left=0.10, right=0.985, top=0.92, bottom=0.15, hspace=0.18
        )
        fig.savefig(
            path,
            format="png",
            dpi=_FIGURE_DPI,
            metadata={
                "Software": "NeuroLab A6-2",
                "Title": "LIF membrane potential and spikes",
                "Description": (
                    f"run_id={run_id}; model=lif; current_na={current_na!r}; "
                    f"source_sha256={source_sha256}"
                ),
            },
        )
    finally:
        matplotlib.rcParams["font.sans-serif"] = old_fonts
        matplotlib.rcParams["axes.unicode_minus"] = old_minus


def _build_run_document(
    *,
    run_id: str,
    created_at: datetime,
    params: LIFParams,
    current_na: float,
    duration_ms: float,
    dt_ms: float,
    result: LIFResult,
    repeat_stats: dict[str, Any],
    source_sha256: str,
    spec_sha256: str,
    trace_sha256: str,
    figure_sha256: str,
) -> dict[str, Any]:
    analysis = _analysis_payload(result, current_na)
    result_sha256 = _result_sha256(
        result.t_ms, result.v_mv, result.spike_times_ms
    )
    return {
        "schema_version": RUN_SCHEMA_VERSION,
        "run_id": run_id,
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
        "simulation": {
            "duration_ms": float(duration_ms),
            "dt_ms": float(dt_ms),
            "n_steps": int(result.t_ms.size - 1),
            "n_samples": int(result.t_ms.size),
            "t_start_ms": float(result.t_ms[0]),
            "t_end_ms": float(result.t_ms[-1]),
            "initial_voltage_mv": float(result.v_mv[0]),
            "input": {
                "kind": "constant",
                "current_na": float(current_na),
                "stochastic": False,
                "random_process": "none",
                "seed": None,
                "seed_note": (
                    "恒定电流 + 确定性 LIF 实现，本次运行不使用随机数，seed 不适用。"
                    "run-id 的随机后缀只用于目录唯一性，不参与数值计算。"
                ),
            },
        },
        "analysis": analysis,
        "reproducibility": {
            "deterministic": True,
            "seed_required": False,
            "seed": None,
            "spec_sha256": spec_sha256,
            "spec_sha256_scope": (
                "sha256(规范化 JSON{model,parameters,simulation,input})；"
                "见 docs/RUN_RECORD.md §5"
            ),
            "result_sha256": result_sha256,
            "result_sha256_scope": (
                "sha256('neurolab.trace/1\\0' + 长度与小端 float64 原始字节(t,V,spikes))；"
                "见 docs/RUN_RECORD.md §5"
            ),
            "repeat_check": repeat_stats,
            "verify_command": (
                ".venv-lab\\Scripts\\python.exe -m lab.experiments.lif_run "
                f"verify data\\runs\\{run_id}"
            ),
        },
        "artifacts": {
            "trace": {
                "path": _TRACE_JSON_NAME,
                "schema_version": TRACE_SCHEMA_VERSION,
                "n_samples": int(result.t_ms.size),
                "sha256": trace_sha256,
            },
            "figure": {
                "path": _FIGURE_NAME,
                "format": "png",
                "sha256": figure_sha256,
                "width_px": _FIGURE_WIDTH_PX,
                "height_px": _FIGURE_HEIGHT_PX,
                "description": "膜电位曲线、阈值/静息线、spike 标记与 spike 事件条",
            },
        },
        "environment": _environment_payload(),
    }


# ---------------------------------------------------------------------------
# 创建运行
# ---------------------------------------------------------------------------


def create_lif_run(
    *,
    params: LIFParams | None = None,
    current_na: float = 0.5,
    duration_ms: float = 1000.0,
    dt_ms: float = DEFAULT_DT_MS,
    v0_mv: float | None = None,
    runs_root: str | os.PathLike[str] | None = None,
    created_at: datetime | None = None,
    run_id: str | None = None,
) -> LIFRunRecord:
    """运行一次 LIF 并保存到 `data/runs/<run-id>/`（不覆盖已有运行）。

    参数与 `lab.sim.lif.simulate` 一致；额外参数：

        runs_root: 产物根目录，默认仓库内 `data/runs`。
        created_at: 带时区的记录时间，默认当前 UTC（测试用）。
        run_id: 显式指定 run-id，默认自动生成；必须符合格式且目录不存在。

    失败时不会留下最终 run 目录；`run.json` 最后写入，是完整标记。
    """

    params = LIFParams() if params is None else params
    current = _validate_constant_current(current_na)
    duration = float(duration_ms)
    dt = float(dt_ms)
    initial = float(params.v_rest_mv if v0_mv is None else v0_mv)

    now = _as_utc(created_at)
    root = Path(runs_root) if runs_root is not None else DEFAULT_RUNS_ROOT
    if run_id is None:
        run_id = _choose_run_id(now, root)
    else:
        _validate_run_id(run_id)
        if (root / run_id).exists():
            raise RunExistsError(
                f"运行目录已存在，拒绝覆盖：{root / run_id}；请使用新的 run-id"
            )
    run_dir = root / run_id

    source_sha = _sha256_file(_MODEL_SOURCE_PATH)
    primary, repeat_stats = _simulate_twice(
        params, current, duration_ms=duration, dt_ms=dt, v0_mv=initial
    )
    spec_sha = _spec_sha256(
        _spec_payload(
            params=params,
            current_na=current,
            duration_ms=duration,
            dt_ms=dt,
            initial_voltage_mv=float(primary.v_mv[0]),
            source_sha256=source_sha,
        )
    )

    trace_payload = {
        "schema_version": TRACE_SCHEMA_VERSION,
        "run_id": run_id,
        "model_id": MODEL_ID,
        "units": {"time": "ms", "voltage": "mV"},
        "n_samples": int(primary.t_ms.size),
        "t_ms": [float(value) for value in primary.t_ms],
        "v_mv": [float(value) for value in primary.v_mv],
    }

    root.mkdir(parents=True, exist_ok=True)
    staging = root / f".staging-{run_id}-{secrets.token_hex(4)}"
    staging.mkdir()
    moved = False
    try:
        trace_path = staging / _TRACE_JSON_NAME
        _write_json(trace_path, trace_payload, indent=None)
        trace_sha = _sha256_file(trace_path)

        figure_path = staging / _FIGURE_NAME
        _write_figure_png(
            figure_path,
            primary,
            run_id=run_id,
            current_na=current,
            source_sha256=source_sha,
        )
        figure_sha = _sha256_file(figure_path)

        document = _build_run_document(
            run_id=run_id,
            created_at=now,
            params=params,
            current_na=current,
            duration_ms=duration,
            dt_ms=dt,
            result=primary,
            repeat_stats=repeat_stats,
            source_sha256=source_sha,
            spec_sha256=spec_sha,
            trace_sha256=trace_sha,
            figure_sha256=figure_sha,
        )
        run_json_path = staging / _RUN_JSON_NAME
        _write_json(run_json_path, document, indent=2)

        try:
            os.rename(staging, run_dir)
        except OSError as exc:
            if run_dir.exists():
                raise RunExistsError(
                    f"运行目录已存在，拒绝覆盖：{run_dir}；请使用新的 run-id"
                ) from exc
            raise
        moved = True
    finally:
        if not moved:
            shutil.rmtree(staging, ignore_errors=True)

    return LIFRunRecord(
        run_id=run_id,
        run_dir=run_dir,
        run_json=run_dir / _RUN_JSON_NAME,
        trace_json=run_dir / _TRACE_JSON_NAME,
        figure_png=run_dir / _FIGURE_NAME,
        spec_sha256=spec_sha,
        result_sha256=str(document["reproducibility"]["result_sha256"]),
        spike_count=int(document["analysis"]["spike_count"]),
        mean_rate_hz=float(document["analysis"]["mean_rate_hz"]),
    )


# ---------------------------------------------------------------------------
# 校验运行
# ---------------------------------------------------------------------------


def _png_dimensions(path: Path) -> tuple[int, int]:
    with path.open("rb") as handle:
        header = handle.read(24)
    if len(header) < 24 or not header.startswith(b"\x89PNG\r\n\x1a\n"):
        raise RunFormatError(f"{path} 不是 PNG 文件")
    import struct

    width, height = struct.unpack(">II", header[16:24])
    return int(width), int(height)


def _number_array(values: Any, label: str) -> np.ndarray:
    items = _require_list(values, label)
    return np.asarray(
        [_require_number(item, f"{label}[]") for item in items], dtype=float
    )


def verify_lif_run(run_dir: str | os.PathLike[str]) -> VerificationReport:
    """重新模拟并核对一次 run 的 JSON、PNG 与摘要。

    文件缺失或结构损坏抛 FileNotFoundError / RunFormatError；
    数值或哈希不一致时返回 ok=False 的报告，并在 failed_checks 中列出原因。
    """

    directory = Path(run_dir)
    run_json_path = directory / _RUN_JSON_NAME
    if not run_json_path.is_file():
        raise FileNotFoundError(f"找不到运行记录：{run_json_path}")

    document = _require_mapping(_read_json(run_json_path), "run.json")
    try:
        run_id = str(document["run_id"])
        schema_version = document["schema_version"]
        model = _require_mapping(document["model"], "model")
        params_meta = _require_mapping(model["parameters"], "model.parameters")
        simulation = _require_mapping(document["simulation"], "simulation")
        input_meta = _require_mapping(simulation["input"], "simulation.input")
        analysis = _require_mapping(document["analysis"], "analysis")
        reproducibility = _require_mapping(
            document["reproducibility"], "reproducibility"
        )
        repeat_check = _require_mapping(
            reproducibility["repeat_check"], "reproducibility.repeat_check"
        )
        artifacts = _require_mapping(document["artifacts"], "artifacts")
        trace_art = _require_mapping(artifacts["trace"], "artifacts.trace")
        figure_art = _require_mapping(artifacts["figure"], "artifacts.figure")
        source_sha = str(model["source_sha256"])
        current = _require_number(input_meta["current_na"], "input.current_na")
        duration = _require_number(simulation["duration_ms"], "simulation.duration_ms")
        dt = _require_number(simulation["dt_ms"], "simulation.dt_ms")
        initial = _require_number(
            simulation["initial_voltage_mv"], "simulation.initial_voltage_mv"
        )
        recorded_spikes = _number_array(
            analysis["spike_times_ms"], "analysis.spike_times_ms"
        )
    except KeyError as exc:
        raise RunFormatError(f"{run_json_path} 缺少字段 {exc}") from exc

    checks: dict[str, bool] = {}
    checks["schema_version"] = schema_version == RUN_SCHEMA_VERSION
    checks["run_id_matches_directory"] = run_id == directory.name
    checks["input_is_deterministic_constant"] = (
        input_meta.get("kind") == "constant"
        and input_meta.get("stochastic") is False
        and input_meta.get("seed") is None
        and reproducibility.get("deterministic") is True
        and reproducibility.get("seed") is None
    )
    checks["recorded_repeat_check_passed"] = repeat_check.get("identical") is True

    expected_param_fields = set(_parameters_dict(LIFParams()))
    checks["parameter_fields_complete"] = set(params_meta) == expected_param_fields
    try:
        params = LIFParams(
            **{
                name: _require_number(value, f"model.parameters.{name}")
                for name, value in params_meta.items()
            }
        )
    except (TypeError, ValueError):
        checks["parameters_valid"] = False
        return VerificationReport(run_id=run_id, run_dir=directory, checks=checks)
    checks["parameters_valid"] = True

    trace_path = directory / _TRACE_JSON_NAME
    checks["trace_exists"] = trace_path.is_file()
    if not checks["trace_exists"]:
        return VerificationReport(run_id=run_id, run_dir=directory, checks=checks)

    trace_payload = _require_mapping(_read_json(trace_path), "trace.json")
    checks["trace_schema_version"] = (
        trace_payload.get("schema_version") == TRACE_SCHEMA_VERSION
    )
    checks["trace_run_id_matches"] = trace_payload.get("run_id") == run_id
    checks["trace_model_id_matches"] = trace_payload.get("model_id") == MODEL_ID
    t_ms = _number_array(trace_payload["t_ms"], "trace.t_ms")
    v_mv = _number_array(trace_payload["v_mv"], "trace.v_mv")
    checks["trace_lengths_match"] = (
        t_ms.size == v_mv.size == int(trace_art.get("n_samples", -1))
        and t_ms.size == int(simulation.get("n_samples", -1))
    )
    checks["trace_file_sha256"] = (
        _sha256_file(trace_path) == trace_art.get("sha256")
    )
    checks["trace_result_sha256_matches"] = (
        _result_sha256(t_ms, v_mv, recorded_spikes)
        == reproducibility.get("result_sha256")
    )

    try:
        expected_spec = _spec_sha256(
            _spec_payload(
                params=params,
                current_na=current,
                duration_ms=duration,
                dt_ms=dt,
                initial_voltage_mv=initial,
                source_sha256=source_sha,
            )
        )
        checks["spec_sha256_matches"] = (
            expected_spec == reproducibility.get("spec_sha256")
        )
    except ValueError:
        checks["spec_sha256_matches"] = False
    checks["model_source_sha256_matches_current"] = (
        _sha256_file(_MODEL_SOURCE_PATH) == source_sha
    )

    figure_path = directory / _FIGURE_NAME
    checks["figure_exists"] = figure_path.is_file()
    checks["figure_file_sha256"] = bool(
        checks["figure_exists"]
        and _sha256_file(figure_path) == figure_art.get("sha256")
    )
    checks["figure_dimensions_match"] = False
    if checks["figure_exists"]:
        try:
            checks["figure_dimensions_match"] = _png_dimensions(figure_path) == (
                int(figure_art.get("width_px", -1)),
                int(figure_art.get("height_px", -1)),
            )
        except (RunFormatError, OSError):
            checks["figure_dimensions_match"] = False

    try:
        rerun = simulate(
            params, current, duration_ms=duration, dt_ms=dt, v0_mv=initial
        )
    except (ValueError, RuntimeError):
        checks["rerun_completed"] = False
        return VerificationReport(run_id=run_id, run_dir=directory, checks=checks)
    checks["rerun_completed"] = True
    checks["rerun_time_matches"] = bool(np.array_equal(rerun.t_ms, t_ms))
    checks["rerun_voltage_matches"] = bool(np.array_equal(rerun.v_mv, v_mv))
    checks["rerun_spikes_match"] = bool(
        np.array_equal(rerun.spike_times_ms, recorded_spikes)
    )
    checks["rerun_result_sha256_matches"] = (
        _result_sha256(rerun.t_ms, rerun.v_mv, rerun.spike_times_ms)
        == reproducibility.get("result_sha256")
    )
    checks["analysis_spike_count_matches"] = (
        int(analysis.get("spike_count", -1)) == rerun.spike_count
    )
    checks["analysis_mean_rate_matches"] = math.isclose(
        _require_number(analysis.get("mean_rate_hz"), "analysis.mean_rate_hz"),
        float(rerun.mean_rate_hz),
        rel_tol=0.0,
        abs_tol=1e-12,
    )

    return VerificationReport(run_id=run_id, run_dir=directory, checks=checks)


# ---------------------------------------------------------------------------
# 命令行
# ---------------------------------------------------------------------------


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m lab.experiments.lif_run",
        description="NeuroLab A6-2：运行 LIF 并保存可复现记录，或校验已有运行。",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    run_parser = subparsers.add_parser(
        "run", help="运行一次 LIF 并保存到 data/runs/<run-id>/"
    )
    run_parser.add_argument(
        "--current-na", type=float, default=0.5, help="恒定输入电流（nA），默认 0.5"
    )
    run_parser.add_argument(
        "--duration-ms", type=float, default=1000.0, help="仿真时长（ms），默认 1000"
    )
    run_parser.add_argument(
        "--dt-ms", type=float, default=DEFAULT_DT_MS, help="时间步长（ms），默认 0.1"
    )
    run_parser.add_argument(
        "--v0-mv", type=float, default=None, help="初始膜电位（mV），默认取静息电位"
    )
    run_parser.add_argument(
        "--tau-ms", dest="tau_m_ms", type=float, default=None, help="膜时间常数（ms），默认 10"
    )
    run_parser.add_argument(
        "--r-mohm", dest="r_m_mohm", type=float, default=None, help="膜电阻（MΩ），默认 40"
    )
    run_parser.add_argument(
        "--v-rest-mv", dest="v_rest_mv", type=float, default=None, help="静息电位（mV），默认 -70"
    )
    run_parser.add_argument(
        "--v-threshold-mv",
        dest="v_threshold_mv",
        type=float,
        default=None,
        help="放电阈值（mV），默认 -55",
    )
    run_parser.add_argument(
        "--v-reset-mv", dest="v_reset_mv", type=float, default=None, help="重置电位（mV），默认 -70"
    )
    run_parser.add_argument(
        "--t-ref-ms",
        dest="t_refractory_ms",
        type=float,
        default=None,
        help="绝对不应期（ms），默认 2",
    )
    run_parser.add_argument(
        "--runs-root", default=None, help="产物根目录，默认仓库内 data/runs"
    )
    run_parser.add_argument(
        "--run-id", default=None, help="显式指定 run-id（默认自动生成；已存在则拒绝）"
    )

    verify_parser = subparsers.add_parser(
        "verify", help="重新模拟并校验一次运行记录"
    )
    verify_parser.add_argument("run_dir", help="运行目录，例如 data\\runs\\<run-id>")
    return parser


def _cmd_run(args: argparse.Namespace) -> int:
    param_values = {
        "tau_m_ms": args.tau_m_ms,
        "r_m_mohm": args.r_m_mohm,
        "v_rest_mv": args.v_rest_mv,
        "v_threshold_mv": args.v_threshold_mv,
        "v_reset_mv": args.v_reset_mv,
        "t_refractory_ms": args.t_refractory_ms,
    }
    params = LIFParams(
        **{name: value for name, value in param_values.items() if value is not None}
    )
    record = create_lif_run(
        params=params,
        current_na=args.current_na,
        duration_ms=args.duration_ms,
        dt_ms=args.dt_ms,
        v0_mv=args.v0_mv,
        runs_root=args.runs_root,
        run_id=args.run_id,
    )
    print(f"运行已保存：{record.run_dir}")
    print(f"run_id：{record.run_id}")
    print(
        f"结果：{record.spike_count} 次放电，平均放电率 {record.mean_rate_hz:.6f} Hz"
    )
    print(f"spec_sha256：{record.spec_sha256}")
    print(f"result_sha256：{record.result_sha256}")
    print(
        "复现校验：.venv-lab\\Scripts\\python.exe -m lab.experiments.lif_run "
        f"verify \"{record.run_dir}\""
    )
    return 0


def _cmd_verify(args: argparse.Namespace) -> int:
    report = verify_lif_run(args.run_dir)
    print(f"运行：{report.run_id}（{report.run_dir}）")
    for name, passed in report.checks.items():
        print(f"[{'OK' if passed else 'FAIL'}] {name}")
    if report.ok:
        print("校验通过：JSON、PNG 与当前 lif.py 重新模拟的结果一致。")
        return 0
    print("校验未通过：" + "、".join(report.failed_checks))
    return 1


def main(argv: Sequence[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)
    try:
        if args.command == "run":
            return _cmd_run(args)
        if args.command == "verify":
            return _cmd_verify(args)
    except (OSError, ValueError, RuntimeError) as exc:
        print(f"错误：{exc}", file=sys.stderr)
        return 1
    parser.print_help()
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
