"""核对已发布的示波器专题与计算环境的实际输出。"""
from unittest import TestCase

from lab.experiments.window_study import TARGET, render_windows


class WindowStudyTests(TestCase):
    def test_published_windows_match_lif(self):
        fragment = render_windows()
        self.assertEqual(TARGET.read_text(encoding="utf-8"), fragment)
        short, long = fragment.split('<article id="window-1000">')
        self.assertNotIn("<line ", short)
        self.assertIn("0 次放电", short)
        self.assertIn("<dd>不可用</dd>", short)
        self.assertEqual(long.count("<line "), 33)
        self.assertIn("<dd>27.73 ms</dd>", long)
        self.assertIn("<dd>33 Hz</dd>", long)
        self.assertIn("<dd>33.64 Hz</dd>", long)
        self.assertIn("<strong>33.64 Hz</strong>", long)
