from hashlib import sha256

from django.db.models import Prefetch
from django.shortcuts import render
from django.urls import reverse

from .models import Resource
from .views import STATUS_ORDER


def _origin(item):
    # 标题和学习进度可以变化。仅保留来源摘要，避免保存外站链接参数。
    return sha256(f"{item.pk}\0{item.source_key}\0{item.url}".encode()).hexdigest()


def _resolve(query):
    items = []
    for key, kind in (("course", Resource.Type.COURSE), ("lesson", Resource.Type.LESSON)):
        if key == "lesson" and key not in query:
            break
        pk = str(query.get(key, ""))
        if not pk.isdecimal() or len(pk) > 18:
            raise ValueError
        item = Resource.objects.filter(pk=int(pk), type=kind).first()
        if not item or _origin(item) != query.get(key + "_origin"):
            raise ValueError
        if items and item.parent_resource_id != items[0].pk:
            raise ValueError
        items.append(item)
    return items


def snapshot(query):
    items = _resolve(query)
    lessons = items[0].children.filter(type=Resource.Type.LESSON)
    statuses = list(lessons.values_list("status", flat=True))
    source = dict(kind="course", total=len(statuses), completed=statuses.count(Resource.Status.DONE))
    for item in items:
        source[item.type] = item.pk
        source[item.type + "_origin"] = _origin(item)
        source[item.type + "_title"] = item.title
        source[item.type + "_status"] = item.get_status_display()
    return source


def link(source):
    try:
        target = _resolve(source)[-1]
    except ValueError:
        return ""
    return reverse("courses") + f"?expand={source['course']}#{target.type}-{target.pk}"


def courses(request):
    """按首页顺序展示完整课程，并从已收录章节计算进度。"""
    lessons = Resource.objects.filter(type=Resource.Type.LESSON).order_by("pk")
    catalog = list(
        Resource.objects.filter(type=Resource.Type.COURSE)
        .select_related("topic")
        .prefetch_related(Prefetch("children", queryset=lessons, to_attr="lessons"))
        .order_by("-updated_at", "pk")
    )
    catalog.sort(key=lambda course: STATUS_ORDER.get(course.status, 9))
    for course in catalog:
        course.expanded = (str(course.pk) == request.GET["expand"] if "expand" in request.GET
                           else course.status == Resource.Status.DOING)
        course.origin = _origin(course)
        for lesson in course.lessons:
            lesson.origin = _origin(lesson)
        course.completed = sum(item.status == Resource.Status.DONE for item in course.lessons)
    return render(request, "core/courses.html", {"courses": catalog})
