"""隔离验证跨日继续、分支切换、重复提交和失败重试。"""
from datetime import timedelta
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

from django.db import OperationalError
from django.test import Client
from django.urls import reverse
from django.utils import timezone

from .journal_models import JournalEntry, ResearchFocus
from .research_models import ResearchQuestion
from .test_research_questions import ResearchSchemaCase


class JournalTests(ResearchSchemaCase):
    def setUp(self):
        self.root = ResearchQuestion.objects.create(title="为什么没有放电？")
        self.child = ResearchQuestion.objects.create(title="观察窗口太短？", parent=self.root)
        runs = Path(__file__).resolve().parents[2] / ".verify-neurolab" / uuid4().hex
        self.enterContext(self.settings(LAB_RUNS_ROOT=runs))

    def form(self, node, mode="journal_ticket"):
        page = self.client.get(reverse("research:detail", args=[node.pk]))
        return reverse("journal:save", args=[node.pk]), dict(ticket=page.context[mode])

    def test_resume_across_days(self):
        endpoint, data = self.form(self.child)
        data.update(thought="  我猜，20 毫秒太短。\n还不确定。  ", next_step="把观察窗延长。")
        yesterday = timezone.now() - timedelta(days=1)
        with patch("django.utils.timezone.now", return_value=yesterday):
            self.assertEqual(self.client.post(endpoint, data).status_code, 302)
        entry = JournalEntry.objects.get()
        self.assertEqual(entry.thought, data["thought"])
        self.assertEqual(entry.created_at, yesterday)
        self.client.get("/lab/scope/")
        parent = self.client.get(reverse("research:detail", args=[self.root.pk]))
        self.assertContains(parent, self.child.title)
        self.assertNotContains(parent, "把观察窗延长。")
        page = Client().get("/")
        self.assertContains(page, self.child.title)
        self.assertContains(page, "我猜，20 毫秒太短。")
        self.assertContains(page, data["next_step"])
        endpoint, data = self.form(self.child)
        self.client.post(endpoint, dict(data, thought="短窗未必能说明电流太弱。"))
        history = Client().get(reverse("research:detail", args=[self.child.pk]))
        self.assertContains(history, "把观察窗延长。")
        self.assertContains(history, "短窗未必能说明电流太弱。")
        self.assertNotContains(Client().get("/"), "把观察窗延长。")

    def test_retry_does_not_switch_branch(self):
        url, data = self.form(self.root)
        data["thought"] = "仅属于父问题"
        other, choice = self.form(self.child, "focus_ticket")
        self.assertEqual(self.client.post(other, data).status_code, 404)
        self.assertEqual(self.client.post(url, data).status_code, 302)
        self.assertEqual(self.client.post(other, choice).status_code, 302)
        self.assertEqual(self.client.post(url, data).status_code, 302)
        self.assertEqual(JournalEntry.objects.count(), 1)
        self.assertEqual(ResearchFocus.objects.count(), 2)
        page = Client().get("/")
        self.assertContains(page, self.child.title)
        self.assertNotContains(page, "仅属于父问题")
        self.assertNotContains(page, "我的思考")

    def test_storage_failure_and_recovery(self):
        url, data = self.form(self.root)
        self.assertEqual(self.client.post(url, dict(data, thought="  ")).status_code, 400)
        data["thought"] = "中文 <原话>"
        with patch.object(JournalEntry.objects, "create", side_effect=OperationalError):
            failed = self.client.post(url, data)
        self.assertContains(failed, "未保存", status_code=503)
        self.assertContains(failed, "中文 &lt;原话&gt;", status_code=503)
        self.assertFalse(ResearchFocus.objects.exists())
        self.assertEqual(self.client.post(url, data).status_code, 302)
        self.assertEqual(JournalEntry.objects.get().thought, data["thought"])

    def test_disabled(self):
        url, data = self.form(self.root)
        with self.settings(NEUROLAB_RESEARCH_ENABLED=False), self.assertNumQueries(0):
            self.assertEqual(self.client.post(url, dict(data, thought="不保存")).status_code, 404)
