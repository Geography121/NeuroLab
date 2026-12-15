"""研究功能使用 Django 迁移创建的临时测试库。"""
from pathlib import Path
from uuid import uuid4
from django.contrib import admin
from django.core.exceptions import ValidationError
from django.test import TestCase, override_settings
from django.urls import reverse

from .research_models import ResearchQuestion
from .tests import LAB_RUN_ID, write_lab_run


@override_settings(NEUROLAB_RESEARCH_ENABLED=False)
class ClosedResearchTests(TestCase):
    def test_no_query_when_disabled(self):
        self.assertFalse(admin.site.is_registered(ResearchQuestion))
        with self.assertNumQueries(0):
            self.assertEqual(self.client.get("/research/").status_code, 404)
            self.assertEqual(self.client.post("/research/new/", {}).status_code, 404)
            self.assertNotContains(self.client.get("/lab/scope/"), 'id="ask-source"')


@override_settings(NEUROLAB_RESEARCH_ENABLED=True)
class ResearchSchemaCase(TestCase):
    """在测试库中开启研究功能。"""


class QuestionTests(ResearchSchemaCase):

    def create(self, title, parent="", **params):
        url = reverse("research:ask")
        response = self.client.get(url, params)
        data = dict(title=title, parent=parent, ticket=response.context["ticket"])
        first = self.client.post(url, data)
        self.assertEqual(first.status_code, 302)
        self.assertEqual(self.client.post(url, data).url, first.url)
        return self.client.get(first.url)

    def test_branch_and_cycle(self):
        root = self.create("起点").context["question"]
        self.create("另一个起点")
        branch = self.create("分支", root.pk)
        self.assertContains(branch, "返回上级")
        self.assertContains(branch, "<details open>")
        self.assertContains(branch, "另一个起点")
        self.assertEqual(ResearchQuestion.objects.count(), 3)
        for parent in (root, branch.context["question"]):
            root.parent = parent
            with self.assertRaises(ValidationError):
                root.save()
            root.refresh_from_db()
            self.assertIsNone(root.parent)

    def test_scope(self):
        page = self.create("为何没有放电？", kind="scope", pa="375", ref="400", sample="201")
        self.assertContains(page, "预计算演示")
        self.assertContains(page, "20.1 ms")
        self.assertContains(page, "/lab/scope/#pa=375&amp;sample=201&amp;ref=400")
        self.assertContains(self.client.get(page.request["PATH_INFO"]), "0.375 nA")

    def test_invalid_source_or_ticket(self):
        url = reverse("research:ask")
        self.assertEqual(self.client.get(url, {"kind": "scope", "sample": 1001}).status_code, 400)
        self.assertEqual(self.client.get(url, {"kind": "run", "run_id": "../"}).status_code, 400)
        self.assertEqual(self.client.post(url, {"title": "疑问", "ticket": "非法"}).status_code, 400)
        self.assertFalse(ResearchQuestion.objects.exists())

    def test_record_snapshot(self):
        root = Path(__file__).resolve().parents[2] / ".verify-neurolab" / ("origin-" + uuid4().hex)
        with self.settings(LAB_RUNS_ROOT=root):
            write_lab_run(root)
            page = self.create("为何如此？", kind="run", run_id=LAB_RUN_ID)
            self.assertContains(page, "正式运行")
            self.assertContains(page, "0.500 nA")
            self.assertContains(page, f"/lab/runs/{LAB_RUN_ID}/")
