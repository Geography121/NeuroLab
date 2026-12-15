"""编辑器仅接受本机、同源、带凭证的明确操作。"""
from io import BytesIO
import json
import unittest
from unittest.mock import Mock

from lab.personal.server import application


class EditorHTTPTests(unittest.TestCase):
    def setUp(self):
        self.studio = Mock()
        self.app = application(31555, "test", "http://127.0.0.1:8000", self.studio)
        self.studio.run.return_value = {"id": "example"}

    def post(self, body=b'{"code":"demo"}', **overrides):
        request = dict(HTTP_HOST="127.0.0.1:31555", REMOTE_ADDR="127.0.0.1",
                       HTTP_ORIGIN="http://127.0.0.1:31555", HTTP_X_NEUROLAB="studio",
                       REQUEST_METHOD="POST", PATH_INFO="/studio-test/api/run",
                       CONTENT_TYPE="application/json", CONTENT_LENGTH=str(len(body)))
        request["wsgi.input"] = BytesIO(body)
        request.update(overrides)
        start = Mock()
        payload, = self.app(request, start)
        status, headers = start.call_args.args
        self.assertEqual(dict(headers)["Cache-Control"], "no-store")
        self.assertEqual(dict(headers)["Referrer-Policy"], "no-referrer")
        return int(status[:3]), json.loads(payload)

    def test_restrict_editor(self):
        for override in [dict(HTTP_HOST="localhost:31555"), dict(HTTP_ORIGIN=""),
                         dict(HTTP_ORIGIN="http://127.0.0.1:8000"), dict(HTTP_X_NEUROLAB=""),
                         dict(PATH_INFO="/api/run"), dict(PATH_INFO="/studio-unknown/api/run"),
                         dict(REMOTE_ADDR="192.0.2.1"), dict(HTTP_SEC_FETCH_SITE="cross-site")]:
            with self.subTest(override=override):
                self.assertEqual(self.post(**override)[0], 403)
        self.studio.run.assert_not_called()

    def test_explicit_code_only(self):
        self.assertEqual(self.post(CONTENT_TYPE="text/plain")[0], 400)
        self.assertEqual(self.post(CONTENT_LENGTH="9999999")[0], 400)
        self.assertEqual(self.post(REQUEST_METHOD="GET")[0], 404)
        for body in (b'{"code":null}', b'{"code":"demo","path":"file"}', b"[]", b"{"):
            self.assertEqual(self.post(body)[0], 400)
        self.studio.run.assert_not_called()
        self.assertEqual(self.post(), (200, {"id": "example"}))
        self.studio.run.assert_called_once_with("demo")

    def test_read_only(self):
        self.studio.read.return_value = {"id": "sample"}
        response = self.post(REQUEST_METHOD="GET", PATH_INFO="/studio-test/api/version",
                             QUERY_STRING="id=sample")
        self.assertEqual(response, (200, {"id": "sample"}))
        self.studio.run.assert_not_called()
        self.studio.read.assert_called_once_with("sample")
