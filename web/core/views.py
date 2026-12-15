"""NeuroLab 页面视图（A1 首页；A2 课程与主题；A3 笔记与搜索；A5 文献；A6 实验）。"""

import platform
from urllib.parse import urlencode

import django
from django.conf import settings
from django.contrib import messages
from django.core.signing import Signer
from django.core.paginator import Paginator
from django.db.models import Count, Q
from django.http import FileResponse, Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.http import require_GET, require_POST

from . import lab_runs, notes, zotero
from .models import NoteIndex, Resource, Topic, ZoteroItem

CURRENT_STAGE = "A6"


@require_GET
def lif_grid(request):
    from .lif_grid import MS, PA, TRACES, cell
    try:
        selected = cell(int(request.GET.get("pa", "400")), int(request.GET.get("ms", "20")))
    except ValueError:
        raise Http404("未收录的电流或观察窗")
    rows = [(pa, [cell(pa, ms) for ms in MS]) for pa in PA]
    return render(request, "core/grid.html", {
        "selected": selected, "durations": MS, "rows": rows, "traces": TRACES, "scan_enabled": True,
        "points": [point for _, row in rows for point in row],
    })

# 仍在规划中的栏目（A3 起逐项开放），只标注、不给链接。
PLANNED_SECTIONS = [
    {
        "name": "研究",
        "summary": "研究疑问、假设、复现实验与实验日志。",
        "phase": "后续阶段",
    },
]


# 首页课程排序：学习中 → 未开始 → 已完成
STATUS_ORDER = {
    Resource.Status.DOING: 0,
    Resource.Status.TODO: 1,
    Resource.Status.DONE: 2,
}

COURSE_LIMIT = 6
TOPIC_LIMIT = 12
RECENT_NOTE_LIMIT = 5
NOTES_PER_PAGE = 20
PAPERS_PER_PAGE = 30


def home(request):
    """汇总本机课程、主题、笔记索引、文献数量与最近保存的模拟。"""
    courses = list(
        Resource.objects.filter(type=Resource.Type.COURSE)
        .select_related("topic")
        .annotate(
            total_lessons=Count("children", distinct=True),
            done_lessons=Count(
                "children",
                filter=Q(children__status=Resource.Status.DONE),
                distinct=True,
            ),
        )
        .order_by("-updated_at")
    )
    # 先按更新时间倒序（上面的 order_by），再用稳定排序把“学习中”提到最前
    courses.sort(key=lambda course: STATUS_ORDER.get(course.status, 9))
    courses = courses[:COURSE_LIMIT]

    topics = list(
        Topic.objects.annotate(resource_total=Count("resources")).order_by(
            "-resource_total", "name"
        )[:TOPIC_LIMIT]
    )

    recent_notes = list(
        NoteIndex.objects.prefetch_related("topics")[:RECENT_NOTE_LIMIT]
    )

    # 运行记录直接读磁盘；目录不存在时为空列表，首页照常渲染。
    lab_summaries = lab_runs.list_lif_runs()

    context = {
        "stage": CURRENT_STAGE,
        "courses": courses,
        "compare_recent": [run for run in lab_summaries if run.ok][:2],
        "topics": topics,
        "recent_notes": recent_notes,
        "planned_sections": PLANNED_SECTIONS,
        "paper_total": ZoteroItem.objects.count(),
        "lab_run_total": len(lab_summaries),
        "lab_run_latest": lab_summaries[0] if lab_summaries else None,
        "lab_runs_root": str(lab_runs.runs_root()),
        "django_version": django.get_version(),
        "python_version": platform.python_version(),
    }

    return render(request, "core/home.html", context)


def atlas(request):
    """本地标准脑三视图。"""
    return render(request, "core/atlas.html")


def scope(request):
    """浏览预计算的单神经元记录。"""
    return render(request, "core/scope.html")


def _library_suffix(query, page):
    """仅保留检索词和页码，返回目的地由站内路由固定。"""
    params = {"q": query} if query else {}
    page = str(page or "")
    if page.isascii() and page.isdigit() and len(page) <= 9 and int(page) > 1:
        params["page"] = page
    return "?" + urlencode(params) if params else ""


def notes_list(request):
    """笔记列表与搜索：浏览走数据库索引，正文匹配按需读取文件。"""
    query = (request.GET.get("q") or "").strip()
    if query:
        result = notes.search_notes(query)
        items = [
            {"note": hit.note, "snippet": hit.snippet, "matched": hit.matched}
            for hit in result.hits
        ]
        truncated = result.truncated
    else:
        items = [
            {"note": note, "snippet": "", "matched": "meta"}
            for note in NoteIndex.objects.prefetch_related("topics")
        ]
        truncated = False

    paginator = Paginator(items, NOTES_PER_PAGE)
    page_obj = paginator.get_page(request.GET.get("page"))

    context = {
        "stage": CURRENT_STAGE,
        "query": query,
        "list_suffix": _library_suffix(query, page_obj.number),
        "page_obj": page_obj,
        "result_total": len(items),
        "truncated": truncated,
        "notes_dir": str(settings.NOTES_ROOT),
        "indexed_total": NoteIndex.objects.count(),
        "last_indexed": NoteIndex.objects.order_by("-indexed_at")
        .values_list("indexed_at", flat=True)
        .first(),
    }
    return render(request, "core/notes_list.html", context)


def note_detail(request, pk):
    """阅读一篇笔记；正文在请求时从 Markdown 文件读取。"""
    note = get_object_or_404(NoteIndex.objects.prefetch_related("topics"), pk=pk)
    document = None
    error = ""
    try:
        document = notes.read_note(note.relative_path)
    except notes.NoteError as exc:
        error = f"{exc}。请确认文件仍在笔记目录内，然后重建索引。"
    context = {
        "stage": CURRENT_STAGE,
        "note": note,
        "list_suffix": _library_suffix(request.GET.get("q", "").strip(), request.GET.get("page")),
        "document": document,
        "error": error,
    }
    status = 404 if error else 200
    return render(request, "core/notes_detail.html", context, status=status)


def _paper_cache():
    """探测一次 Zotero，并判断当前缓存是否可以展示。"""
    probe = zotero.probe()
    return probe, zotero.cache_ownership(probe)


def papers_list(request):
    """文献列表：只展示与当前 Zotero Server ID 一致的可重建缓存。"""
    probe, ownership = _paper_cache()
    queryset = (
        ZoteroItem.objects.all() if ownership.trusted else ZoteroItem.objects.none()
    )
    query = request.GET.get("q", "").strip()
    if query:
        queryset = queryset.filter(
            Q(title__icontains=query) | Q(creators__icontains=query) | Q(doi__icontains=query)
        )
    paginator = Paginator(queryset, PAPERS_PER_PAGE)
    page_obj = paginator.get_page(request.GET.get("page"))

    context = {
        "stage": CURRENT_STAGE,
        "probe": probe,
        "ownership": ownership,
        "cache_state": ownership.state,
        "cache_trusted": ownership.trusted,
        "cache_notice": ownership.notice,
        "page_obj": page_obj,
        "total": paginator.count,
        "query": query,
        "list_suffix": _library_suffix(query, page_obj.number),
        "zotero_deeplink_enabled": bool(
            getattr(settings, "ZOTERO_DEEPLINK_ENABLED", False)
        ),
    }
    return render(request, "core/papers_list.html", context)


def paper_detail(request, item_key):
    """展示一条 Zotero 文献的基础元数据；缓存隔离时不透出旧内容。"""
    probe, ownership = _paper_cache()
    key = (item_key or "").strip().upper()
    item = None
    if ownership.trusted:
        item = get_object_or_404(ZoteroItem, item_key=key)

    context = {
        "stage": CURRENT_STAGE,
        "probe": probe,
        "ownership": ownership,
        "cache_state": ownership.state,
        "cache_trusted": ownership.trusted,
        "cache_notice": ownership.notice,
        "item": item,
        "paper_origin": Signer(salt="research.library").signature(
            f"{ownership.state.server_id}:{key}") if item and ownership.state else "",
        "list_suffix": _library_suffix(request.GET.get("q", "").strip(), request.GET.get("page")),
        "zotero_deeplink_enabled": bool(
            getattr(settings, "ZOTERO_DEEPLINK_ENABLED", False)
        ),
    }
    return render(request, "core/papers_detail.html", context)


@require_POST
def papers_sync(request):
    """手动刷新缓存；这是网站唯一会更新 Zotero 缓存数据的入口。"""
    try:
        report = zotero.sync_cache()
    except zotero.ZoteroError as exc:
        messages.error(request, f"未能刷新 Zotero 缓存：{exc}")
    else:
        messages.success(request, f"Zotero 缓存已刷新：{report.summary()}。")
    suffix = _library_suffix(request.GET.get("q", "").strip(), request.GET.get("page"))
    return redirect(reverse("papers_list") + suffix)


def lab_index(request):
    """实验入口：列出 `data/runs/` 中的 LIF 运行记录；只读，不写磁盘。"""
    from .lab_service import service
    from .studio_service import service as studio
    summaries = lab_runs.list_lif_runs()
    trials = lab_runs.list_lif_runs(settings.TRIAL_RUNS_ROOT)
    choices = [(run.run_id, run, "试运行") for run in trials if run.ok]
    choices.extend(("archive:" + run.run_id, run, "历史记录") for run in summaries if run.ok)
    first = request.GET.get("first")
    if first and any(key == first for key, _, _ in choices):
        choices.sort(key=lambda row: row[0] != first)
    context = {
        "stage": CURRENT_STAGE,
        "runs": summaries,
        "tool_status": service.status(),
        "studio_running": studio.running(),
        "trial_runs": trials,
        "compare_choices": choices,
        "run_total": len(summaries),
        "broken_total": sum(1 for summary in summaries if not summary.ok),
        "runs_root": str(lab_runs.runs_root()),
    }
    return render(request, "core/lab_index.html", context)


def lab_run_detail(request, run_id, trial=False):
    """单次运行详情：字段来自 run.json，图片与 trace 走独立的只读文件视图。"""
    detail = None
    error = ""
    try:
        detail = lab_runs.load_run_detail(run_id, settings.TRIAL_RUNS_ROOT if trial else None)
    except lab_runs.LabRunNotFound as exc:
        raise Http404(str(exc)) from exc
    except lab_runs.LabRunFormatError as exc:
        # 损坏的记录仍然可访问，但只提示问题，不显示猜测出来的数值。
        error = f"这条运行记录无法读取：{exc}"

    context = {
        "stage": CURRENT_STAGE,
        "run_id": run_id,
        "trial": trial,
        "file_route": "trial_file" if trial else "lab_run_file",
        "detail": detail,
        "error": error,
        "runs_root": str(settings.TRIAL_RUNS_ROOT if trial else lab_runs.runs_root()),
    }
    return render(request, "core/lab_run_detail.html", context)


def lab_run_file(request, run_id, file_name, trial=False):
    """只读发送运行产物；文件名必须在白名单内，解析后仍需位于该运行目录。"""
    try:
        path = lab_runs.resolve_run_file(run_id, file_name, settings.TRIAL_RUNS_ROOT if trial else None)
    except lab_runs.LabRunNotFound as exc:
        raise Http404(str(exc)) from exc

    response = FileResponse(
        path.open("rb"), content_type=lab_runs.file_content_type(file_name)
    )
    if lab_runs.file_is_download(file_name):
        response["Content-Disposition"] = f'attachment; filename="{file_name}"'
    return response


