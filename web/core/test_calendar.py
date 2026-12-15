"""隔离验证北京时间跨日回看与继续位置。"""
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from .journal_models import ResearchFocus
from .models import ResearchQuestion
from .test_research_questions import ResearchSchemaCase
from .tests import LAB_RUN_ID, write_lab_run


class CalendarTests(ResearchSchemaCase):
    def setUp(self):
        self.url = reverse("research:calendar")
        self.midnight = datetime(2025, 12, 31, 16, tzinfo=timezone.utc)
        self.runs = Path(__file__).resolve().parents[2] / ".verify-neurolab" / uuid4().hex
        self.enterContext(self.settings(TRIAL_RUNS_ROOT=self.runs, LAB_RUNS_ROOT=self.runs))

    def test_midnight_and_read_only_revisit(self):
        before = self.midnight - timedelta(microseconds=1)
        with patch("django.utils.timezone.now", return_value=before):
            old = ResearchQuestion.objects.create(title="旧问题的观察窗口")
            old.journal.create(id=uuid4(), thought="昨夜未见放电", next_step="明天再看")
        with patch("django.utils.timezone.now", return_value=self.midnight):
            new = ResearchQuestion.objects.create(title="新问题的刺激强度")
            old.journal.create(id=uuid4(), thought="延长窗口后看到峰值", next_step="重复长窗实验")
        focus = ResearchFocus.objects.create(submission=uuid4(), question=new)

        with CaptureQueriesContext(connection) as queries:
            latest = self.client.get(self.url)
            today = self.client.get(self.url, {"day": "2026-01-01"})
            yesterday = self.client.get(self.url, {"day": "2025-12-31"})
        for page in (latest, today):
            self.assertContains(page, new.title)
            self.assertContains(page, "延长窗口后看到峰值")
            self.assertContains(page, "重复长窗实验")
            self.assertNotContains(page, "昨夜未见放电")
            self.assertNotContains(page, "明天再看")
        self.assertContains(yesterday, old.title)
        self.assertContains(yesterday, "昨夜未见放电")
        self.assertContains(yesterday, "明天再看")
        self.assertNotContains(yesterday, "延长窗口后看到峰值")
        self.assertNotContains(yesterday, "重复长窗实验")
        for query in queries:
            self.assertNotRegex(query["sql"], r"(?i)^\s*(INSERT|UPDATE|DELETE|REPLACE)\b")
        self.assertEqual(ResearchFocus.objects.get().question_id, focus.question_id)

    def test_link_uses_update_day(self):
        write_lab_run(self.runs)
        with patch("django.utils.timezone.now", return_value=self.midnight - timedelta(days=1)):
            question = ResearchQuestion.objects.create(title="比较峰值")
            link = question.experiment_links.create(kind="run", record_id=LAB_RUN_ID)
        with patch("django.utils.timezone.now", return_value=self.midnight):
            link.revision += 1
            link.save()
        self.assertContains(self.client.get(self.url), LAB_RUN_ID)
        self.assertContains(self.client.get(self.url, {"day": "2026-01-01"}), LAB_RUN_ID)
        self.assertNotContains(self.client.get(self.url, {"day": "2025-12-31"}), LAB_RUN_ID)

    def test_empty_and_invalid_dates(self):
        self.assertEqual(self.client.get(self.url).status_code, 200)
        for day in ("2026-02-29", "20260101", "无效日期"):
            with self.subTest(day=day):
                self.assertEqual(self.client.get(self.url, {"day": day}).status_code, 400)

    def test_disabled(self):
        with self.settings(NEUROLAB_RESEARCH_ENABLED=False), self.assertNumQueries(0):
            self.assertEqual(self.client.get(self.url).status_code, 404)
