from types import SimpleNamespace
from unittest.mock import patch

from django.template.loader import render_to_string
from django.test import SimpleTestCase, override_settings

from .lab_runs import LabRunSummary
from .templatetags.grid_evidence import STANDARD, match_grid_runs


@override_settings(TRIAL_RUNS_ROOT="runs")
class GridEvidenceTests(SimpleTestCase):
    def setUp(self):
        run = LabRunSummary("abc", current_na=0.4, duration_ms=100.0, spike_count=3)
        self.row = dict(link=SimpleNamespace(kind="run", record_id="abc"),
                        summary=run, href="/trial/abc/")
        self.detail = SimpleNamespace(summary=run, parameters=STANDARD.copy())
        loader = patch("core.templatetags.grid_evidence.load_run_detail", return_value=self.detail)
        self.load = loader.start()
        self.addCleanup(loader.stop)

    def render(self, **source):
        return render_to_string("research/grid_evidence.html", {
            "question": {"source": source}, "row": self.row,
        }).strip()

    def test_grid(self):
        html = self.render(kind="grid", pa=400, ms=100, count=3)
        self.assertIn("六项模型参数与标准值相同", html)
        self.assertIn('href="/trial/abc/"', html)

    def test_match_by_parameters_not_order_or_count(self):
        source = dict(kind="grid", pa=400, ms=20, count=0,
                      reference=dict(pa=400, ms=100, count=4))
        rows = [dict(self.row, href=""), self.row, dict(self.row)]
        matches = match_grid_runs(source, rows)
        self.assertIs(matches["reference"], self.row)
        self.assertNotIn("current", matches)
        self.assertEqual(self.row["checked_evidence"]["count"], 4)
        self.detail.parameters["tau_m_ms"] = 12
        changed = {k: v for k, v in self.row.items() if k != "checked_evidence"}
        self.assertEqual(match_grid_runs(source, [changed]), {})

    def test_window(self):
        self.detail.parameters["tau_m_ms"] = 12
        html = self.render(kind="window", current_na=0.4, duration_ms=20, count=0)
        for item in ("0 次", "3 次", "观察时长 20 → 100 ms", "膜时间常数 10 → 12 ms"):
            self.assertIn(item, html)

    def test_skip_or_unavailable(self):
        self.assertFalse(self.render(kind="scope"))
        self.load.assert_not_called()
        self.load.side_effect = OSError
        self.assertFalse(self.render(kind="grid", pa=400, ms=20, count=0))
