"""仅创建本次专用的隔离样本，不改动已存在的文件。"""
from pathlib import Path
from subprocess import CalledProcessError
import unittest
from uuid import uuid4

from lab.personal import BASE, LAB, checked, create, digest, execute, verify_snapshot, workspace


def variant(expression):
    root = workspace("personal-" + uuid4().hex)
    checked(BASE).mkdir(exist_ok=True)
    root.mkdir()
    for directory in ("draft", "attempts", "snapshots"):
        (root / directory).mkdir()
    with (root / "draft" / "lif.py").open("xb") as out:
        out.write((LAB / "sim/lif.py").read_bytes())
    code = (LAB / "personal/notebook.py").read_text(encoding="utf8")
    with (root / "draft" / "notebook.py").open("x", encoding="utf8") as out:
        out.write(code.replace("    applied_na = requested_na\n", "    applied_na = " + expression + "\n"))
    return root


class PersonalTests(unittest.TestCase):
    def test_changed_logic_reopen_and_restore(self):
        standard = LAB / "sim/lif.py"
        app = LAB / "apps/lif_app.py"
        before = [digest(standard), digest(app)]
        original = execute(create())
        changed = execute(variant("requested_na * 0.8"))
        self.assertEqual(verify_snapshot(original)["outputs"]["spike_count"], 63)
        saved = verify_snapshot(changed)
        self.assertEqual(saved["inputs"]["requested_na"], .5)
        self.assertEqual(saved["inputs"]["applied_na"], .4)
        self.assertEqual(saved["outputs"]["spike_count"], 33)
        self.assertEqual([digest(standard), digest(app)], before)
        restored = create(changed)
        self.assertEqual((restored / "draft/notebook.py").read_bytes(), (changed / "notebook.py").read_bytes())
        self.assertEqual(verify_snapshot(execute(restored)), saved)

    def test_failure_does_not_publish(self):
        root = variant("requested_na / 0")
        with self.assertRaises(CalledProcessError):
            execute(root)
        self.assertEqual(list((root / "snapshots").iterdir()), [])

    def test_paths(self):
        with self.assertRaises(ValueError):
            workspace("personal-../runs")
        with self.assertRaises(ValueError):
            verify_snapshot(Path.cwd().parent)
