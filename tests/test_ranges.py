"""ranges: span, parse_range, fmt and loop_of held to MCS on every range of its points list, and
band_check held to MCS's resolution gate on generated cases."""
import random
import unittest

from tests import _paths
from controls_pack import points, ranges
import mcs_gen_loop_checks as loops
import mcs_resolution_gate as gate


class SameAsMcs(unittest.TestCase):
    def setUp(self):
        self.rows = points.read_rows(_paths.fixture("demo-points-list.csv"))

    def test_every_range_reads_the_same(self):
        extra = ["0-20", "-100 to +100", "5e-4 to 1000", "0-35 (+/-0.05)", "3–9", "10-5", "-", "",
                 "open / closed", "trip 5 psig", "pulse 0-2 kHz", "abc"]
        for rng in [r[5] for r in self.rows] + extra:
            self.assertEqual(ranges.span(rng), gate.span(rng), rng)
            self.assertEqual(ranges.parse_range(rng), loops.parse_range(rng), rng)

    def test_fmt_and_loop_of(self):
        for x in (0, 1, 2.5, -3.0, 1e-4, 12345.678, 1e16):
            self.assertEqual(ranges.fmt(x), loops.fmt(x))
        for r in self.rows:
            self.assertEqual(ranges.loop_of(r[0]), loops.loop_of(r[0]))


def gate_on_band_check(limits, rows, counts):
    """MCS's resolution gate, levels collected as MCS does, each tag judged by band_check (no
    totalisers, no recipe- or room-relative values: those stay MCS's)."""
    by_tag = {r[0]: r for r in rows}
    levels, devs, order = {}, {}, []
    for rid, tag, kind, val, units in limits:
        if tag not in levels:
            order.append(tag)
            levels[tag], devs[tag] = set(), []
        (devs[tag].append(val) if kind == "dev" else levels[tag].add(float(val)))
    margins, unchecked, failures = [], [], []
    for tag in order:
        row = by_tag.get(tag)
        if row is None:
            unchecked.append((tag, "not in the points list")); continue
        if row[3] not in ("AI", "AO"):
            continue
        kind, val = ranges.band_check(tag, row, levels[tag], devs[tag], counts)
        if kind == "unchecked":
            unchecked.append((tag, val))
        elif kind == "margin":
            margins.append(val)
        else:
            margins.append(val[0]); failures.append(val[1])
    return margins, [u for u in unchecked], failures


class BandCheck(unittest.TestCase):
    def test_generated_cases_agree_with_mcs(self):
        rnd = random.Random(20261208)
        sigs = ["0-10 V, 16-bit", "log-linear 0-10 V", "4-20 mA", "100 Hz logged"]
        rngs = ["0-100", "-100 to +100", "1e-4 to 1000", "0-3000", "abc", "0-35 (+/-0.05)"]
        for case in range(400):
            rows, limits = [], []
            for i in range(rnd.randint(1, 4)):
                tag = "PT-%d" % i
                rows.append((tag, "d", "a", "AI", rnd.choice(sigs), rnd.choice(rngs), "Torr", "-", "-"))
                for j in range(rnd.randint(1, 4)):
                    if rnd.random() < 0.2:
                        limits.append(("r", tag, "dev", round(rnd.uniform(0.001, 5), 4), "Torr"))
                    else:
                        limits.append(("r", tag, "L", round(rnd.uniform(1e-3, 900), 3), "Torr"))
            counts = rnd.choice([2**12, 2**15])
            margins, unchecked, failures = gate_on_band_check(limits, rows, counts)
            try:
                rep = gate.resolution_gate(limits, rows, counts=counts)
                theirs_fail = []
            except SystemExit as e:
                theirs_fail = str(e).split("\n  ")[1:]
                rep = None
            self.assertEqual(failures, theirs_fail, case)
            if rep is not None:
                self.assertEqual(margins, rep["margins"], case)
                self.assertEqual(unchecked, rep["unchecked"], case)

    def test_ten_steps_pass_and_nine_fail(self):
        row = ("PT-1", "d", "a", "AI", "0-10 V", "0-100", "Torr", "-", "-")
        step = 100 / 1000
        self.assertEqual(ranges.band_check("PT-1", row, {0.0, 10 * step}, [], 1000)[0], "margin")
        self.assertEqual(ranges.band_check("PT-1", row, {0.0, 9 * step}, [], 1000)[0], "fail")

    def test_log_in_decades_and_logged_is_linear(self):
        self.assertTrue(ranges.is_log("log-linear 0-10 V"))
        self.assertFalse(ranges.is_log("100 Hz logged"))


if __name__ == "__main__":
    unittest.main()
