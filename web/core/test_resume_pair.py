"""首页按主动选择的问题查找双格原件。"""
from types import SimpleNamespace
from unittest.mock import patch
from uuid import uuid4

from .lab_runs import LabRunSummary
from .models import ResearchFocus, ResearchQuestion
from .templatetags.grid_evidence import STANDARD
from .test_research_questions import ResearchSchemaCase


class ResumePairTests(ResearchSchemaCase):
    def test_match_beyond_recent_links(self):
        source = dict(kind="grid", pa=400, ms=20, count=0, first=28,
                      reference=dict(pa=400, ms=100, count=3, first=28))
        node = ResearchQuestion.objects.create(title="双格", source=source)
        self.assertNotContains(self.client.get("/"), 'id="resume-pair"')
        ResearchFocus.objects.create(question=node, submission=uuid4())
        page = self.client.get("/")
        self.assertContains(page, "尚无匹配的可读运行", count=2)
        self.assertContains(page, "#question-experiment")
        self.assertNotContains(page, 'id="resume-compare"')

        runs = {}
        for key, ms in [("ref", 100), ("cur", 20), ("x", 50), ("y", 60)]:
            node.experiment_links.create(kind="run", record_id=key)
            runs[key] = LabRunSummary(key, current_na=.4, duration_ms=ms, spike_count=0)

        def detail(key, root):
            return SimpleNamespace(summary=runs[key], parameters=STANDARD)

        with patch("core.link_views._record", side_effect=lambda kind, key: runs[key]), \
             patch("core.link_views._target", return_value="/run/"), \
             patch("core.templatetags.grid_evidence.load_run_detail", side_effect=detail):
            page = self.client.get("/")
        self.assertContains(page, 'id="resume-compare"')
        self.assertContains(page, "?a=cur&amp;b=ref")
        self.assertContains(page, "计数不同")
        self.assertEqual(len(page.context["resume_runs"]), 2)
