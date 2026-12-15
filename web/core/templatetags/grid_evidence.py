"""只核对已关联的单次原件，保留提问时的计数。"""
from pathlib import Path

from django import template
from django.conf import settings

from ..lab_runs import PARAMETER_LABELS, load_run_detail
from ..link_views import READ_ERRORS

register = template.Library()

STANDARD = dict(tau_m_ms=10, r_m_mohm=40, v_rest_mv=-70,
                v_threshold_mv=-55, v_reset_mv=-70, t_refractory_ms=2)


@register.simple_tag
def grid_evidence(source, row):
    if "checked_evidence" in row:
        return row["checked_evidence"]
    if not isinstance(source, dict) or source.get("kind") not in ("grid", "window"):
        return None
    run = row["summary"]
    if not run or not row["href"] or row["link"].kind != "run":
        return None
    try:
        slot = "current"
        ref = source.get("reference")
        if ref and (run.current_na, run.duration_ms) == (ref["pa"] / 1000, ref["ms"]):
            slot = "reference"
            source = dict(ref, kind="grid")
        if source["kind"] == "grid":
            current, duration = source["pa"] / 1000, source["ms"]
        else:
            current, duration = source["current_na"], source["duration_ms"]
        count = source["count"]
        detail = load_run_detail(row["link"].record_id, Path(settings.TRIAL_RUNS_ROOT))
        if detail.summary != run:
            return None
        changes = []
        if current != run.current_na:
            changes.append(f"电流 {current} → {run.current_na} nA")
        if duration != run.duration_ms:
            changes.append(f"观察时长 {duration:g} → {run.duration_ms:g} ms")
        for key, expected in STANDARD.items():
            actual = detail.parameters[key]
            if actual != expected:
                label, unit = PARAMETER_LABELS[key]
                changes.append(f"{label} {expected} → {actual} {unit}")
    except READ_ERRORS:
        return None
    return dict(count=count, changes=changes, slot=slot)


@register.simple_tag
def match_grid_runs(source, rows):
    """按最近关联顺序取条件和模型都匹配的原件，保留计数差异。"""
    matches = {}
    for row in rows:
        evidence = grid_evidence(source, row)
        row["checked_evidence"] = evidence
        if evidence and not evidence["changes"]:
            matches.setdefault(evidence["slot"], row)
    return matches
