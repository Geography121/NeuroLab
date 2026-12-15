"""跨入口提问、索引身份和首页续研，全部使用测试库。"""
from types import SimpleNamespace
from unittest.mock import patch
from uuid import uuid4

from django.utils import timezone

from .models import NoteIndex, ZoteroCacheState, ZoteroItem, ResearchFocus, ResearchQuestion
from .test_research_questions import ResearchSchemaCase


class SourceTests(ResearchSchemaCase):
    url = "/research/new/"

    def save(self, **query):
        form = self.client.get(self.url, query)
        self.assertEqual(form.status_code, 200)
        reply = self.client.post(self.url, {"title": "这说明什么？", "ticket": form.context["ticket"],
                                            "duration": "999", "key": "被替换"})
        self.assertEqual(reply.status_code, 302)
        return self.client.get(reply.url)

    def test_observations(self):
        for duration, count in [(20, 0), (100, 3), (1000, 33)]:
            page = self.save(kind="window", duration=duration)
            self.assertContains(page, f"/#observe-{duration}")
            self.assertEqual(page.context["source"]["count"], count)
            self.assertNotContains(page, "999 ms")
        self.assertFalse(ResearchFocus.objects.exists())
        self.assertContains(self.client.get("/"), "最近提问")
        self.assertNotContains(self.client.get("/"), 'id="resume-question"')

    def test_local_reading_and_atlas(self):
        for section in ("lif-entry", "lif-paper", "lif-tau", "lif-derivative"):
            page = self.save(kind="reading", section=section)
            self.assertContains(page, "/lab/scope/#" + section)
        page = self.save(kind="atlas", place="pons", x=3, y=-26, z=-32, cross=0)
        self.assertContains(page, "#pons?x=3&amp;y=-26&amp;z=-32&amp;cross=0")

    def test_unknown_sources(self):
        for query in [dict(kind="window", duration=21), dict(kind="reading", section="//wrong"),
                      dict(kind="atlas", place="free", x=200, y=1, z=1), dict(kind="note", key="missing")]:
            self.assertEqual(self.client.get(self.url, query).status_code, 400)
        self.assertFalse(ResearchQuestion.objects.exists())

    def test_rebuilt_index(self):
        note = NoteIndex.objects.create(note_id="stable", title="原始标题", relative_path="source.md",
                                        updated_at=timezone.now())
        page = self.save(kind="note", key=note.note_id, q="不应保存的检索词")
        url = page.wsgi_request.path
        self.assertNotIn("q", page.context["source"])
        NoteIndex.objects.filter(pk=note.pk).update(note_id="changed")
        self.assertContains(self.client.get(url), "找不到原条目")
        replacement = NoteIndex.objects.create(note_id="stable", title="新标题", relative_path="new.md",
                                               updated_at=timezone.now())
        new = self.client.get(url)
        self.assertContains(new, "原始标题")
        self.assertContains(new, f"/notes/{replacement.pk}/")

    @patch("core.views._paper_cache")
    def test_library_identity(self, cache):
        state = ZoteroCacheState.objects.create(pk=1, server_id="first")
        cache.return_value = (None, SimpleNamespace(state=state, trusted=True, notice=""))
        item = ZoteroItem.objects.create(item_key="ABCD1234", title="文献标题", item_type="book")
        detail = self.client.get("/papers/ABCD1234/")
        data = dict(kind="paper", key=item.item_key, origin=detail.context["paper_origin"])
        page = self.save(**data)
        self.assertContains(page, "/papers/ABCD1234/")
        state.server_id = "second"
        state.save()
        self.assertEqual(self.client.get(self.url, data).status_code, 400)
        self.assertContains(self.client.get(page.wsgi_request.path), "找不到原条目")

    def test_resume_only_explicit_selection(self):
        chosen = self.save(kind="window", duration=20).context["question"]
        ResearchFocus.objects.create(question=chosen, submission=uuid4())
        ResearchQuestion.objects.create(title="刚刚提出的另一个问题")
        self.assertEqual(self.client.get("/research/").context["overview"][0]["node"], chosen)
        self.assertContains(self.client.get("/"), 'href="/#observe-20"')
