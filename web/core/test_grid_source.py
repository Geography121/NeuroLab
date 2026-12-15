from html import unescape
from urllib.parse import unquote

from django.urls import reverse

from .test_research_questions import ResearchSchemaCase


class GridSourceTests(ResearchSchemaCase):
    scan_params = dict(kind="grid", pa=400, ms=100, ref="375-20",
                       scan="375,400,20,100,27.725887222397812,1")

    def test_signed_scan_and_return(self):
        url = reverse("research:ask")
        form = self.client.get(url, self.scan_params)
        self.assertEqual(form.status_code, 200)
        ticket = form.context["ticket"]
        forged = dict(title="首次放电发生在哪个窗？", ticket=ticket + "x")
        self.assertEqual(self.client.post(url, forged).status_code, 400)
        page = self.client.post(url, dict(title="首次放电发生在哪个窗？", ticket=ticket,
                                          scan="375,400,20,100,20,0", counts=[9, 9]), follow=True)
        self.assertContains(page, "四格现场")
        self.assertEqual(page.context["source"]["scan"]["counts"], [0, 1])
        target = reverse("lif_grid") + "?pa=400&ms=100&ref=375-20&scan=" + self.scan_params["scan"]
        self.assertIn(target + "#factor-study", unquote(unescape(page.content.decode())))
        self.assertEqual(self.client.get(target).status_code, 200)

    def test_invalid_scan(self):
        url = reverse("research:ask")
        for change in (dict(pa=600), dict(ms=20, ref="375-100"), dict(ref="400-20"),
                       dict(ref=None), dict(scan=[self.scan_params["scan"]] * 2),
                       dict(scan=""), dict(scan="375,400,20,100,20"),
                       dict(scan="375,400,20,100,20,0,1"), dict(scan="375,400,20,100,20,2"),
                       dict(scan="375,400,20,100,27.73,1"), dict(scan="375,400,20,100,nan,0"),
                       dict(scan="400,375,20,100,20,1"), dict(scan="375,400,100,20,20,1")):
            with self.subTest(change=change):
                params = {k: v for k, v in (self.scan_params | change).items() if v is not None}
                self.assertEqual(self.client.get(url, params).status_code, 400)

    def test_signed_pair(self):
        url = reverse("research:ask")
        form = self.client.get(url, dict(kind="grid", pa=600, ms=1000, ref="400-20"))
        self.assertContains(form, "共同前 20 ms，当前格 1 次，参考格 0 次")
        page = self.client.post(url, dict(title="怎样解释差异？", ticket=form.context["ticket"],
                                          ref="375-100", count=90), follow=True)
        self.assertContains(page, "?pa=600&amp;ms=1000&amp;ref=400-20")
        self.assertContains(page, "不能把差异归因于单一条件")
        self.assertContains(page, "尚无匹配的可读运行", count=2)
        self.assertEqual(page.context["source"]["reference"]["pa"], 400)

    def test_invalid_pair(self):
        url = reverse("research:ask") + "?kind=grid&pa=400&ms=20&ref="
        for ref in ("", "400-20", "400-21", "0400-100", "375-10&ref=600-20", "375", "375-20-30"):
            with self.subTest(ref=ref):
                self.assertEqual(self.client.get(url + ref).status_code, 400)

    def test_save_and_return(self):
        url = reverse("research:ask")
        form = self.client.get(url, dict(kind="grid", pa=400, ms=20, count=99))
        self.assertContains(form, "放电 0 次")
        page = self.client.post(url, dict(title="为什么还没放电？", ticket=form.context["ticket"],
                                          pa=500, ms=100), follow=True)
        source = page.context["source"]
        self.assertEqual((source["pa"], source["ms"], source["count"]), (400, 20, 0))
        self.assertContains(page, "窗外")
        self.assertContains(page, "模型演示，未生成实验记录")
        self.assertContains(page, source["version"])
        self.assertContains(page, source["assumptions"])
        target = reverse("lif_grid") + "?pa=400&ms=20"
        self.assertContains(page, target.replace("&", "&amp;"))
        self.assertEqual(self.client.get(target).status_code, 200)

    def test_invalid_grid(self):
        for params in ("pa=400", "pa=401&ms=20", "pa=400&ms=21", "pa=x&ms=20",
                       "pa=400&ms=20&ms=100", "pa=400&ms=020"):
            with self.subTest(params=params):
                page = self.client.get(reverse("research:ask") + "?kind=grid&" + params)
                self.assertEqual(page.status_code, 400)
