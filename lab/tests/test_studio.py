"""使用全新的隔离目录验证工作台，不写正式个人版本。"""
import unittest
from unittest.mock import patch
from uuid import uuid4

from lab.personal import BASE, LAB
from lab.personal.studio import Studio


class StudioTests(unittest.TestCase):
    def setUp(self):
        self.studio = Studio(BASE / uuid4().hex / "studio")

    def test_versions(self):
        studio = self.studio
        code = studio.template()
        first = studio.run(code)
        second = studio.run(code.replace("requested_na = 0.5", "requested_na = 0.4"))
        self.assertEqual(first["code"], code)
        self.assertEqual(first["model"], (LAB / "sim/lif.py").read_bytes().decode())
        self.assertEqual(second["result"]["outputs"]["spike_count"], 33)
        with patch("subprocess.run") as runner:
            reopened = Studio(studio.base)
            self.assertEqual(reopened.read(first["id"]), first)
            self.assertEqual(reopened.list_versions(), [
                dict(id=v["id"], created_at=v["manifest"]["created_at"], ok=True)
                for v in (second, first)])
            runner.assert_not_called()

    def test_worker_exit_and_restore_original_model(self):
        studio = self.studio
        first = studio.run(studio.template())
        with self.assertRaises(RuntimeError):
            studio.run("import os\nos._exit(9)\n")
        self.assertEqual([item["id"] for item in studio.list_versions()], [first["id"]])
        # 恢复时不应读取当前的模板模型。阻止本次服务从 LAB 取新文件。
        with patch("lab.personal.studio.LAB", studio.base / "unavailable"):
            again = studio.run(first["code"], restore=first["id"])
        self.assertNotEqual(again["id"], first["id"])
        for key in ("result", "code", "model"):
            self.assertEqual(again[key], first[key])

    def test_rejections(self):
        with self.assertRaises(ValueError):
            Studio(BASE)
        for key in ("../", "f" * 32, None):
            with self.assertRaises(ValueError):
                self.studio.read(key)
        for code in ("", "def :", "#" + "字" * 90000):
            with self.assertRaises(ValueError):
                self.studio.run(code)
        with self.assertRaises(RuntimeError) as caught:
            self.studio.run("raise RuntimeError(__file__)")
        self.assertNotIn(str(BASE), str(caught.exception))
        code = self.studio.template().replace("    applied_na = requested_na\n",
                                              "    applied_na = requested_na / 0\n")
        with self.assertRaisesRegex(RuntimeError, "第 38 行除零"):
            self.studio.run(code)
        self.assertEqual(self.studio.list_versions(), [])

    def test_incomplete_archive(self):
        key = uuid4().hex
        path = self.studio.base / ("personal-" + uuid4().hex) / "snapshots" / key
        path.mkdir(parents=True)
        self.assertEqual(self.studio.list_versions(), [dict(id=key, created_at="", ok=False)])
        with self.assertRaises(ValueError):
            self.studio.read(key)
