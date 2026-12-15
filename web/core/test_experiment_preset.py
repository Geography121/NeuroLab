"""验证网页启动参数，工具只在浏览器隔离验收中实际启动。"""
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

from django.urls import reverse

from .research_models import ResearchQuestion
from .test_research_questions import ResearchSchemaCase


class ExperimentPresetTests(ResearchSchemaCase):
    def setUp(self):
        self.start = self.enterContext(patch("core.lab_service.service.start",
                                             return_value="http://127.0.0.1:2718/?access_token=test"))
        self.url = reverse("lab_control")

    def test_question_parameters(self):
        for source, expected, other in [
            (dict(kind="window", duration_ms=1000), "400-1000", "400-20"),
            (dict(kind="grid", pa=375, ms=10), "375-10", "375-1000"),
            (dict(kind="scope", state={"pa":370}), "370-100", None),
        ]:
            q = ResearchQuestion.objects.create(title="比较等待时间", source=source)
            for key, value in (("source", expected), ("alternate", other)):
                page = self.client.post(self.url, dict(action="start", question=q.pk, preset=key))
                if value is None:
                    self.assertEqual(page.status_code, 400)
                    continue
                args = parse_qs(urlsplit(page.url).query)
                self.assertEqual(args["preset"], [value])
                self.assertTrue(args["context"][0].startswith(str(q.pk)))

    def test_invalid_never_launches(self):
        for preset in ("400-0", "370-100", "500-2000", "source", "alternate", ["400-20", "400-100"]):
            self.assertEqual(self.client.post(self.url, dict(action="start", preset=preset)).status_code, 400)
        q = ResearchQuestion.objects.create(title="测试")
        self.assertEqual(self.client.post(self.url, dict(action="start", question=q.pk, preset="400-20")).status_code,400)
        self.start.assert_not_called()
