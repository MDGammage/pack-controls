# -*- coding: utf-8 -*-
"""The resolution gate and the totaliser check, run by gen_points.py after R-B
(controls §4.1; openspec change engineering-units-resolution-check, design D2-D5).

A pure function of (LIMITS, rows, counts): it writes nothing, raises SystemExit
on any failure, and returns the report gen_points.py prints.  Its own module so
that test_gen_points_resolution.py can feed it synthetic cases without running
the generator's writes.

Resolution gate (D3): for each AI or AO tag with two or more distinct LIMITS
levels, or a dev row, the quantisation step of its declared range must be at
most a tenth of the tightest band - the smallest gap between two distinct
levels, or twice a dev half-band.  A signal the points list calls "log" is
checked in decades: the step is decades / counts and the band log10(upper /
lower); the word "log" decides it ("log-linear 0-10 V"), so "100 Hz logged"
does not.  A room-relative ("ROOM", offset) row is read at room_max and adds
the stored room itself as a level, so its band is the offset.  serial, axis, pc, calc (other than FQ-) and single-level tags are
listed as not checked, with the reason.

Totaliser check (D2): each FQ- row integrates its same-number MFC.  Its smallest
step is the MFC's 2 % FS control floor times the 0.1 s task period; binary64's
spacing at the FQ- row's range top must be at most a tenth of it.
"""
import math, re

# Working resolution, 2**15 counts over the declared range [WA]: a 16-bit AI
# terminal reports a signed value, so a unipolar 0-10 V or 4-20 mA signal uses
# 15 bits (controls §4.2 terminal list; §13 TBD-VQ item 12, to confirm at M-41; design D4).
WORKING_COUNTS = 2**15
# The totalisers run on the 100 ms task (controls §2.1; points list "at 10 Hz").
TOTALISER_DT_S = 0.1
# An MFC's control floor, 2 % of its full scale (gas-train §4.1).
MFC_FLOOR_FRACTION = 0.02
# Ten steps per band hold the quantisation error, +/- half a step, to <= 5 % of it (D3).
MIN_STEPS = 10

_NUM = r"[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?"


def span(rng):
    """Return (lo, hi) of a declared range such as '0-20', '-100 to +100',
    '5e-4 to 1000' or '0-35 (+/-0.05)', or None if it is not numeric."""
    t = rng.split("(")[0].strip().replace("–", "-")
    m = re.fullmatch(r"(%s)\s*(?:to|-)\s*(%s)" % (_NUM, _NUM), t)
    if not m:
        return None
    lo, hi = float(m.group(1)), float(m.group(2))
    return (lo, hi) if hi > lo else None


def _value(val, p0_max, room_max=760.0):
    """A LIMITS value; a recipe-relative ("P0", floor, fraction) row at p0_max and a
    room-relative ("ROOM", offset) row at room_max."""
    if isinstance(val, tuple):
        if val[0] == "ROOM":
            return room_max + val[1]
        ref, floor, fraction = val
        assert ref == "P0", val
        return max(floor, fraction * p0_max)
    return val


def _ulp32(x):
    """binary32's spacing at x > 0 (its significand is 24 bits)."""
    return 2.0 ** (math.frexp(x)[1] - 24)


def resolution_gate(limits, rows, counts=WORKING_COUNTS, p0_max=1900, room_max=760.0):
    by_tag = {r[0]: r for r in rows}
    levels, devs, order = {}, {}, []
    for rid, tag, kind, val, units in limits:
        if tag not in levels:
            order.append(tag)
            levels[tag], devs[tag] = set(), []
        v = _value(val, p0_max, room_max)
        if isinstance(val, tuple) and val[0] == "ROOM":
            # The level is compared with the stored room on the same tag, so the room is
            # a level too and the band is the offset (card D-264 A).
            levels[tag].add(float(room_max))
        if kind == "dev":
            devs[tag].append(v)
        else:
            levels[tag].add(float(v))

    margins, unchecked, failures = [], [], []
    for tag in order:
        row = by_tag.get(tag)
        if row is None:
            unchecked.append((tag, "not in the points list")); continue
        typ, sig, rng = row[3], row[4], row[5]
        if typ not in ("AI", "AO"):
            unchecked.append((tag, "%s: resolution is %s" % (typ, (
                "the device's datasheet value (M-41, quote rounds)" if typ == "serial" else
                "its inputs'" if typ == "calc" else "not a controller channel's")))); continue
        lv, dv = sorted(levels[tag]), devs[tag]
        if len(lv) < 2 and not dv:
            unchecked.append((tag, "one level: no band (R-B checks it against full scale)")); continue
        sp = span(rng)
        if sp is None:
            unchecked.append((tag, "range '%s' is not numeric" % rng)); continue
        log = re.search(r"\blog\b", sig.lower()) is not None  # "log-linear", not "logged"
        if log:
            if dv or sp[0] <= 0 or lv[0] <= 0:
                unchecked.append((tag, "log signal with a dev row or a non-positive level")); continue
            step = math.log10(sp[1] / sp[0]) / counts
            gaps = [(math.log10(b / a), a, b) for a, b in zip(lv, lv[1:])]
        else:
            step = (sp[1] - sp[0]) / counts
            gaps = [(b - a, a, b) for a, b in zip(lv, lv[1:])]
        gaps += [(2 * d, -d, d) for d in dv]
        band, a, b = min(gaps)
        m = {"tag": tag, "band": band, "between": (a, b), "step": step,
             "ratio": band / step, "log": log, "units": "decade" if log else row[6]}
        margins.append(m)
        if m["ratio"] < MIN_STEPS:
            failures.append("%s: band %.4g %s (%g / %g) holds %.1f steps of %.3g %s at %d counts "
                            "over %s; at least %d needed" % (tag, band, m["units"], a, b, m["ratio"],
                                                            step, m["units"], counts, rng, MIN_STEPS))

    totalisers = []
    for row in rows:
        tag = row[0]
        if not tag.startswith("FQ-"):
            continue
        src = "MFC-" + tag[3:]
        mfc, fq = by_tag.get(src), span(row[5])
        if mfc is None:
            failures.append("%s: no same-number MFC (%s) in the points list" % (tag, src)); continue
        msp = span(mfc[5])
        if fq is None or msp is None or row[6] != "SL" or mfc[6] != "SLPM":
            failures.append("%s: range '%s' %s or %s's '%s' %s is not an SL total of an SLPM flow"
                            % (tag, row[5], row[6], src, mfc[5], mfc[6])); continue
        step = MFC_FLOOR_FRACTION * msp[1] / 60 * TOTALISER_DT_S
        t = {"tag": tag, "source": src, "top": fq[1], "step": step,
             "ulp32": _ulp32(fq[1]), "ulp64": math.ulp(fq[1])}
        totalisers.append(t)
        if t["ulp64"] > step / MIN_STEPS:
            failures.append("%s: binary64 spacing %.3g SL at %g SL exceeds a tenth of its %.3g SL step"
                            % (tag, t["ulp64"], fq[1], step))

    if failures:
        raise SystemExit("RESOLUTION GATE FAILURES (controls 4.1: ten steps across the tightest band; "
                         "binary64 totalisers):\n  " + "\n  ".join(failures))
    return {"margins": margins, "unchecked": unchecked, "totalisers": totalisers,
            "smallest": min(margins, key=lambda m: m["ratio"]) if margins else None,
            "counts": counts}
