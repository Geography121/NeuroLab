"""专题正文在本地可读，外链不得替换当前实验页面。"""
from html.parser import HTMLParser

from django.test import TestCase
from django.urls import reverse


class ReadingLinks(HTMLParser):
    def __init__(self):
        super().__init__()
        self.ids = []
        self.links = []

    def handle_starttag(self, tag, attrs):
        data = dict(attrs)
        if "id" in data:
            self.ids.append(data["id"])
        if tag == "a" and "href" in data:
            self.links.append(data)


class LIFReadingTests(TestCase):
    def setUp(self):
        self.page = self.client.get(reverse("scope"))
        self.links = ReadingLinks()
        self.links.feed(self.page.content.decode())

    def test_shared_entry_and_return(self):
        destinations = [a["href"] for a in self.links.links]
        self.assertEqual(self.links.ids.count("lif-entry"), 1)
        self.assertGreaterEqual(destinations.count("#lif-entry"), 4)
        for name in ("lif-paper", "lif-derivative", "lif-tau", "window-study"):
            self.assertEqual(self.links.ids.count(name), 1)
            self.assertIn("#" + name, destinations)

    def test_local_evidence_and_private_navigation(self):
        for term in ("双膜片钳", "mV/ms", "特定研究发现", "个人猜想", "2026-12-13"):
            self.assertContains(self.page, term)
        for url_part in ("10.3389/fncom.2014.00090", "TJU-1002833007", "Ch1.S3.html"):
            links = [a for a in self.links.links if url_part in a["href"]]
            self.assertEqual(len(links), 1)
            self.assertEqual(links[0]["target"], "_blank")
            self.assertIn("noreferrer", links[0]["rel"].split())
