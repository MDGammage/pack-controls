"""retired: the check on MCS's list, and each failure it names."""
import os
import subprocess
import sys
import unittest

from tests import _paths
from controls_pack import retired

BIN = os.path.join(_paths.ROOT, "bin")


def r(name, status="renamed", new="", source="ECO-1"):
    return {"name": name, "status": status, "replaced_by": new, "source": source}


class Check(unittest.TestCase):
    def test_demo_list_is_clean_against_its_points_and_locations(self):
        live = {}
        for row in retired.read_csv(_paths.fixture("demo-points-list.csv")):
            retired.add_live(live, row["tag"], "points")
        for row in retired.read_csv(_paths.fixture("demo-locations.csv")):
            if not row["name"].startswith("untagged:"):
                retired.add_live(live, row["name"], "locations")
        rows = retired.read_csv(_paths.fixture("demo-retired-names.csv"))
        errs = retired.check(rows, live, "retired.csv")
        self.assertEqual(errs, [])

    def test_each_problem(self):
        live = {"PT-2": ["points"], "PT-9": ["points"]}
        errs = retired.check([r("PT-1", new="PT-2"), r("PT-1"), r("PT-3", status=""), r("PT-4", new="PT-4"),
                              r("PT-9"), r("PT-5", new="PT-6")], live, "x.csv")
        self.assertEqual(errs, [
            "x.csv line 3 (PT-1): name listed twice",
            "x.csv line 4 (PT-3): status and source are both required",
            "x.csv line 5 (PT-4): retired onto itself",
            "x.csv line 5 (PT-4): its replacement PT-4 is live nowhere",
            "x.csv line 6 (PT-9): retired, but live in points",
            "x.csv line 7 (PT-5): its replacement PT-6 is live nowhere",
        ])


class Tools(unittest.TestCase):
    def run_bin(self, *args):
        return subprocess.run([sys.executable, os.path.join(BIN, args[0])] + list(args[1:]),
                              capture_output=True, text=True)

    def test_ctl_tally(self):
        p = self.run_bin("ctl-tally", _paths.fixture("demo-points-list.csv"), "--area-table")
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn("150 rows = 125 hardwired point rows carrying 130 channels", p.stdout)
        self.assertIn("| **Total** |", p.stdout)

    def test_ctl_check_retired(self):
        p = self.run_bin("ctl-check-retired", _paths.fixture("demo-retired-names.csv"),
                         _paths.fixture("demo-points-list.csv") + ":tag", _paths.fixture("demo-locations.csv") + ":name")
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn("3 retired names, none live; 1 replacements, all live", p.stdout)


if __name__ == "__main__":
    unittest.main()
