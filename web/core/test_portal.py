"""首次进入时只展示可用入口及可核实的来源。"""
from django.test import TestCase, override_settings
from django.urls import reverse


@override_settings(LAB_RUNS_ROOT="__no_portal_runs__")
class PortalTests(TestCase):
    def test_exploration_without_records(self):
        page = self.client.get("/")
        self.assertContains(page, "神经科学探索地图")
        self.assertContains(page, 'id="cm-pair"')
        self.assertContains(page, 'id="cm-papers"')
        self.assertContains(page, 'href="#bench"')
        self.assertNotContains(page, "实验记录 · 0")
        self.assertNotContains(page, "最近实验")
        self.assertNotContains(page, "继续 ·")
        self.assertNotContains(page, "<form")
        for dest in ("atlas", "scope", "notes_list", "papers_list", "lab_index"):
            # 图谱和示波器另有一个无脚本备用入口。
            count = {"lab_index": 1, "atlas": 3, "scope": 3}.get(dest, 2)
            self.assertContains(page, f'href="{reverse(dest)}"', count=count)

    def test_scientific_provenance(self):
        page = self.client.get("/")
        for label in ("导航示意", "MNI 152", "群体平均磁共振模板", "预计算模型演示", "非个人实测"):
            self.assertContains(page, label)
