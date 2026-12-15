import json
from unittest import TestCase

from .lif_grid import MS, PA, TRACES, cell


class LifGridTests(TestCase):
    def test_traces_stop_before_reset(self):
        for pa in PA:
            trace = TRACES[pa]
            first = cell(pa, 100)["first"]
            self.assertEqual(trace[0], -70)
            self.assertTrue(all(a < b < -55 for a, b in zip(trace, trace[1:])))
            if first is None:
                self.assertEqual(len(trace), 401)
            else:
                self.assertLess((len(trace) - 1) * 0.25, first)
                self.assertGreaterEqual(len(trace) * 0.25, first)

    def test_threshold(self):
        for pa, limit in ((350, -56), (375, -55)):
            self.assertEqual(cell(pa, 1000), {
                "pa": pa, "ms": 1000, "count": 0, "first": None,
                "steady": 0, "events": [], "limit": limit,
            })

    def test_first_outside_window(self):
        short = cell(380, 30)
        self.assertEqual(short["events"], [])
        self.assertAlmostEqual(short["first"], 43.307333403)
        self.assertAlmostEqual(short["steady"], 22.07148214)
        self.assertEqual(cell(380, 50)["events"], [short["first"]])

    def test_full_grid(self):
        self.assertEqual(len(PA) * len(MS), 56)
        for pa in PA:
            full = cell(pa, 1000)["events"]
            for ms in MS:
                row = cell(pa, ms)
                json.dumps(row, allow_nan=False)
                self.assertEqual(row["events"], [t for t in full if t <= ms])
                self.assertEqual(row["count"], len(row["events"]))
        self.assertEqual(cell(600, 10)["count"], 1)
        self.assertEqual(cell(600, 1000)["count"], 84)

    def test_invalid_inputs(self):
        for args in ((376, 10), (400, 0), (400.0, 10), (400, 10.0), ("400", 10), ([], 10)):
            with self.assertRaises(ValueError):
                cell(*args)
