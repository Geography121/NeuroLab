"""按站点日期回看各问题的原始记录，浏览不改变继续位置。"""
from calendar import Calendar
from collections import Counter
from datetime import date

from django.db.models import Count
from django.db.models.functions import TruncDate
from django.http import HttpResponseBadRequest
from django.shortcuts import render
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET

from .journal_models import JournalEntry
from .link_models import ExperimentLink
from .link_views import experiment_rows
from .research_models import ResearchQuestion
from .research_views import require_research


@never_cache
@require_GET
def calendar_view(request):
    require_research(request)
    raw = request.GET.get("day")
    if raw is not None:
        try:
            day = date.fromisoformat(raw)
            if day.isoformat() != raw or day.year < 1000:
                raise ValueError
        except ValueError:
            return HttpResponseBadRequest("请使用 YYYY-MM-DD 格式的有效日期。")

    links = ExperimentLink.objects.exclude(question=None)
    counts = Counter()
    for rows, field in ((ResearchQuestion.objects, "created_at"),
                        (JournalEntry.objects, "created_at"), (links, "updated_at")):
        totals = rows.order_by().values(day=TruncDate(field)).annotate(n=Count("pk"))
        counts.update({r["day"]: r["n"] for r in totals})
    if raw is None:
        day = max(counts, default=timezone.localdate())

    def cell(number):
        if number:
            stamp = day.replace(day=number)
            return dict(day=stamp, count=counts[stamp])

    grid = [cell(n) for n in Calendar().itermonthdays(day.year, day.month)]
    questions = ResearchQuestion.objects.filter(created_at__date=day)
    entries = JournalEntry.objects.filter(created_at__date=day).select_related("question")
    records = experiment_rows(links.filter(updated_at__date=day).select_related("question"))
    events = [dict(at=q.created_at, node=q) for q in questions]
    events.extend(dict(at=e.created_at, node=e.question, entry=e) for e in entries)
    events.extend(dict(at=r["link"].updated_at, node=r["link"].question, record=r) for r in records)
    events.sort(key=lambda row: row["at"], reverse=True)
    return render(request, "research/calendar.html", {
        "day": day, "grid": grid, "events": events, "days": len(counts),
        "previous": max((d for d in counts if d < day), default=None),
        "following": min((d for d in counts if d > day), default=None),
        "questions": len(questions), "entries": len(entries), "records": len(records),
    })
