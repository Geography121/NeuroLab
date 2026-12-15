"""关联时只核对指定类型和编号，禁止按最近一次运行猜测。"""
import json
import math
from pathlib import Path
import re
from urllib.parse import urlencode
from uuid import UUID

from django.conf import settings
from django.core import signing
from django.db import DatabaseError, transaction
from django.http import HttpResponse, HttpResponseBadRequest
from django.shortcuts import redirect, render
from django.urls import reverse
from django.views.decorators.http import require_GET, require_POST

from .lab_runs import LabRunError, load_run_detail
from .link_models import ExperimentLink
from .research_models import ResearchQuestion
from .research_views import require_research


def make_context(question):
    return signing.Signer().sign(str(question.pk))


def _record(kind, key):
    if not re.fullmatch(r"[0-9]{8}T[0-9]{12}Z-[0-9a-f]{8}", key) or kind not in ("run", "sweep"):
        raise ValueError
    root = Path(settings.TRIAL_RUNS_ROOT)
    if kind == "sweep":
        root = root.parent / "sweeps"
    if not root.is_absolute() or root.resolve() != root:
        raise ValueError
    names = ("run.json", "trace.json", "membrane_potential.png") if kind == "run" else (
        "sweep.json", "fi_curve.png")
    for name in names:
        path = root / key / name
        if path.resolve() != path or not path.is_file() or not path.stat().st_size:
            raise ValueError
    if kind == "run":
        return load_run_detail(key, root).summary
    manifest = root / key / "sweep.json"
    if manifest.stat().st_size > 8 * 1024 * 1024:
        raise ValueError
    data = json.loads(manifest.read_text(encoding="utf-8"))
    points = data["points"]
    if (data["sweep_id"] != key or data["schema_version"] != "neurolab.sweep/1"
            or not isinstance(points, list) or not points
            or data["scanned_parameter"]["n_points"] != len(points)):
        raise ValueError
    for point in points:
        if (type(point["current_na"]) not in (int, float) or not math.isfinite(point["current_na"])
                or type(point["spike_count"]) is not int or point["spike_count"] < 0):
            raise ValueError
    return points


READ_ERRORS = (OSError, ValueError, LabRunError, KeyError, TypeError, OverflowError, RecursionError)


def _target(kind, key):
    if kind == "run":
        return reverse("trial_detail", args=[key])
    return reverse("links:confirm") + "?" + urlencode({"kind": kind, "record_id": key})


def _selection(kind, key, token):
    prior = ExperimentLink.objects.filter(kind=kind, record_id=key).first()
    selected = prior.question_id if prior else None
    warning = ""
    if token and not prior:
        try:
            selected = UUID(signing.Signer().unsign(token))
            if not ResearchQuestion.objects.filter(pk=selected).exists():
                raise ValueError
        except (ValueError, signing.BadSignature):
            warning = "发起问题无法核实，请手动选择归属。"
            selected = None
    ticket = signing.dumps([kind, key, prior.revision if prior else 0], salt="links.save")
    return dict(link_questions=ResearchQuestion.objects.all(), link_selected=selected,
                link_warning=warning, link_ticket=ticket, link_exists=bool(prior))


def link_context(request):
    match = request.resolver_match
    if not settings.NEUROLAB_RESEARCH_ENABLED or not match:
        return {}
    if match.view_name == "trial_detail":
        key = match.kwargs["run_id"]
        try:
            _record("run", key)
        except READ_ERRORS:
            return {"link_warning": "实验文件缺失或异常，原有归属保留。"}
        return _selection("run", key, request.GET.get("context"))
    if match.view_name != "research:detail":
        return {}
    rows = experiment_rows(ExperimentLink.objects.filter(question_id=match.kwargs["pk"]))
    recent = [r["link"].record_id for r in rows if r["href"] and r["summary"]][:2]
    return {"linked_experiments": rows, "linked_pair": recent[::-1]}


def experiment_rows(links):
    rows = []
    for link in links:
        summary = None
        try:
            record = _record(link.kind, link.record_id)
            if link.kind == "run":
                summary = record
            href = _target(link.kind, link.record_id)
        except READ_ERRORS:
            href = ""
        rows.append(dict(link=link, href=href, summary=summary))
    return rows


@require_GET
def confirm(request):
    require_research(request)
    kind = request.GET.get("kind", "")
    key = request.GET.get("record_id", "").strip()
    try:
        points = _record(kind, key)
    except READ_ERRORS:
        return HttpResponseBadRequest("编号无效或原件缺失。请核对类型、编号和隔离目录。")
    if kind == "run":
        return redirect(_target(kind, key))
    return render(request, "research/link_sweep.html", dict(
        record_id=key, points=points, **_selection(kind, key, request.GET.get("context"))))


@require_POST
def save(request):
    require_research(request)
    try:
        kind, key, revision = signing.loads(request.POST.get("ticket", ""), salt="links.save")
        raw = request.POST["question"]
        selected = UUID(raw) if raw else None
        _record(kind, key)
    except (signing.BadSignature, *READ_ERRORS):
        return HttpResponseBadRequest("无法确认记录，未更改归属。请核对编号、原件和问题。")
    try:
        with transaction.atomic():
            if selected and not ResearchQuestion.objects.filter(pk=selected).exists():
                return HttpResponseBadRequest("问题不存在，未更改归属。")
            item = ExperimentLink.objects.filter(kind=kind, record_id=key).first()
            if not item and not revision:
                ExperimentLink.objects.create(kind=kind, record_id=key, question_id=selected)
            elif item and item.question_id == selected:
                pass
            elif item and item.revision == revision:
                item.revision += 1
                item.question_id = selected
                item.save(update_fields=["revision", "question", "updated_at"])
            else:
                return render(request, "research/link_conflict.html", {
                    "record_id": key, "record_url": _target(kind, key),
                }, status=409)
    except DatabaseError:
        return HttpResponse(f"归属未保存。实验原件仍在，请回到实验记录按 {kind} 编号 {key} 补挂。", status=503)
    if selected:
        return redirect("research:detail", pk=selected)
    return redirect(_target(kind, key))
