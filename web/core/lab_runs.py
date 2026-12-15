"""A6-3：只读浏览 `data/runs/<run-id>/` 下的 LIF 运行记录。

设计边界：

- 网站环境 `.venv` 没有 NumPy / Matplotlib，浏览结果也不需要它们：只读 JSON。
- 不执行模拟、不调用 `lab.sim.lif`，避免网站进程和"唯一科学实现"各算一份。
- 不建数据库表；`data/runs/<run-id>/` 目录本身是唯一事实来源（D43）。
- 只接受符合 run-id 正则的目录名和固定文件名白名单，解析路径后再次确认仍在
  `LAB_RUNS_ROOT` 内，避免通过 URL 读到运行目录以外的任何文件。
- 单个 run 损坏时返回带 `error` 的摘要，由页面提示，而不是让整个 Lab 页面崩溃。

字段与摘要含义见 `docs/RUN_RECORD.md`。
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from django.conf import settings

__all__ = [
    "FIGURE_NAME",
    "LabRunDetail",
    "LabRunError",
    "LabRunFormatError",
    "LabRunNotFound",
    "LabRunSummary",
    "MODEL_ID",
    "MODEL_IMPLEMENTATION",
    "PARAMETER_FIELDS",
    "RUN_FILE_NAMES",
    "RUN_ID_PATTERN",
    "RUN_JSON_NAME",
    "RUN_SCHEMA_VERSION",
    "TRACE_NAME",
    "broken_summary",
    "file_content_type",
    "file_is_download",
    "list_lif_runs",
    "load_run_detail",
    "resolve_run_dir",
    "resolve_run_file",
    "runs_root",
]

# 与 lab/experiments/lif_run.py 保持一致；不一致的记录视为不可读。
RUN_SCHEMA_VERSION = "neurolab.run/1"
MODEL_ID = "lif"
MODEL_IMPLEMENTATION = "lab.sim.lif"

RUN_JSON_NAME = "run.json"
TRACE_NAME = "trace.json"
FIGURE_NAME = "membrane_potential.png"
RUN_FILE_NAMES = (RUN_JSON_NAME, TRACE_NAME, FIGURE_NAME)

# run-id 由 UTC 时间戳与 8 位小写十六进制组成（docs/RUN_RECORD.md §2）。
RUN_ID_PATTERN = re.compile(r"^[0-9]{8}T[0-9]{12}Z-[0-9a-f]{8}$")

PARAMETER_FIELDS = (
    "tau_m_ms",
    "r_m_mohm",
    "v_rest_mv",
    "v_threshold_mv",
    "v_reset_mv",
    "t_refractory_ms",
)

# 页面展示用的中文标签与单位；键与 run.json 中的字段一一对应。
PARAMETER_LABELS = {
    "tau_m_ms": ("膜时间常数", "ms"),
    "r_m_mohm": ("膜电阻", "MΩ"),
    "v_rest_mv": ("静息电位", "mV"),
    "v_threshold_mv": ("放电阈值", "mV"),
    "v_reset_mv": ("重置电位", "mV"),
    "t_refractory_ms": ("绝对不应期", "ms"),
}

ANALYSIS_LABELS = {
    "spike_count": ("spike 数", ""),
    "first_spike_ms": ("首个 spike 时刻", "ms"),
    "last_spike_ms": ("末个 spike 时刻", "ms"),
    "mean_rate_hz": ("按放电间隔估计的频率", "Hz"),
    "analytic_rate_hz": ("解析放电率（对照）", "Hz"),
    "analytic_isi_ms": ("解析 ISI", "ms"),
    "rheobase_current_na": ("基强度 I_rh", "nA"),
    "steady_state_voltage_mv": ("稳态电位 V_inf", "mV"),
    "isi_max_abs_error_vs_analytic_ms": ("ISI 最大绝对误差", "ms"),
    "isi_max_rel_error_vs_analytic": ("ISI 最大相对误差", ""),
}

# 单个 run.json / trace.json 的读取上限：正常 run.json 约 7 KB、trace.json 约 280 KB。
MAX_JSON_BYTES = 4 * 1024 * 1024

_CONTENT_TYPES = {
    RUN_JSON_NAME: "application/json",
    TRACE_NAME: "application/json",
    FIGURE_NAME: "image/png",
}
# trace.json 体积较大，作为下载而不是在浏览器里直接渲染。
_DOWNLOAD_NAMES = frozenset({TRACE_NAME})


class LabRunError(Exception):
    """Lab 运行记录读取错误的基类。"""


class LabRunNotFound(LabRunError):
    """run-id 非法、目录不存在或文件不在白名单内；页面应返回 404。"""


class LabRunFormatError(LabRunError):
    """run.json 缺失、损坏或字段不符合 schema；页面应提示而不是崩溃。"""


@dataclass(frozen=True)
class LabRunSummary:
    """一次运行的摘要：足够列表展示，不读取 trace.json。"""

    run_id: str
    created_at: datetime | None = None
    current_na: float | None = None
    duration_ms: float | None = None
    dt_ms: float | None = None
    spike_count: int | None = None
    mean_rate_hz: float | None = None
    analytic_rate_hz: float | None = None
    rheobase_current_na: float | None = None
    is_suprathreshold: bool | None = None
    source_sha256: str | None = None
    spec_sha256: str | None = None
    model_id: str | None = None
    error: str = ""

    @property
    def ok(self) -> bool:
        """是否完整可读；False 时 error 说明原因。"""
        return not self.error

    @property
    def source_sha256_short(self) -> str:
        """模型源码哈希前 12 位，便于在页面上快速核对。"""
        return (self.source_sha256 or "")[:12]

    @property
    def mean_rate_display(self) -> str:
        """单次放电没有相邻间隔，不能用模型记录的占位零估计频率。"""
        if self.spike_count is not None and self.spike_count < 2:
            return "不足两次，无法估计"
        return "—" if self.mean_rate_hz is None else f"{self.mean_rate_hz:.2f} Hz"

    @property
    def spec_sha256_short(self) -> str:
        return (self.spec_sha256 or "")[:12]


@dataclass(frozen=True)
class LabRunDetail:
    """一次运行的完整只读视图（run.json 内容 + 产物是否存在）。"""

    summary: LabRunSummary
    model: dict[str, Any]
    simulation: dict[str, Any]
    analysis: dict[str, Any]
    reproducibility: dict[str, Any]
    artifacts: dict[str, Any]
    environment: dict[str, Any]
    schema_version: str
    trace_exists: bool
    figure_exists: bool
    trace_size_bytes: int | None
    figure_size_bytes: int | None

    @property
    def trace_size_kb(self) -> float | None:
        return (
            None
            if self.trace_size_bytes is None
            else round(self.trace_size_bytes / 1024, 1)
        )

    @property
    def figure_size_kb(self) -> float | None:
        return (
            None
            if self.figure_size_bytes is None
            else round(self.figure_size_bytes / 1024, 1)
        )

    @property
    def parameters(self) -> dict[str, Any]:
        return self.model.get("parameters", {})

    @property
    def parameter_rows(self) -> list[dict[str, str]]:
        """按文档顺序渲染参数表；缺失或类型异常的字段直接跳过。"""
        rows: list[dict[str, str]] = []
        for key, (label, unit) in PARAMETER_LABELS.items():
            value = self.parameters.get(key)
            if not _is_number(value):
                continue
            rows.append(
                {"key": key, "label": label, "value": f"{value:g}", "unit": unit}
            )
        return rows

    @property
    def analysis_rows(self) -> list[dict[str, str]]:
        """只展示标量指标；spike_times_ms / isi_ms 等长列表不铺到页面上。"""
        rows: list[dict[str, str]] = []
        for key, (label, unit) in ANALYSIS_LABELS.items():
            if key not in self.analysis:
                continue
            if key == "mean_rate_hz" and self.summary.spike_count is not None and self.summary.spike_count < 2:
                rows.append({"key": key, "label": label, "value": self.summary.mean_rate_display, "unit": ""})
                continue
            value = self.analysis[key]
            if isinstance(value, bool):
                text = "是" if value else "否"
            elif isinstance(value, int):
                text = str(value)
            elif isinstance(value, float):
                text = f"{value:.6g}"
            else:
                continue
            rows.append({"key": key, "label": label, "value": text, "unit": unit})
        return rows

    @property
    def trace_sha256(self) -> str:
        return str(self.artifacts.get("trace", {}).get("sha256", ""))

    @property
    def figure_sha256(self) -> str:
        return str(self.artifacts.get("figure", {}).get("sha256", ""))


# ---------------------------------------------------------------------------
# 路径与安全边界
# ---------------------------------------------------------------------------


def runs_root() -> Path:
    """运行记录根目录；测试可用 `override_settings(LAB_RUNS_ROOT=...)` 指向临时目录。"""
    configured = getattr(settings, "LAB_RUNS_ROOT", None)
    if configured is None:
        configured = Path(settings.BASE_DIR).parent / "data" / "runs"
    return Path(configured)


def _root(root: str | Path | None) -> Path:
    base = Path(root) if root is not None else runs_root()
    return base.resolve()


def _is_within(path: Path, base: Path) -> bool:
    try:
        path.relative_to(base)
    except ValueError:
        return False
    return True


def resolve_run_dir(
    run_id: str, root: str | Path | None = None
) -> Path:
    """校验 run-id 并返回解析后的运行目录；不合法或不存在时抛 LabRunNotFound。"""
    if not isinstance(run_id, str) or not RUN_ID_PATTERN.fullmatch(run_id):
        raise LabRunNotFound("run-id 格式不正确，只接受 YYYYMMDDThhmmssffffffZ-xxxxxxxx")
    base = _root(root)
    candidate = (base / run_id).resolve()
    if not _is_within(candidate, base):
        raise LabRunNotFound("run-id 指向运行目录之外")
    if not candidate.is_dir():
        raise LabRunNotFound(f"找不到运行目录：{run_id}")
    return candidate


def resolve_run_file(
    run_id: str, file_name: str, root: str | Path | None = None
) -> Path:
    """只允许读取固定白名单文件，并确认解析后仍在运行目录内。"""
    if file_name not in RUN_FILE_NAMES:
        raise LabRunNotFound("只允许读取 run.json、trace.json 与 membrane_potential.png")
    directory = resolve_run_dir(run_id, root)
    candidate = (directory / file_name).resolve()
    if not _is_within(candidate, directory) or not candidate.is_file():
        raise LabRunNotFound(f"找不到文件：{file_name}")
    return candidate


def file_content_type(file_name: str) -> str:
    return _CONTENT_TYPES.get(file_name, "application/octet-stream")


def file_is_download(file_name: str) -> bool:
    return file_name in _DOWNLOAD_NAMES


# ---------------------------------------------------------------------------
# JSON 读取与字段校验
# ---------------------------------------------------------------------------


def _read_json_object(path: Path) -> dict[str, Any]:
    if not path.is_file():
        raise LabRunFormatError(f"缺少 {path.name}")
    try:
        size = path.stat().st_size
    except OSError as exc:
        raise LabRunFormatError(f"无法读取 {path.name}：{exc}") from exc
    if size > MAX_JSON_BYTES:
        raise LabRunFormatError(
            f"{path.name} 为 {size} 字节，超过 {MAX_JSON_BYTES} 字节的读取上限"
        )
    try:
        with path.open("r", encoding="utf-8") as handle:
            payload = json.load(handle)
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise LabRunFormatError(f"{path.name} 不是合法的 UTF-8 JSON：{exc}") from exc
    if not isinstance(payload, dict):
        raise LabRunFormatError(f"{path.name} 顶层必须是 JSON 对象")
    return payload


def _mapping(payload: dict[str, Any], key: str, label: str) -> dict[str, Any]:
    value = payload.get(key)
    if not isinstance(value, dict):
        raise LabRunFormatError(f"{label} 缺失或不是 JSON 对象")
    return value


def _is_number(value: Any) -> bool:
    """bool 是 int 的子类，必须显式排除，否则 true/false 会被当成 1/0。"""
    return not isinstance(value, bool) and isinstance(value, (int, float))


def _number(mapping: dict[str, Any], key: str, label: str) -> float:
    value = mapping.get(key)
    if not _is_number(value):
        raise LabRunFormatError(f"{label} 缺失或不是数值")
    return float(value)


def _optional_number(
    mapping: dict[str, Any], key: str, label: str
) -> float | None:
    value = mapping.get(key)
    if value is None:
        return None
    if not _is_number(value):
        raise LabRunFormatError(f"{label} 不是数值")
    return float(value)


def _optional_bool(
    mapping: dict[str, Any], key: str, label: str
) -> bool | None:
    value = mapping.get(key)
    if value is None:
        return None
    if not isinstance(value, bool):
        raise LabRunFormatError(f"{label} 不是布尔值")
    return value


def _optional_text(mapping: dict[str, Any], key: str) -> str | None:
    value = mapping.get(key)
    return value if isinstance(value, str) else None


def _parse_utc(value: Any) -> datetime | None:
    """解析 `created_at_utc`；格式不认识时返回 None，由页面显示"时间未知"。"""
    if not isinstance(value, str):
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _parse_document(
    document: dict[str, Any], expected_run_id: str
) -> tuple[
    LabRunSummary,
    dict[str, Any],
    dict[str, Any],
    dict[str, Any],
    dict[str, Any],
    dict[str, Any],
    dict[str, Any],
]:
    """校验 run.json 并拆出摘要；任何不符合 schema 的地方都抛 LabRunFormatError。"""
    if document.get("schema_version") != RUN_SCHEMA_VERSION:
        raise LabRunFormatError(
            f"schema_version 不是 {RUN_SCHEMA_VERSION}"
            f"（实际为 {document.get('schema_version')!r}）"
        )
    if document.get("run_id") != expected_run_id:
        raise LabRunFormatError("run.json 中的 run_id 与目录名不一致")

    model = _mapping(document, "model", "model")
    if model.get("id") != MODEL_ID:
        raise LabRunFormatError(f"model.id 不是 {MODEL_ID}")
    if model.get("implementation") != MODEL_IMPLEMENTATION:
        raise LabRunFormatError(f"model.implementation 不是 {MODEL_IMPLEMENTATION}")

    parameters = _mapping(model, "parameters", "model.parameters")
    for field in PARAMETER_FIELDS:
        _number(parameters, field, f"model.parameters.{field}")

    simulation = _mapping(document, "simulation", "simulation")
    input_meta = _mapping(simulation, "input", "simulation.input")
    if input_meta.get("kind") != "constant":
        raise LabRunFormatError("当前只支持恒定电流（constant）输入的运行记录")
    current_na = _number(input_meta, "current_na", "simulation.input.current_na")
    duration_ms = _number(simulation, "duration_ms", "simulation.duration_ms")
    dt_ms = _optional_number(simulation, "dt_ms", "simulation.dt_ms")

    analysis = _mapping(document, "analysis", "analysis")
    spike_count_value = _number(analysis, "spike_count", "analysis.spike_count")
    spike_count = int(spike_count_value)
    if spike_count_value != spike_count or spike_count < 0:
        raise LabRunFormatError("analysis.spike_count 必须是非负整数")

    reproducibility = _mapping(document, "reproducibility", "reproducibility")
    artifacts = _mapping(document, "artifacts", "artifacts")
    environment = document.get("environment")
    if not isinstance(environment, dict):
        # environment 只用于展示，缺了不影响读取记录本身。
        environment = {}

    summary = LabRunSummary(
        run_id=expected_run_id,
        created_at=_parse_utc(document.get("created_at_utc")),
        current_na=current_na,
        duration_ms=duration_ms,
        dt_ms=dt_ms,
        spike_count=spike_count,
        mean_rate_hz=_optional_number(analysis, "mean_rate_hz", "analysis.mean_rate_hz"),
        analytic_rate_hz=_optional_number(
            analysis, "analytic_rate_hz", "analysis.analytic_rate_hz"
        ),
        rheobase_current_na=_optional_number(
            analysis, "rheobase_current_na", "analysis.rheobase_current_na"
        ),
        is_suprathreshold=_optional_bool(
            analysis, "is_suprathreshold", "analysis.is_suprathreshold"
        ),
        source_sha256=_optional_text(model, "source_sha256"),
        spec_sha256=_optional_text(reproducibility, "spec_sha256"),
        model_id=MODEL_ID,
    )
    return (
        summary,
        model,
        simulation,
        analysis,
        reproducibility,
        artifacts,
        environment,
    )


def _file_size(path: Path) -> int | None:
    try:
        return path.stat().st_size if path.is_file() else None
    except OSError:
        return None


def _sort_key(summary: LabRunSummary) -> tuple[bool, datetime, str]:
    return (
        summary.created_at is not None,
        summary.created_at or datetime.min.replace(tzinfo=timezone.utc),
        summary.run_id,
    )


def broken_summary(run_id: str, message: str) -> LabRunSummary:
    """构造一条"存在但读不了"的摘要，用 error 字段提示页面。"""
    return LabRunSummary(run_id=run_id, error=message)


# ---------------------------------------------------------------------------
# 对外只读接口
# ---------------------------------------------------------------------------


def list_lif_runs(root: str | Path | None = None) -> list[LabRunSummary]:
    """列出运行目录下的全部 LIF 运行，新的在前；读取失败的记录也会出现并带 error。"""
    base = _root(root)
    if not base.is_dir():
        return []
    try:
        entries = list(base.iterdir())
    except OSError:
        return []

    summaries: list[LabRunSummary] = []
    for entry in entries:
        run_id = entry.name
        # 先按名字过滤，再解析路径，避免把任意目录当成运行记录。
        if not RUN_ID_PATTERN.fullmatch(run_id):
            continue
        try:
            directory = resolve_run_dir(run_id, base)
            document = _read_json_object(directory / RUN_JSON_NAME)
            summary, *_ = _parse_document(document, run_id)
        except LabRunError as exc:
            summaries.append(broken_summary(run_id, str(exc)))
            continue
        summaries.append(summary)

    summaries.sort(key=_sort_key, reverse=True)
    return summaries


def load_run_detail(
    run_id: str, root: str | Path | None = None
) -> LabRunDetail:
    """读取单次运行的完整记录；目录不存在抛 LabRunNotFound，字段损坏抛 LabRunFormatError。"""
    directory = resolve_run_dir(run_id, root)
    document = _read_json_object(directory / RUN_JSON_NAME)
    (
        summary,
        model,
        simulation,
        analysis,
        reproducibility,
        artifacts,
        environment,
    ) = _parse_document(document, run_id)

    trace_path = directory / TRACE_NAME
    figure_path = directory / FIGURE_NAME
    trace_size = _file_size(trace_path)
    figure_size = _file_size(figure_path)

    return LabRunDetail(
        summary=summary,
        model=model,
        simulation=simulation,
        analysis=analysis,
        reproducibility=reproducibility,
        artifacts=artifacts,
        environment=environment,
        schema_version=str(document.get("schema_version", "")),
        trace_exists=trace_size is not None,
        figure_exists=figure_size is not None,
        trace_size_bytes=trace_size,
        figure_size_bytes=figure_size,
    )
