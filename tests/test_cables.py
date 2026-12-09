"""cables: held to MCS's gen_cables.py over every hardwired point of a made-up points list."""
import csv
import unittest

from tests import _paths
from controls_pack import cables
import mcs_gen_cables as G


def die(msg):
    raise SystemExit("gen_cables: " + msg)


def rows(name):
    with open(_paths.fixture(name), encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


class SameAsMcs(unittest.TestCase):
    def setUp(self):
        G.POINTS = _paths.fixture("demo-points-list.csv")
        G.LOCS = _paths.fixture("demo-locations.csv")

    def test_classify_every_hardwired_point(self):
        n = 0
        for p in rows("demo-points-list.csv"):
            if p["type"] in cables_types():
                self.assertEqual(cables.classify(G.RULES, p["signal"], p["type"], p["tag"], die),
                                 G.classify(p["signal"], p["type"], p["tag"]), p["tag"])
                n += 1
        self.assertEqual(n, 125)

    def test_unmatched_signal_stops_with_the_same_message(self):
        msgs = []
        for f in (lambda: G.classify("nothing", "AO", "X-1"),
                  lambda: cables.classify(G.RULES, "nothing", "AO", "X-1", die)):
            with self.assertRaises(SystemExit) as cm:
                f()
            msgs.append(str(cm.exception))
        self.assertEqual(msgs[0], msgs[1])

    def test_safety_count_and_run_length(self):
        for p in rows("demo-points-list.csv"):
            if "SR-911" in p["signal"]:
                self.assertEqual(2 * cables.count_contacts(p["signal"]), 2 * G.safety_channels(p["signal"]))
        for loc in rows("demo-locations.csv"):
            self.assertEqual(cables.run_length(loc["electrical"], G._RUN), G.run_length(loc["electrical"]))

    def test_every_mcs_rule_is_reached(self):
        used = {G.classify(p["signal"], p["type"], p["tag"])["rule"]
                for p in rows("demo-points-list.csv") if p["type"] in cables_types()}
        self.assertEqual(used, {r[0] for r in G.RULES})

    def test_summary_of_the_built_schedule(self):
        sched = G.build()
        self.assertEqual(cables.summary(sched), G.summary(sched))


def cables_types():
    return ("AI", "AO", "DI", "DO")


if __name__ == "__main__":
    unittest.main()
