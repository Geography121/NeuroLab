"""仅模拟本机启动，不监听端口，不打开浏览器。"""
from unittest.mock import patch

from django.http import HttpResponse
from django.test import SimpleTestCase, override_settings

import launch


class LaunchTests(SimpleTestCase):
    @override_settings(NEUROLAB_VERSION="old")
    def test_version_frozen_at_startup(self):
        respond = launch.version_header(lambda request: HttpResponse())
        with override_settings(NEUROLAB_VERSION="new"):
            self.assertEqual(respond(None)[launch.HEADER], "old")

    @patch("launch.fingerprint", return_value="new")
    @patch("launch.socket.socket")
    @patch("launch.os.startfile", create=True)
    @patch("launch.http.client.HTTPConnection")
    @patch("builtins.print")
    def test_occupied_port(self, output, connection, browser, sock, version):
        sock.return_value.__enter__.return_value.bind.side_effect = OSError
        response = connection.return_value.getresponse.return_value
        response.status = 200
        response.read.return_value = b"other"
        self.assertEqual(launch.main(), 1)
        self.assertIn("8000", output.call_args.args[0])
        response.read.return_value = "NeuroLab｜首页".encode()
        for tag in (None, "old"):
            response.getheader.return_value = tag
            self.assertEqual(launch.main(), 1)
            self.assertIn("旧版", output.call_args.args[0])
        browser.assert_not_called()
        response.getheader.return_value = "new"
        launch.main()
        browser.assert_called_once_with(launch.URL)

    @override_settings(MIDDLEWARE=[])
    @patch("launch.fingerprint", return_value="new")
    @patch("launch.socket.socket")
    @patch("launch.threading.Thread")
    @patch("django.core.management.execute_from_command_line")
    @patch("builtins.print")
    def test_first_open(self, output, execute, thread, sock, version):
        launch.main()
        execute.assert_called_once_with(["manage.py", "runserver", "127.0.0.1:8000", "--noreload"])
        thread.return_value.start.assert_called_once_with()
        self.assertEqual(self.client.get("/missing-launch-test/")[launch.HEADER], "new")
