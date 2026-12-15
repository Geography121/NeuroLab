from io import BytesIO
from unittest.mock import patch

from django.test import Client, SimpleTestCase

from . import studio_service as studio


class StudioTests(SimpleTestCase):
    endpoint = "/lab/personal/"

    @patch.object(studio, "service")
    def test_local_post_only(self, service):
        self.assertEqual(self.client.get(self.endpoint).status_code, 405)
        data = {"action": "start"}
        self.assertEqual(Client(enforce_csrf_checks=True).post(self.endpoint, data).status_code, 403)
        self.assertEqual(self.client.post(self.endpoint, data, REMOTE_ADDR="192.0.2.1").status_code, 403)
        for invalid in ({"action": "run"}, dict(data, code="pass"), {"action": ["start", "stop"]}):
            self.assertEqual(self.client.post(self.endpoint, invalid).status_code, 400)
        service.start.assert_not_called()
        service.stop.assert_not_called()
        service.start.return_value = "http://127.0.0.1:9876/studio-test/"
        response = self.client.post(self.endpoint, data)
        self.assertEqual(response.url, service.start.return_value)
        self.assertEqual(response["Referrer-Policy"], "no-referrer")
        self.assertEqual(response["Cache-Control"], "no-store")
        self.assertEqual(self.client.post(self.endpoint, {"action": "stop"}).url, "/lab/")
        service.stop.assert_called_once_with()

    @patch.object(studio.subprocess, "Popen")
    def test_reuse_and_close(self, launch):
        child = launch.return_value
        child.poll.return_value = None
        child.stdout = BytesIO(b'{"port":9876}\n')
        child.stdin = BytesIO()
        service = studio.Studio()
        origin = "http://127.0.0.1:8000"
        url = service.start(origin)
        key = child.stdin.getvalue().decode().strip()
        self.assertEqual(url, f"http://127.0.0.1:9876/studio-{key}/")
        self.assertEqual(service.start(origin), url)
        launch.assert_called_once()
        self.assertEqual(launch.call_args.args[0], [studio.PYTHON, "-B", "-m", "lab.personal.server"])
        self.assertEqual(launch.call_args.kwargs["env"]["NEUROLAB_RETURN"], origin)
        service.stop()
        self.assertTrue(child.stdin.closed)
        self.assertFalse(service.running())
        child.wait.assert_called_once()

    @patch.object(studio.subprocess, "Popen")
    def test_invalid_ready_closes_pipe(self, launch):
        child = launch.return_value
        child.stdout = BytesIO(b'{"port":"123/path"}\n')
        service = studio.Studio()
        with self.assertRaises(studio.ServiceError):
            service.start("http://127.0.0.1:8000")
        child.stdin.close.assert_called_once()
        self.assertFalse(service.running())
