"""验证真实端口占用和标准工具生命周期，不写入实验。"""
import socket
from unittest.mock import patch
from pathlib import Path

from django.test import SimpleTestCase, Client

from .lab_service import StandardLab, ServiceError


class StandardServiceTests(SimpleTestCase):
    def test_post_only(self):
        self.assertEqual(self.client.get("/lab/standard/").status_code, 405)
        self.assertEqual(Client(enforce_csrf_checks=True).post("/lab/standard/", {"action": "start"}).status_code, 403)
        self.assertEqual(self.client.post("/lab/standard/", {"action": "edit"}).status_code, 400)
        self.assertEqual(self.client.post("/lab/standard/", {"action": "start"}, REMOTE_ADDR="192.0.2.1").status_code, 403)

    def test_missing_environment(self):
        with patch("core.lab_service.PYTHON", Path("missing-env/python.exe")):
            response = self.client.post("/lab/standard/", {"action": "start"})
        self.assertContains(response, "缺少实验环境", status_code=503)

    def test_busy(self):
        with socket.socket() as busy:
            busy.bind(("127.0.0.1", 0))
            busy.listen()
            service = StandardLab(busy.getsockname()[1])
            with self.assertRaisesRegex(ServiceError, "占用"):
                service.start("http://127.0.0.1:8000")
            with socket.create_connection(busy.getsockname(), timeout=2):
                self.assertIsNone(service.child)

    def test_unexpected_exit(self):
        from unittest.mock import Mock
        tool = StandardLab()
        tool.child = Mock()
        tool.child.poll.return_value = 1
        self.assertIn("重新打开", tool.status())
        tool.stop()
        self.assertIsNone(tool.child)
