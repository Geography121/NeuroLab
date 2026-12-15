"""显式选择分支，绝不通过全局“当前问题”推断归属。"""
from collections import defaultdict
from urllib.parse import urlencode
from uuid import uuid4

from django import forms
from django.conf import settings
from django.core import signing
from django.core.exceptions import ValidationError
from django.db import DatabaseError, transaction
from django.db.models import Count, OuterRef, Subquery
from django.http import Http404, HttpResponseBadRequest
from django.shortcuts import redirect, render
from django.urls import reverse
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET, require_http_methods

from .lab_runs import LabRunError, PARAMETER_FIELDS, load_run_detail
from .research_models import ResearchQuestion
from .journal_views import journal_context, resume_context


def research_context(request):
    enabled = getattr(settings, "NEUROLAB_RESEARCH_ENABLED", False)
    context = {"research_enabled": enabled}
    if enabled and request.resolver_match and request.resolver_match.url_name == "home":
        context.update(resume_context())
    return context


def require_research(request):
    if not research_context(request)["research_enabled"]:
        raise Http404


def scan_snapshot(query, snapshot):
    """从服务器事件复算四格和游标，拒绝与对角两格不一致的现场。"""
    from .lif_grid import cell
    if len(query.getlist("scan")) != 1 or "reference" not in snapshot:
        raise ValueError
    raw = query["scan"]
    if len(raw) > 80:
        raise ValueError
    low, high, short, long, moment, aligned = raw.split(",")
    ref = snapshot["reference"]
    if [low, high, short, long] != list(map(str, (
            ref["pa"], snapshot["pa"], ref["ms"], snapshot["ms"]))):
        raise ValueError
    if ref["pa"] >= snapshot["pa"] or ref["ms"] >= snapshot["ms"] or aligned not in ("0", "1"):
        raise ValueError
    rows = [cell(p, snapshot["ms"]) for p in (ref["pa"], snapshot["pa"])]
    t = float(moment)
    if moment != (str(int(t)) if t.is_integer() else str(t)):
        raise ValueError
    if t not in (0, ref["ms"], snapshot["ms"]) and not any(t in row["events"] for row in rows):
        raise ValueError
    return dict(raw=raw, moment=t, aligned=aligned == "1", outside=t > ref["ms"],
                counts=[sum(e <= t for e in row["events"]) for row in rows],
                rows=[dict(pa=row["pa"], short=cell(row["pa"], ref["ms"])["count"],
                           long=row["count"]) for row in rows])


def source_snapshot(query):
    kind = query.get("kind", "")
    if kind == "course":
        from .course_views import snapshot
        return snapshot(query)
    if kind == "compare":
        keys = [query.get("a", ""), query.get("b", "")]
        if keys[0] == keys[1]:
            raise ValueError
        records = []
        for key in keys:
            archive = key.startswith("archive:")
            item = load_run_detail(key.removeprefix("archive:"),
                                   None if archive else settings.TRIAL_RUNS_ROOT)
            run = item.summary
            records.append(dict(key=key, archive=archive, run_id=run.run_id, current_na=run.current_na,
                                duration_ms=run.duration_ms, dt_ms=run.dt_ms, count=run.spike_count,
                                model=run.model_id, source_sha256=run.source_sha256,
                                spec_sha256=run.spec_sha256))
        return dict(kind=kind, records=records)
    if kind == "grid":
        from .lif_grid import cell
        if any(len(query.getlist(key)) != 1 for key in ("kind", "pa", "ms")):
            raise ValueError
        pa, ms = int(query["pa"]), int(query["ms"])
        if str(pa) != query["pa"] or str(ms) != query["ms"]:
            raise ValueError
        result = cell(pa, ms)
        snapshot = dict(kind=kind, pa=pa, ms=ms, count=result["count"],
                    first=result["first"], steady=result["steady"], version="LIF-grid-v1",
                    assumptions="恒流，静息起点与复位均为 −70 mV，阈值 −55 mV，"
                                "膜时间常数 10 ms，膜电阻 40 MΩ，不应期 2 ms。")
        if "ref" in query:
            if len(query.getlist("ref")) != 1:
                raise ValueError
            rp, rt = map(int, query["ref"].split("-"))
            if query["ref"] != f"{rp}-{rt}" or (pa, ms) == (rp, rt):
                raise ValueError
            reference = cell(rp, rt)
            snapshot["reference"] = {k: reference[k] for k in ("pa", "ms", "count", "first", "steady")}
            common = min(rt, ms)
            snapshot["common"] = dict(ms=common,
                current=sum(t <= common for t in result["events"]),
                reference=sum(t <= common for t in reference["events"]))
        if "scan" in query:
            snapshot["scan"] = scan_snapshot(query, snapshot)
        return snapshot
    if kind == "window":
        duration = query.get("duration")
        if duration not in {"20", "100", "1000"}:
            raise ValueError
        return dict(kind=kind, current_na=0.4, duration_ms=int(duration),
                    count={"20": 0, "100": 3, "1000": 33}[duration])
    if kind == "reading":
        section = query.get("section")
        if section not in READINGS:
            raise ValueError
        return dict(kind=kind, section=section, title=READINGS[section])
    if kind == "atlas":
        from .atlas_source import snapshot
        return snapshot(query)
    if kind == "note":
        from .models import NoteIndex
        note = NoteIndex.objects.filter(note_id=query.get("key", "")).first()
        if not note:
            raise ValueError
        return dict(kind=kind, key=note.note_id, title=note.title)
    if kind == "paper":
        from .models import ZoteroItem
        from .views import _paper_cache
        _, ownership = _paper_cache()
        if not ownership.trusted or not ownership.state:
            raise ValueError
        key = query.get("key", "")
        expected = signing.Signer(salt="research.library").signature(f"{ownership.state.server_id}:{key}")
        if query.get("origin") != expected:
            raise ValueError
        item = ZoteroItem.objects.filter(item_key=key).first()
        if not item:
            raise ValueError
        return dict(kind=kind, key=item.item_key, library=ownership.state.server_id,
                    title=item.title, doi=item.doi)
    if kind == "scope":
        pa, ref, sample = (query.get(k, "") for k in ("pa", "ref", "sample"))
        currents = {"370", "375", "380", "400"}
        if (pa not in currents or (ref and (ref not in currents or ref == pa))
                or not sample.isascii() or not sample.isdigit() or len(sample) > 4 or int(sample) > 1000):
            raise ValueError
        state = dict(pa=int(pa), sample=int(sample))
        if ref:
            state["ref"] = int(ref)
        return dict(kind=kind, state=state, current_na=int(pa) / 1000,
                    duration_ms=100, sample_ms=int(sample) / 10, dt_ms=0.1)
    if kind == "run":
        record = load_run_detail(query.get("run_id", ""))
        run = record.summary
        return dict(kind=kind, run_id=run.run_id, current_na=run.current_na,
                    duration_ms=run.duration_ms, dt_ms=run.dt_ms,
                    parameters={k: record.model["parameters"][k] for k in PARAMETER_FIELDS})
    if kind:
        raise ValueError
    return {}


READINGS = {
    "lif-entry": "漏电积分发放模型（LIF）",
    "lif-paper": "输入位置会影响放电预测吗？",
    "lif-derivative": "导数 · 此刻的斜率",
    "lif-tau": "时间常数 · 剩余差距",
}


def source_link(source):
    if source.get("kind") == "grid":
        params = {"pa": source["pa"], "ms": source["ms"]}
        if ref := source.get("reference"):
            params["ref"] = f"{ref['pa']}-{ref['ms']}"
        if scan := source.get("scan"):
            params["scan"] = scan["raw"]
            return reverse("lif_grid") + "?" + urlencode(params) + "#factor-study"
        return reverse("lif_grid") + "?" + urlencode(params)
    if source.get("kind") == "course":
        from .course_views import link
        return link(source)
    if source.get("kind") == "compare":
        a, b = source["records"]
        return reverse("compare") + "?" + urlencode(dict(a=a["key"], b=b["key"]))
    if source.get("kind") == "atlas":
        from .atlas_source import link
        return link(source)
    if source.get("kind") == "window":
        return reverse("home") + "#observe-" + str(source["duration_ms"])
    if source.get("kind") == "reading":
        return reverse("scope") + "#" + source["section"]
    if source.get("kind") == "note":
        from .models import NoteIndex
        pk = NoteIndex.objects.filter(note_id=source["key"]).values_list("pk", flat=True).first()
        return reverse("note_detail", args=[pk]) if pk else ""
    if source.get("kind") == "paper":
        from .models import ZoteroCacheState, ZoteroItem
        if (ZoteroCacheState.objects.filter(server_id=source["library"]).exists()
                and ZoteroItem.objects.filter(item_key=source["key"]).exists()):
            return reverse("paper_detail", args=[source["key"]])
        return ""
    if source.get("kind") == "scope":
        return reverse("scope") + "#" + urlencode(source["state"])
    if source.get("kind") == "run":
        return reverse("lab_run_detail", args=[source["run_id"]])
    return ""


class QuestionForm(forms.Form):
    title = forms.CharField(label="我的疑问", max_length=300,
                            widget=forms.Textarea(attrs={"rows": 3, "autofocus": True}))
    parent = forms.ModelChoiceField(ResearchQuestion.objects.all(), required=False,
                                    label="放在哪个问题下", empty_label="独立问题")


@never_cache
@require_http_methods(["GET", "POST"])
def ask(request):
    require_research(request)
    form = QuestionForm(request.POST if request.method == "POST" else None,
                        initial={"parent": request.GET.get("parent")})
    if request.method == "GET":
        try:
            source = source_snapshot(request.GET)
        except (ValueError, LabRunError, OSError):
            return HttpResponseBadRequest("无法确认来源。请从原页面重新提问。")
        # 同一表单重复提交只能产生一个问题，且不能替换原来源。
        ticket = signing.dumps([str(uuid4()), source], salt="research.ask")
    else:
        ticket = request.POST.get("ticket", "")
        try:
            key, source = signing.loads(ticket, salt="research.ask")
        except signing.BadSignature:
            return HttpResponseBadRequest("提问凭证无效，请返回原页面重新提问。")
        if form.is_valid():
            try:
                with transaction.atomic():
                    node, created = ResearchQuestion.objects.get_or_create(
                        pk=key, defaults=dict(source=source, **form.cleaned_data))
                if created or (node.title == form.cleaned_data["title"]
                               and node.parent == form.cleaned_data["parent"]):
                    return redirect("research:detail", pk=node.pk)
                form.add_error(None, "这张表单已经保存过其他内容。请新开一次提问。")
            except (ValidationError, DatabaseError):
                form.add_error(None, "未能保存，请核对上级问题并重试。")
    return render(request, "research/new.html",
                  dict(form=form, ticket=ticket, source=source, source_url=source_link(source)))


@never_cache
@require_GET
def tree(request, pk=None):
    require_research(request)
    questions = ResearchQuestion.objects.all()
    if pk is None:
        from .journal_models import JournalEntry
        last = JournalEntry.objects.filter(question_id=OuterRef("pk")).order_by("-created_at", "-id")
        questions = questions.annotate(
            last_thought=Subquery(last.values("thought")[:1]),
            next_step=Subquery(last.values("next_step")[:1]),
            experiments=Count("experiment_links"),
        ).order_by("created_at", "id")
    nodes = {q.pk: q for q in questions}
    if pk and pk not in nodes:
        raise Http404
    current = nodes.get(pk)
    trail = []
    active = set()
    ancestor = current
    while ancestor and ancestor.pk not in active:
        active.add(ancestor.pk)
        trail.append(ancestor)
        ancestor = nodes.get(ancestor.parent_id)

    children = defaultdict(list)
    for node in nodes.values():
        children[node.parent_id].append(node)

    # 迭代生成折叠结构，避免深树递归和逐个查询子节点。
    rows = []
    stack = list(reversed(children[None]))
    while stack:
        node = stack.pop()
        if node is None:
            rows.append({"end": True})
            continue
        branch = children[node.pk]
        rows.append(dict(node=node, branch=bool(branch), expanded=node.pk in active))
        if branch:
            stack.append(None)
            stack.extend(reversed(branch))
    source = current.source if current else {}
    overview = []
    if current is None:
        from .journal_models import ResearchFocus
        selected = ResearchFocus.objects.order_by("-pk").values_list("question_id", flat=True).first()
        overview = [dict(node=node, parent=nodes.get(node.parent_id), selected=node.pk == selected)
                    for node in reversed(nodes.values())]
        overview.sort(key=lambda row: not row["selected"])
    return render(request, "research/tree.html", dict(
        **(journal_context(current) if current else {}),
        overview=overview,
        rows=rows, question=current, trail=trail[::-1], source=source, source_url=source_link(source)))
