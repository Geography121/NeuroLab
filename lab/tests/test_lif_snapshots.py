"""仅使用项目内全新隔离目录。保留故障暂存与恢复证据。"""
from io import BytesIO
from pathlib import Path
import re
from unittest import TestCase
from unittest.mock import patch
from urllib.parse import parse_qs, urlencode, urlsplit
from uuid import uuid4

from lab.apps.worker import application
from lab.experiments.lif_run import verify_lif_run
from lab.experiments.lif_snapshots import Snapshots, fingerprint


class SnapshotTests(TestCase):
    def setUp(self):
        self.output = Path(__file__).resolve().parents[2] / ".verify-neurolab" / ("sample-" + uuid4().hex) / "runs"
        self.app = application(8201, "/lif", "sample-secret", self.output, "http://127.0.0.1:8100")
        self.params = dict(current_na=".4", duration_ms=20, tau_m_ms=10,
                           v_threshold_mv=-55, t_refractory_ms=2)
        self.context = "Q_1:abc-123"
        self.token = re.search(r'name="token" value="(.*?)"', self.request("")).group(1)

    def request(self, query, fields=None, expected=200):
        data = urlencode(fields or {}).encode()
        env = dict(HTTP_HOST="127.0.0.1:8201", PATH_INFO="/lif/", HTTP_COOKIE="lab=sample-secret",
                   HTTP_ORIGIN="http://127.0.0.1:8201", QUERY_STRING=query,
                   REQUEST_METHOD="POST" if fields else "GET", CONTENT_LENGTH=str(len(data)))
        env["wsgi.input"] = BytesIO(data)
        response = []
        body = b"".join(self.app(env, lambda status, headers: response.extend([status, dict(headers)])))
        self.assertEqual(int(response[0][:3]), expected, body.decode()[:160])
        if expected == 303:
            return urlsplit(response[1]["Location"]).query
        return body.decode()

    def post(self, action, expected=303, **kwargs):
        return self.request("", dict(token=self.token, context=self.context,
                                     action=action, **kwargs), expected)

    def test_preset_is_a_request_local_preview(self):
        query = self.request(urlencode(dict(access_token="sample-secret", context=self.context,
                                             preset="375-10")), expected=303)
        self.assertEqual(parse_qs(query), {"context": [self.context], "preset": ["375-10"]})
        page = self.request(query)
        self.assertIn("参数预览　0.375 nA · 10 ms", page)
        self.assertIn('required value="0.375"', page)
        self.assertIn('<option value="10" selected>', page)
        self.assertEqual(re.findall(r'<option value="(\d+)"', page),
                         "10 20 30 50 100 200 250 500 1000 2000".split())
        self.assertIn("参数预览　0.370 nA · 100 ms", self.request("preset=370-100"))
        self.assertIn("参数预览　0.400 nA · 1000 ms", self.request(""))
        self.assertEqual(page, self.request(query))
        self.assertFalse(self.output.parent.exists())
        saved = self.post("run", **dict(self.params, current_na=".375", duration_ms=10))
        key = parse_qs(saved)["snapshot"][0]
        self.post("save", snapshot=key)
        self.assertTrue(verify_lif_run(self.output / key).ok)

    def test_invalid_presets_rejected_before_redirect(self):
        for preset in ("", "401-20", "400-200", "400-020", "400-20&preset=",
                       "400-20&preset=400-20", "400-20&snapshot=", "400-20&snapshot=x"):
            with self.subTest(preset=preset):
                self.request("access_token=sample-secret&preset=" + preset, expected=400)
        self.assertFalse(self.output.parent.exists())

    def test_earlier_snapshot_preserved_on_retry_and_restart(self):
        query = self.request(urlencode(dict(access_token="sample-secret", context=self.context)), expected=303)
        self.assertNotIn("sample-secret", query)
        self.assertIn('value="Q_1:abc-123"', self.request(query))
        self.assertIn("不可用", self.post("preview", 200, **self.params))
        self.assertFalse(self.output.parent.exists())
        first = self.post("run", **self.params)
        key = parse_qs(first)["snapshot"][0]
        later = self.post("run", **dict(self.params, duration_ms=1000))
        self.assertIn("33 次", self.request(later))
        self.assertFalse(self.output.exists())
        self.assertEqual(first, self.post("review", snapshot=key))
        self.assertIn("<dd>不可用</dd>", self.request(first))
        store = Snapshots(self.output)
        self.assertEqual(len(store.history(self.context)), 2)
        self.assertFalse(store.history("Q_2"))
        with self.assertRaises(ValueError):
            store.publish(key, "Q_2")
        with self.assertRaises(ValueError):
            store.publish("../runs", self.context)
        source = fingerprint(store.root / key)
        with patch.object(Path, "rename", side_effect=OSError("模拟写盘失败")):
            self.post("save", 503, snapshot=key)
        self.assertFalse((self.output / key).exists())
        self.assertEqual(source, fingerprint(store.root / key))
        with patch("lab.apps.worker.calculate", side_effect=AssertionError("禁止按当前参数重算")):
            for _ in range(2):
                self.assertEqual(first, self.post("save", snapshot=key, duration_ms=1000))
            result = self.request(first)
            self.assertIn(f"/lab/trial/{key}/?context=Q_1%3Aabc-123", result)
            self.assertNotIn("sample-secret", result)
        self.assertEqual([self.output / key], list(self.output.iterdir()))
        self.assertEqual(source, fingerprint(self.output / key))
        self.assertTrue(verify_lif_run(self.output / key).ok)
        self.app = application(8201, "/lif", "sample-secret", self.output, "http://127.0.0.1:8100")
        self.assertIn('id="detail"', self.request(first))
        self.assertIn("<dd>不可用</dd>", self.request(first))

    def test_invalid_context_rejected_before_writing(self):
        self.request("context=test%26token%3Dsecret", expected=400)
        self.request("context=sample-secret", expected=400)
        self.request("context=a&context=b", expected=400)
        self.assertFalse(self.output.parent.exists())
