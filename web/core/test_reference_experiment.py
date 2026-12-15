from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

from django.urls import reverse

from .research_models import ResearchQuestion
from .test_research_questions import ResearchSchemaCase


class ReferenceExperimentTests(ResearchSchemaCase):
    @patch("core.lab_service.service.start", return_value="http://127.0.0.1:2718/?access_token=test")
    def test_saved_pair(self, start):
        source = dict(kind="grid", pa=375, ms=1000, reference=dict(pa=400, ms=20))
        q = ResearchQuestion.objects.create(title="比较", source=source)
        for key, expected in (("reference", "400-20"), ("source", "375-1000"), ("alternate", "375-20")):
            response = self.client.post(reverse("lab_control"), dict(action="start", question=q.pk, preset=key))
            args = parse_qs(urlsplit(response.url).query)
            self.assertEqual(args["preset"], [expected])
            self.assertTrue(args["context"][0].startswith(str(q.pk)))

    @patch("core.lab_service.service.start")
    def test_invalid_reference(self, start):
        grid = dict(kind="grid", pa=400, ms=1000)
        for source in (None, grid, dict(kind="window", duration_ms=1000, reference=dict(pa=400, ms=20)),
                       *(dict(grid, reference=r) for r in ([], {}, dict(pa=400.0, ms=20), dict(pa=400, ms=21)))):
            data = dict(action="start", preset="reference", pa=400, ms=20)
            if source:
                data["question"] = ResearchQuestion.objects.create(title="比较", source=source).pk
            self.assertEqual(self.client.post(reverse("lab_control"), data).status_code, 400)
        start.assert_not_called()
