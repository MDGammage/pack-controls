# -*- coding: utf-8 -*-
"""Declared ranges: reading them, printing test points without invented precision, and the resolution
gate's arithmetic (ten quantisation steps across the tightest band a tag is compared against).

The points list owns every range. These functions only read one.

From MCS v2: span() and the band arithmetic from controls/points-list/resolution_gate.py;
parse_range(), fmt() and loop_of() from docs/06-commissioning/gen_loop_checks.py. tests/test_ranges.py
holds each to its source.
"""
import math
import re

MIN_STEPS = 10  # ten steps per band hold the quantisation error, +/- half a step, to <= 5 % of it

_NUM = r"[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?"
NUM_RANGE = re.compile(r"^\s*(-?\d+(?:\.\d+)?(?:[eE][-+]?\d+)?)\s*(?:-|to)\s*"
                       r"([-+]?\d+(?:\.\d+)?(?:[eE][-+]?\d+)?)\s*$")


def span(rng):
    """Return (lo, hi) of a declared range such as '0-20', '-100 to +100',
    '5e-4 to 1000' or '0-35 (+/-0.05)', or None if it is not numeric."""
    t = rng.split("(")[0].strip().replace("–", "-")
    m = re.fullmatch(r"(%s)\s*(?:to|-)\s*(%s)" % (_NUM, _NUM), t)
    if not m:
        return None
    lo, hi = float(m.group(1)), float(m.group(2))
    return (lo, hi) if hi > lo else None


def parse_range(rng):
    """Return ('numeric', lo, hi) | ('states', [s1, s2, ...]) | ('trip', text)
    | ('pulse', text) | ('none', text) for a declared range string."""
    head = rng.split("(")[0].strip()
    if head in ("", "-"):
        return ("none", rng)
    if head.startswith("trip"):
        return ("trip", head)
    if "pulse" in head:
        return ("pulse", head)
    m = NUM_RANGE.match(head.replace("+", ""))
    if m:
        try:
            return ("numeric", float(m.group(1)), float(m.group(2)))
        except ValueError:
            pass
    if "/" in head:
        return ("states", [s.strip() for s in head.split("/")])
    return ("none", rng)


def fmt(x):
    """Format a test-point value without inventing precision."""
    if x == int(x) and abs(x) < 1e15:
        return str(int(x))
    return ("%g" % x)


def loop_of(tag):
    """Loop number of an ISA tag: the part after the first hyphen (PT-401 -> 401, MFC-220A -> 220A)."""
    return tag.split("-", 1)[1] if "-" in tag else tag


def is_log(signal):
    """A signal is checked in decades when its text says "log" as a word ("log-linear 0-10 V"),
    not "logged"."""
    return re.search(r"\blog\b", signal.lower()) is not None


def band_check(tag, row, levels, devs, counts, min_steps=MIN_STEPS):
    """The resolution gate for one tag. row is the tag's points-list tuple; levels the distinct values
    it is compared against; devs the half-bands of any deviation rows. Returns (kind, value):
    ("unchecked", reason), ("margin", m) or ("fail", (m, message)), where m holds the band, the
    two levels it lies between, the step at counts over the declared range and their ratio."""
    typ, sig, rng = row[3], row[4], row[5]
    lv, dv = sorted(levels), devs
    if len(lv) < 2 and not dv:
        return ("unchecked", "one level: no band (R-B checks it against full scale)")
    sp = span(rng)
    if sp is None:
        return ("unchecked", "range '%s' is not numeric" % rng)
    log = is_log(sig)
    if log:
        if dv or sp[0] <= 0 or lv[0] <= 0:
            return ("unchecked", "log signal with a dev row or a non-positive level")
        step = math.log10(sp[1] / sp[0]) / counts
        gaps = [(math.log10(b / a), a, b) for a, b in zip(lv, lv[1:])]
    else:
        step = (sp[1] - sp[0]) / counts
        gaps = [(b - a, a, b) for a, b in zip(lv, lv[1:])]
    gaps += [(2 * d, -d, d) for d in dv]
    band, a, b = min(gaps)
    m = {"tag": tag, "band": band, "between": (a, b), "step": step,
         "ratio": band / step, "log": log, "units": "decade" if log else row[6]}
    if m["ratio"] < min_steps:
        return ("fail", (m, "%s: band %.4g %s (%g / %g) holds %.1f steps of %.3g %s at %d counts "
                            "over %s; at least %d needed" % (tag, band, m["units"], a, b, m["ratio"],
                                                            step, m["units"], counts, rng, min_steps)))
    return ("margin", m)
