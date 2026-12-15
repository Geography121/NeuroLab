"""只读比较两份已保存的恒流 LIF 记录。"""
from math import isfinite

from django.conf import settings
from django.db import DatabaseError
from django.shortcuts import render
from django.urls import reverse
from django.views.decorators.http import require_GET

from . import lab_runs
from .link_models import ExperimentLink


def _display(value):
    if isinstance(value, (int, float)) and not isinstance(value, bool) and isfinite(value):
        return f"{value:.6g}"
    return "未记录"


def _read(key, letter):
    archive = key.startswith("archive:")
    run_id = key.removeprefix("archive:")
    root = settings.LAB_RUNS_ROOT if archive else settings.TRIAL_RUNS_ROOT
    detail = lab_runs.load_run_detail(run_id, root)
    summary = detail.summary
    if summary.duration_ms <= 0:
        raise ValueError
    prefix = "lab_run" if archive else "trial"
    record = {
        "letter": letter, "archive": archive, "detail": detail, "id": run_id,
        "url": reverse(prefix + "_detail", args=[run_id]),
        "image": reverse(prefix + "_file", args=[run_id, lab_runs.FIGURE_NAME]),
    }
    if not archive and settings.NEUROLAB_RESEARCH_ENABLED:
        try:
            link = ExperimentLink.objects.select_related("question").filter(
                kind="run", record_id=run_id
            ).first()
            record["question"] = link.question if link else None
        except DatabaseError:
            record["warning"] = "暂时无法读取归属"
    return record


def _timeline(records):
    rows = []
    for record in records:
        detail = record["detail"]
        times = detail.analysis.get("spike_times_ms")
        duration = detail.summary.duration_ms
        if (not isinstance(times, list) or len(times) != detail.summary.spike_count
                or any(type(t) not in (float, int) or not 0 <= t <= duration for t in times)
                or any(x >= y for x, y in zip(times, times[1:]))):
            return None
        rows.append({"duration": duration, "times": times})
    return rows


def _results(detail):
    s = detail.summary
    return [
        ("恒流 · nA", _display(s.current_na)),
        ("观察窗 · ms", _display(s.duration_ms)),
        ("放电次数", str(s.spike_count)),
        ("首次放电 · ms", _display(detail.analysis.get("first_spike_ms")) if s.spike_count else "窗内未见"),
        ("窗口计数率 · Hz", _display(1000 * s.spike_count / s.duration_ms)),
        ("间隔估计 · Hz", _display(s.mean_rate_hz) if s.spike_count >= 2 else "间隔不足"),
        ("解析稳态 · Hz", _display(s.analytic_rate_hz)),
        ("基强度 · nA", _display(s.rheobase_current_na)),
    ]


def _conditions(detail):
    return [
        ("恒流 · nA", detail.summary.current_na),
        ("观察窗 · ms", detail.summary.duration_ms),
        ("采样步长 · ms", detail.summary.dt_ms),
        ("初始电位 · mV", detail.simulation.get("initial_voltage_mv")),
        *((f"{label} · {unit}", detail.parameters[key])
          for key, (label, unit) in lab_runs.PARAMETER_LABELS.items()),
        ("源码 SHA-256", detail.summary.source_sha256),
    ]


@require_GET
def compare(request):
    def error(message, status=400):
        return render(request, "core/compare.html", {"error": message}, status=status)

    a, b = (request.GET.get(key, "") for key in ("a", "b"))
    if not a or not b or a == b:
        return error("请选择两条不同的运行记录。")
    records = []
    for letter, key in zip("AB", (a, b)):
        try:
            records.append(_read(key, letter))
        except (lab_runs.LabRunError, OSError, ValueError, OverflowError):
            return error(f"{letter} 的原件缺失、编号无效或记录损坏，请重新选择。", 404)
    left, right = (item["detail"] for item in records)
    results = [(name, x, y) for (name, x), (_, y) in zip(_results(left), _results(right))]
    conditions = [(name, x, y, x != y)
                  for (name, x), (_, y) in zip(_conditions(left), _conditions(right))]
    return render(request, "core/compare.html", {
        "a": a, "b": b, "records": records, "results": results, "conditions": conditions,
        "changes": [name.split(" · ")[0] for name, _, _, changed in conditions if changed],
        "research": settings.NEUROLAB_RESEARCH_ENABLED, "timeline": _timeline(records),
    })
