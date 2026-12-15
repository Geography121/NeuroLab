"""隔离检查短窗、跨库同编号及异常记录。"""
from pathlib import Path
from uuid import uuid4

from django.urls import reverse

from .models import ExperimentLink, ResearchQuestion
from .test_research_questions import ResearchSchemaCase
from .tests import LAB_RUN_ID, lab_run_document, write_lab_run


class CompareTests(ResearchSchemaCase):
    def setUp(self):
        root = Path(__file__).resolve().parents[2] / ".verify-neurolab" / ("compare-" + uuid4().hex)
        self.enterContext(self.settings(LAB_RUNS_ROOT=root / "archive", TRIAL_RUNS_ROOT=root / "trial"))
        self.url = reverse("compare")
        self.keys = {"a": "archive:" + LAB_RUN_ID, "b": LAB_RUN_ID}
        write_lab_run(root / "archive")
        doc = lab_run_document(LAB_RUN_ID)
        doc["simulation"]["duration_ms"] = 20
        doc["simulation"]["input"]["current_na"] = 0.4
        doc["analysis"].update(spike_count=0, first_spike_ms=None, mean_rate_hz=None, analytic_rate_hz=33.64)
        write_lab_run(root / "trial", document=doc, artifact_names=())

    def test_cross_library_and_owner(self):
        q = ResearchQuestion.objects.create(title="观察窗是否足够？")
        ExperimentLink.objects.create(kind="run", record_id=LAB_RUN_ID, question=q)
        page = self.client.get(self.url, self.keys)
        for text in ("窗内未见", "间隔不足", "原图缺失", "多项条件不同", "ask-compare", q.title,
                     reverse("lab_run_detail", args=[LAB_RUN_ID]) + '"',
                     reverse("trial_detail", args=[LAB_RUN_ID]) + '"'):
            self.assertContains(page, text, count=1)
        self.assertEqual(dict((name, b) for name, _, b in page.context["results"])["窗口计数率 · Hz"], "0")

    def test_errors_and_read_only(self):
        self.assertEqual(self.client.get(self.url, {"a": LAB_RUN_ID, "b": LAB_RUN_ID}).status_code, 400)
        self.assertEqual(self.client.get(self.url, dict(self.keys, b="../x")).status_code, 404)
        self.assertEqual(self.client.post(self.url, self.keys).status_code, 405)
        with self.settings(NEUROLAB_RESEARCH_ENABLED=False), self.assertNumQueries(0):
            self.assertNotContains(self.client.get(self.url, self.keys), "ask-compare")
