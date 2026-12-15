from django.template.loader import render_to_string
from django.test import SimpleTestCase

from .atlas_source import link, snapshot


class AtlasSourceTests(SimpleTestCase):
    query = dict(place="pons", x="10", y="-26", z="-32", cross="0")

    def test_return_to_offset_slice(self):
        source = snapshot(self.query)
        html = render_to_string("research/atlas_source.html", {"source": source, "source_url": link(source)})
        self.assertIn("脑桥", html)
        self.assertIn("#pons?x=10&amp;y=-26&amp;z=-32&amp;cross=0", html)

    def test_free_boundary(self):
        source = snapshot(dict(place="free", x="-98", y="-134", z="116"))
        self.assertEqual(source["z"], 116)
        self.assertEqual(source["cross"], 1)

    def test_invalid_state(self):
        for key, value in (("place", "unknown"), ("x", "99"), ("y", "-135"),
                           ("z", "-73"), ("x", "1.5"), ("cross", "2"), ("z", "")):
            with self.subTest(key=key, value=value), self.assertRaises(ValueError):
                snapshot({**self.query, key: value})
