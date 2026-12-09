"""points: held to MCS's point_types.py on a made-up points list and on synthetic rows."""
import unittest

from tests import _paths
from controls_pack import points
import mcs_point_types as ref


def row(tag, typ, sig="24 VDC", area="5 vacuum"):
    return (tag, "test row", area, typ, sig, "-", "-", "-", "-")


class SameAsMcs(unittest.TestCase):
    def setUp(self):
        self.rows = points.read_rows(_paths.fixture("demo-points-list.csv"))

    def test_constants(self):
        for name in ("HARDWIRED", "DEVICES", "BUS", "KNOWN_TYPES", "COLUMNS"):
            self.assertEqual(getattr(points, name), getattr(ref, name), name)

    def test_tally_quotable_and_area_table(self):
        mine, theirs = points.tally(self.rows), ref.tally(self.rows)
        self.assertEqual(mine, theirs)
        self.assertEqual(points.quotable(mine), ref.quotable(theirs))
        self.assertEqual(points.area_table(mine), ref.area_table(theirs))

    def test_channels_on_every_row(self):
        for r in self.rows:
            self.assertEqual(points.channels(r[3], r[4]), ref.channels(r[3], r[4]), r[0])

    def test_the_demo_counts(self):
        t = points.tally(self.rows)
        self.assertEqual((t["rows"], t["hw_rows"], sum(t["chan"].values())), (150, 125, 130))


class Rules(unittest.TestCase):
    def test_n_x_is_n_channels_for_di_and_do_only(self):
        self.assertEqual(points.channels("DI", "2 x 24 VDC"), 2)
        self.assertEqual(points.channels("DO", "3 x relay"), 3)
        self.assertEqual(points.channels("AI", "2 x 4-20 mA"), 1)
        self.assertEqual(points.channels("bus", "3 x status bits"), 0)

    def test_terms_sum_to_rows(self):
        t = points.tally([row("PT-1", "AI"), row("XS-9", "bus"), row("CAM-1", "pc")])
        self.assertNotIn("MISMATCH", points.quotable(t)[1])

    def test_unknown_type_is_refused(self):
        with self.assertRaises(AssertionError):
            points.tally([row("X-1", "AIX")])


if __name__ == "__main__":
    unittest.main()
