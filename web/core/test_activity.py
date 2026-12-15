"""只在内存中交替打开两个分支，验证刷新、重放与失效来源。"""
from uuid import uuid4

from django.test import Client
from django.urls import reverse
from django.utils import timezone

from .models import NoteIndex, ResearchActivity, ResearchQuestion
from .test_research_questions import ResearchSchemaCase


class ActivityTests(ResearchSchemaCase):
    def setUp(self):
        self.a = ResearchQuestion.objects.create(title="主问题")
        self.b = ResearchQuestion.objects.create(title="子问题", parent=self.a)
        self.post = reverse("activity:record")

    def visit(self, topic, path, **extra):
        params = dict(research=topic.pk, visit=uuid4(), **extra)
        response = self.client.get(path, params)
        self.assertContains(response, topic.title)
        return response.context["activity_ticket"]

    def test_course_is_an_open_event_only(self):
        ticket = self.visit(self.a, "/courses/")
        for _ in range(2):
            self.assertEqual(self.client.post(self.post, {"ticket": ticket}).status_code, 204)
        self.assertEqual(self.a.activities.get().kind, "courses")
        self.assertContains(self.client.get(reverse("research:detail", args=[self.a.pk])), "打开课程页")
        self.assertNotContains(self.client.get("/courses/"), "activity.js")

    def test_two_tabs_and_free_exploration(self):
        first = self.visit(self.a, "/notes/", q="私人检索词")
        second = self.visit(self.b, "/lab/scope/")
        for ticket in [second, first, second]:
            response = self.client.post(self.post, dict(ticket=ticket))
            self.assertEqual(response.status_code, 204)
        self.assertEqual(self.a.activities.get().kind, "notes_list")
        self.assertEqual(self.b.activities.get().kind, "scope")
        self.assertEqual(self.a.activities.get().object_key, "")
        self.assertNotContains(self.client.get("/atlas/"), "activity.js")
        self.assertContains(self.client.get("/lab/scope/"), "自由探索")
        page = self.client.get(reverse("research:detail", args=[self.a.pk]))
        self.assertContains(page, "创建子问题 · 子问题")
        self.assertNotContains(page, "进入放电演示")
        self.assertNotContains(page, "私人检索词")
        self.assertEqual(ResearchActivity.objects.count(), 2)

    def test_time_source_and_external_action(self):
        ticket = self.visit(self.b, "/atlas/")
        self.client.post(self.post, dict(ticket=ticket))
        self.client.post(self.post, dict(ticket=ticket, external=uuid4(), url="忽略此字段"))
        page = self.client.get(reverse("research:detail", args=[self.b.pk]))
        events = page.context["activity_rows"]
        self.assertEqual([e["url"] for e in events], ["", "/atlas/"])
        self.assertContains(page, "打开外部链接")
        self.assertNotContains(page, "忽略此字段")

    def test_missing_and_reindexed_note(self):
        self.b.activities.create(kind="note_detail", object_key="note-01", visit=uuid4())
        url = reverse("research:detail", args=[self.b.pk])
        self.assertContains(self.client.get(url), "来源已失效")
        note = NoteIndex.objects.create(note_id="note-01", title="样本", relative_path="sample.md",
                                        updated_at=timezone.now())
        self.assertContains(self.client.get(url), f'href="/notes/{note.pk}/"')

    def test_reject_modified_ticket_and_closed_feature(self):
        ticket = self.visit(self.a, "/atlas/")
        self.assertEqual(self.client.post(self.post, dict(ticket=ticket+"!")).status_code, 400)
        self.assertEqual(Client(enforce_csrf_checks=True).post(self.post, dict(ticket=ticket)).status_code, 403)
        with self.settings(NEUROLAB_RESEARCH_ENABLED=False):
            self.assertEqual(self.client.post(self.post, dict(ticket=ticket)).status_code, 404)
        self.assertFalse(ResearchActivity.objects.exists())
