"""以隔离原件检查反序确认、关联重试与更正。"""
import json
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

from django.db import DatabaseError
from django.urls import reverse

from .link_views import make_context
from .models import ExperimentLink, ResearchQuestion
from .test_research_questions import ResearchSchemaCase
from .tests import LAB_RUN_ID, LAB_RUN_ID_OLDER, write_lab_run


class LinkTests(ResearchSchemaCase):
    def setUp(self):
        self.root = Path(__file__).resolve().parents[2] / ".verify-neurolab" / ("links-" + uuid4().hex) / "runs"
        settings = self.settings(TRIAL_RUNS_ROOT=self.root)
        settings.enable()
        self.addCleanup(settings.disable)
        self.parent = ResearchQuestion.objects.create(title="上级")
        self.child = ResearchQuestion.objects.create(title="分支", parent=self.parent)
        write_lab_run(self.root)
        self.url = reverse("links:save")

    def ticket(self, node, key=LAB_RUN_ID):
        page = self.client.get(reverse("trial_detail", args=[key]), dict(context=make_context(node)))
        self.assertContains(page, f'value="{node.pk}" selected')
        return dict(ticket=page.context["link_ticket"], question=str(node.pk))

    def test_reverse_order_correction_and_detach(self):
        write_lab_run(self.root, LAB_RUN_ID_OLDER)
        files = {p: p.read_bytes() for p in self.root.glob("*/*")}
        a, b = self.ticket(self.parent), self.ticket(self.child, LAB_RUN_ID_OLDER)
        self.assertFalse(ExperimentLink.objects.exists())
        for data in (b, a, a):
            self.assertEqual(self.client.post(self.url, data).status_code, 302)
        self.assertEqual(self.child.experiment_links.get().record_id, LAB_RUN_ID_OLDER)
        self.assertEqual(self.parent.experiment_links.get().record_id, LAB_RUN_ID)
        page = self.client.get(reverse("research:detail", args=[self.parent.pk]))
        self.assertNotContains(page, LAB_RUN_ID_OLDER)
        self.assertContains(page, reverse("research:detail", args=[self.child.pk]))
        correction = self.ticket(self.parent)
        correction["question"] = self.child.pk
        self.client.post(self.url, correction)
        conflict = self.client.post(self.url, a)
        self.assertContains(conflict, reverse("trial_detail", args=[LAB_RUN_ID]), status_code=409)
        self.assertEqual(self.child.experiment_links.count(), 2)
        detach = self.ticket(self.child)
        detach["question"] = ""
        self.assertEqual(self.client.post(self.url, detach).status_code, 302)
        self.assertIsNone(ExperimentLink.objects.get(record_id=LAB_RUN_ID).question_id)
        self.assertEqual(files, {p: p.read_bytes() for p in self.root.glob("*/*")})

    def test_failure_and_relink(self):
        data = self.ticket(self.child)
        with patch.object(ExperimentLink.objects, "create", side_effect=DatabaseError):
            self.assertContains(self.client.post(self.url, data), LAB_RUN_ID, status_code=503)
        page = self.client.get(reverse("links:confirm"), dict(kind="run", record_id=LAB_RUN_ID), follow=True)
        self.assertContains(page, "待确认归属")
        data["ticket"] = page.context["link_ticket"]
        self.assertEqual(self.client.post(self.url, data).status_code, 302)
        with self.settings(TRIAL_RUNS_ROOT=self.root.parent / "empty"):
            page = self.client.get(reverse("research:detail", args=[self.child.pk]))
            self.assertContains(page, "原件缺失")
            self.assertContains(page, LAB_RUN_ID)
        self.assertEqual(self.child.experiment_links.count(), 1)

    def test_sweep_is_independent(self):
        self.client.post(self.url, self.ticket(self.parent))
        folder = self.root.parent / "sweeps" / LAB_RUN_ID
        folder.mkdir(parents=True)
        doc = dict(sweep_id=LAB_RUN_ID, schema_version="neurolab.sweep/1",
                   scanned_parameter=dict(n_points=1), points=[dict(current_na=.4, spike_count=33)])
        (folder / "sweep.json").write_text(json.dumps(doc), encoding="utf8")
        (folder / "fi_curve.png").write_bytes(b"sample")
        page = self.client.get(reverse("links:confirm"), dict(kind="sweep", record_id=LAB_RUN_ID))
        self.assertContains(page, "不包含完整电位轨迹")
        self.client.post(self.url, dict(ticket=page.context["link_ticket"], question=self.child.pk))
        self.assertEqual(self.parent.experiment_links.get().kind, "run")
        self.assertEqual(self.child.experiment_links.get().kind, "sweep")

    def test_closed_or_forged(self):
        with self.settings(NEUROLAB_RESEARCH_ENABLED=False):
            self.assertEqual(self.client.post(self.url).status_code, 404)
        self.assertEqual(self.client.post(self.url, {"ticket": "bad"}).status_code, 400)
        self.assertEqual(self.client.get(reverse("links:confirm"),
                                         dict(kind="sweep", record_id="../x")).status_code, 400)
        self.assertFalse(ExperimentLink.objects.exists())
