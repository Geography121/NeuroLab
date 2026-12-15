from django.template.loader import render_to_string
from django.test import SimpleTestCase

from .templatetags.reading import paper_guide


class ReadingTests(SimpleTestCase):
    def test_note_escapes_every_block(self):
        body = "# 标题\n\n## <script>\n- <img>\n- 二\n1. <svg>\n\n<b>"
        html = render_to_string("core/notes_detail.html", {
            "note": {"title": "标题", "pk": 1}, "document": {"body": body},
        })
        self.assertIn("<h2>&lt;script&gt;</h2>", html)
        self.assertIn("<ul><li>&lt;img&gt;</li><li>二</li></ul>", html)
        self.assertIn("<ol><li>&lt;svg&gt;</li></ol>", html)
        self.assertIn("<p>&lt;b&gt;</p>", html)
        self.assertNotIn("<h2>标题</h2>", html)

    def test_only_recognized_dois(self):
        self.assertEqual(paper_guide("https://doi.org/10.1109/TNN.2003.820440"), "izhikevich")
        self.assertEqual(paper_guide("10.1113/jphysiol.1952.sp004764"), "hh")
        self.assertFalse(paper_guide("10.1113/jphysiol.1952.sp0047640"))

    def test_empty_cache_has_local_routes(self):
        html = render_to_string("core/papers_list.html")
        for path in ("/#signal", "/#synapse", "/#plasticity", "/notes/"):
            self.assertIn(f'href="{path}"', html)
