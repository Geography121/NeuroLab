"""隔离三日样本，核对回顾的跨日与同日切换。"""
from datetime import datetime
from uuid import uuid4


def seed():
    from django.db import connection
    from django.utils.timezone import make_aware
    from core.journal_models import JournalEntry, ResearchQuestion

    if connection.settings_dict["NAME"] != ":memory:":
        raise RuntimeError("日期样本只允许写入内存库")
    question = ResearchQuestion.objects.create(title="观察窗会改变判断吗？")
    ResearchQuestion.objects.filter(pk=question.pk).update(created_at=make_aware(datetime(2026, 12, 10)))
    for day, hour, thought in [
        (10, 8, "我先猜短窗足够。"),
        (11, 9, "昨天想到要对齐起点。"),
        (12, 8, "早上想先找第一次放电。"),
        (12, 16, "下午决定比较两个观察窗。"),
    ]:
        entry = JournalEntry.objects.create(id=uuid4(), question=question, thought=thought)
        JournalEntry.objects.filter(pk=entry.pk).update(created_at=make_aware(datetime(2026, 12, day, hour)))


def exercise(call, step):
    nav = '.main-nav a[href="/research/"]'
    step(None, f"q('{nav}')", "01-home")
    step(nav, "q('.question-overview h2 a')", "02-questions")
    step(".question-overview h2 a", "q('#review-open')", "03-detail")
    latest = "q('#review-current p')?.innerText==='下午决定比较两个观察窗。'"
    step("#review-open", f"""q('dialog#research-review[open]') && {latest} &&
         q('#review-baseline p')?.innerText==='我先猜短窗足够。'""", "04-earliest")
    step("#review-previous-day", f"""{latest} &&
         q('#review-baseline p')?.innerText==='昨天想到要对齐起点。'""", "05-previous-day")
    call("Emulation.setDeviceMetricsOverride", width=360, height=810, deviceScaleFactor=1, mobile=False)
    step("#review-older", """q('#review-current p')?.innerText==='早上想先找第一次放电。' &&
         innerWidth===360 && ((d)=>d.scrollWidth<=d.clientWidth &&
         d.getBoundingClientRect().left>=0 && d.getBoundingClientRect().right<=360)(
         q('dialog#research-review[open]'))""", "06-same-day-360")
    step("#review-close", "!q('#research-review[open]') && q('#review-open')", "07-closed")
    call("Emulation.clearDeviceMetricsOverride")
    step("#review-open", "q('#research-review[open] #review-current a')", "08-resume")
    step("#review-current a", "document.querySelectorAll('.day-review').length===2", "09-day")
    step(".day-thought ~ .day-thought .day-review", """q('#research-review[open] #review-current p')?.innerText==='早上想先找第一次放电。'""", "10-exact")
