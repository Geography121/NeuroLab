"""页面凭证只含问题、访问标识和稳定的站内对象标识。"""
from uuid import UUID

from django.conf import settings
from django.core import signing
from django.db import DatabaseError
from django.http import HttpResponse, HttpResponseBadRequest
from django.shortcuts import get_object_or_404
from django.urls import reverse
from django.views.decorators.http import require_POST

from .models import NoteIndex, ZoteroCacheState, ZoteroItem
from .research_models import ResearchQuestion
from .research_views import require_research


PAGES = {
    "courses": "打开课程页",
    "scope": "进入放电演示", "atlas": "打开脑图谱", "notes_list": "打开知识笔记",
    "papers_list": "打开文献库", "lab_index": "打开实验记录",
    "note_detail": "打开笔记", "paper_detail": "打开文献",
}
SALT = "research.activity"


def object_key(match):
    if match.url_name == "note_detail":
        return NoteIndex.objects.filter(pk=match.kwargs["pk"]).values_list("note_id", flat=True).first()
    if match.url_name == "paper_detail":
        library = ZoteroCacheState.objects.values_list("server_id", flat=True).first()
        key = match.kwargs["item_key"].upper()
        if library and ZoteroItem.objects.filter(item_key=key).exists():
            return f"{library}:{key}"
        return None
    return ""


def activity_context(request):
    match = request.resolver_match
    if not settings.NEUROLAB_RESEARCH_ENABLED or not match:
        return {}
    if match.view_name == "research:detail":
        node = ResearchQuestion.objects.get(pk=match.kwargs["pk"])
        return {"activity_topic": node, "activity_rows": timeline(node)}
    if match.url_name not in PAGES:
        return {}
    context = {"activity_tool": True}
    try:
        question = UUID(request.GET.get("research", ""))
        visit = UUID(request.GET.get("visit", ""))
    except ValueError:
        return context
    node = ResearchQuestion.objects.filter(pk=question).first()
    if not node:
        return context
    key = object_key(match)
    context["activity_topic"] = node
    if key is not None:
        context["activity_ticket"] = signing.dumps(
            [str(node.pk), str(visit), match.url_name, key], salt=SALT)
    return context


@require_POST
def record(request):
    require_research(request)
    try:
        topic, visit, kind, key = signing.loads(request.POST.get("ticket", ""), salt=SALT)
        if request.POST.get("external"):
            # 不接收链接地址、检索条件或外站内容。
            visit, kind, key = UUID(request.POST["external"]), "external", ""
    except (signing.BadSignature, ValueError):
        return HttpResponseBadRequest("活动凭证无效")
    node = get_object_or_404(ResearchQuestion, pk=topic)
    try:
        saved, _ = node.activities.get_or_create(visit=visit, defaults={"kind": kind, "object_key": key})
    except DatabaseError:
        return HttpResponse("活动未记录", status=503)
    if (saved.kind, saved.object_key) != (kind, key):
        return HttpResponse("访问标识冲突", status=409)
    return HttpResponse(status=204)


def timeline(node):
    # 分支创建时间来自原始问题，避免通过观察页面重复写入同一件事。
    rows = [dict(at=q.created_at, label=f"创建子问题 · {q.title}",
                 url=reverse("research:detail", args=[q.pk])) for q in node.children.all()]
    events = list(node.activities.all())
    notes = dict(NoteIndex.objects.filter(
        note_id__in=[e.object_key for e in events if e.kind == "note_detail"]
    ).values_list("note_id", "pk"))
    library = ZoteroCacheState.objects.values_list("server_id", flat=True).first()
    papers = {f"{library}:{key}": key for key in ZoteroItem.objects.filter(
        item_key__in=[e.object_key.rsplit(":", 1)[-1] for e in events if e.kind == "paper_detail"]
    ).values_list("item_key", flat=True)}
    for event in events:
        label, url = PAGES.get(event.kind, "打开外部链接"), ""
        if event.kind in ("note_detail", "paper_detail"):
            identity = (notes if event.kind == "note_detail" else papers).get(event.object_key)
            if identity:
                url = reverse(event.kind, args=[identity])
            else:
                label += " · 来源已失效"
        elif event.kind in PAGES:
            url = reverse(event.kind)
        rows.append(dict(at=event.created_at, label=label, url=url))
    return sorted(rows, key=lambda row: row["at"], reverse=True)
