# -*- coding: utf-8 -*-
"""Generate docs/06-commissioning/loop-check-sheets.csv from the points list.

One row per **hardwired point** (`AI`, `AO`, `DI`, `DO`) in
`controls/points-list/points-list-v0.csv`.  Fieldbus devices (`serial`, `axis`;
the axes are axes of the motion controller CTRL-804 on its HyperWire bus NET-805,
ADR-0015, counted with the fieldbus devices because each carries a device check),
computed points (`calc`) and PC-side devices (`pc`) are excluded: metrology 2.2
test row (4) gives the fieldbus devices a device-check of their own (every PDO
read and written once, gas index and valve mode round-tripped), `calc` points
are verified by inspection of the controller expression against the tags it
consumes, not by injecting a signal at a field end that does not exist, and a
`pc` device (a camera or the RGA on PC-811) has no controller channel at all -
any controller-side trigger / ready points are hardwired rows on this sheet, and
the device itself is proven by the acceptance test that owns it (metrology for
the cameras, vacuum section 5.8 for AE-410).  A `bus` row is a data point in a
fieldbus device's process data (the pump panel CTRL-570's 26, card D-296 A,
ECO-111): it has no channel and no field end, so it has no row here, and it is
covered by its device's check, which reads and writes every PDO once.  All
four are listed at the foot of this script's console output so nothing is
silently dropped.

Fields follow metrology 2.2 (`docs/04-subsystems/metrology-and-verification.md`):
tag; area/loop; module/slot/channel; signal type; engineering range and units;
failure state; wiring reference; the three-point injection with its expected
indication; the failure-state (open/short) result; and the sign-off block
(tester, witness, date, deviation number).

Rules this script obeys
-----------------------
* **R-A (one number, one owner).**  Nothing here re-derives a quantity.  Ranges,
  units and failure states are copied verbatim from the points list, which owns
  them (ADR-0010, REQ-CTL-06).  Where an instrument's accuracy class is not
  declared in the points list the tolerance cell says so and names the ask
  rather than inventing a class.
* **R-B (trip inside full scale).**  The NAMUR NE43 over/under-range currents are
  written into the injection method for every 4-20 mA loop, because the
  over-range check is what makes an R-B-legal trip observable.
* **R-C (tags come from the points list).**  Every tag in the output is read from
  the CSV; this script invents none.

Channel counting uses the *same* rule as `controls/points-list/gen_points.py`
(a `DI`/`DO` row whose `signal` begins ``n x`` is n channels) so that the totals
printed here reconcile exactly with controls 4.2.  The totals it reconciles
against are read from `controls/points-list/points-counts.json`, which
gen_points.py writes on every run; the script refuses a counts file that is
stale against the CSV and fails loudly if its own count and the generator's
ever drift apart.

Run:  python docs/06-commissioning/gen_loop_checks.py
"""
import collections
import csv
import hashlib
import json
import math
import os
import re

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.abspath(os.path.join(HERE, "..", ".."))
SRC = os.path.join(REPO, "controls", "points-list", "points-list-v0.csv")
OUT = os.path.join(HERE, "loop-check-sheets.csv")

# Counts owned by controls 4.2 are generated, not typed: gen_points.py writes
# them to points-counts.json on every run, next to the CSV.  This script reads
# them from there - until 2026-10-15 they were hand-copied constants here
# (EXPECTED_CHANNELS = 71/4/157/81, 313, 23) - and checks two things: that the
# counts file was written from the CSV as it now stands (hash), and that its
# own per-row channel count, which it needs for the `channels` column,
# reproduces the generator's totals exactly.
COUNTS = os.path.join(REPO, "controls", "points-list", "points-counts.json")


def load_expected_counts():
    """(channels by type, hardwired total, fieldbus devices) from points-counts.json,
    refused if the CSV has changed since gen_points.py last wrote it."""
    with open(COUNTS, encoding="utf-8") as fh:
        counts = json.load(fh)
    with open(SRC, "rb") as fh:
        sha = hashlib.sha256(fh.read().replace(b"\r\n", b"\n")).hexdigest()
    if sha != counts["source_sha256_lf"]:
        raise SystemExit("points-counts.json is stale against points-list-v0.csv - "
                         "run python controls/points-list/gen_points.py first")
    return (dict(counts["hardwired_channels"]), counts["hardwired_channels_total"],
            counts["fieldbus_devices"]["total"])

# PROVISION rows - the designed-in provision set (controls 4.2; ADR-0013 decision 5,
# D-050).  Read from the
# points list's own marker, never typed here, so this sheet and the CSV cannot
# disagree about which rows are provisions.  A loop check on a row that is cut
# is wasted time, so the sheet carries the flag.
PROVISION_MARK = "[PROVISION]"

# The points list's types as this sheet treats them (gen_points.py's header defines them).
HARDWIRED = ("AI", "AO", "DI", "DO")          # one sheet row each
DEVICE_TYPES = ("serial", "axis")             # one device check each (metrology 2.2 test row 4)
EXCLUDED_TYPES = DEVICE_TYPES + ("bus", "calc", "pc")
KNOWN_TYPES = set(HARDWIRED) | set(EXCLUDED_TYPES)
BUS_SIGNAL = re.compile(r"^([A-Z][A-Za-z0-9]*-[A-Za-z0-9]+) process data: ")


def bus_by_device(rows):
    """{device tag: [bus tags]}: each `bus` row under the fieldbus device its signal cell names.
    Refused if a bus row names no device, or one that is not a serial or axis row, because the
    row would then be covered by no check at all."""
    devices = {r["tag"] for r in rows if r["type"] in DEVICE_TYPES}
    out = collections.OrderedDict()
    for r in rows:
        if r["type"] != "bus":
            continue
        m = BUS_SIGNAL.match(r["signal"])
        if not m or m.group(1) not in devices:
            raise SystemExit("bus row %s: its signal cell must open '<device tag> process data: ' and name a "
                             "serial or axis row of the points list (got %r) - no device check would cover it"
                             % (r["tag"], r["signal"][:60]))
        out.setdefault(m.group(1), []).append(r["tag"])
    return out

# Field-end gate per area (metrology 2.1).  Every hardwired point is checked
# twice: once at the cabinet end against a simulator at C2, once at the field
# end at the gate that first energises its area.
FIELD_GATE = {
    "1 source panel & utilities": "C4 gas train (field end)",
    "2 gas train": "C4 gas train (field end)",
    "3 process head / FM-A": "C1 bench (field end), re-checked on the head at C5",
    "3 process head / FM-B": "C1 bench (field end), re-checked on the head at C5",
    "3 process head / NB-1": "C5 process head on chamber (field end)",
    "4 chamber & vent": "C3 vacuum acceptance (field end)",
    "5 vacuum & overspray": "C3 vacuum acceptance (field end)",
    "6 motion cell": "C6 motion cell (field end)",
    "7 metrology": "C5 process head, completed at C7 (field end)",
    "8 controls & power": "C2 cabinet FAT (no field end)",
    "9 safety string": "C7 integrated dry runs (string test, controls 9.7)",
}

NUM_RANGE = re.compile(r"^\s*(-?\d+(?:\.\d+)?(?:[eE][-+]?\d+)?)\s*(?:-|to)\s*"
                       r"([-+]?\d+(?:\.\d+)?(?:[eE][-+]?\d+)?)\s*$")


def loop_of(tag):
    """Loop number of an ISA tag: the part after the first hyphen (PT-401 -> 401,
    MFC-220A -> 220A).  Used for the area/loop column of metrology 2.2."""
    return tag.split("-", 1)[1] if "-" in tag else tag


def channels_of(typ, signal):
    """Channel count for a row, by the rule controls 4.1 states and
    gen_points.py implements: a DI/DO row whose signal begins 'n x' is n
    channels.  Everything else is one channel."""
    m = re.match(r"(\d+) x", signal)
    return int(m.group(1)) if m and typ in ("DI", "DO") else 1


def parse_range(rng):
    """Return ('numeric', lo, hi) | ('states', [s1, s2, ...]) | ('trip', text)
    | ('pulse', text) | ('none', text) for a declared range string.

    The points list owns the range; this only classifies it so the sheet can
    print the right kind of test point."""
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


def test_points(typ, rng, units, signal=""):
    kind = parse_range(rng)
    u = "" if units in ("-", "") else " " + units
    if kind[0] == "numeric":
        lo, hi = kind[1], kind[2]
        if "log-linear" in signal.lower():
            # A linear midpoint is meaningless on a log-linear gauge output, so the
            # test points are decades of the declared span.
            base = ("one point per decade of the declared span %s%s to %s%s (the "
                    "output is log-linear), plus both endpoints" %
                    (fmt(lo), u, fmt(hi), u))
        else:
            mid = lo + (hi - lo) / 2.0
            base = "0 %% of span = %s%s | 50 %% = %s%s | 100 %% = %s%s" % (
                fmt(lo), u, fmt(mid), u, fmt(hi), u)
        bands = parse_bands(signal, units)
        if bands:
            # A class declared in bands: every declared band above the lowest gets a
            # test point, by rule from the parsed limits, never from a typed value.
            pts = point_values(lo, hi, signal)
            for _fig, blo, bhi in bands[1:]:
                if not any(blo < p < bhi for p in pts):
                    base += ("; plus %s%s, inside the declared band %s-%s%s, which none "
                             "of those points falls in" %
                             (fmt(blo + (bhi - blo) / 2.0), u, fmt(blo), fmt(bhi), u))
            for p in pts:
                if p > bands[-1][2]:
                    base += ("; the %s%s point is above the last declared band and is "
                             "recorded with no acceptance (tolerance column)" % (fmt(p), u))
        return base
    if kind[0] == "states":
        return "each declared state in turn: " + " / ".join(kind[1])
    if kind[0] == "trip":
        return ("approach the declared trip point from both directions; record the "
                "actual trip and reset values and the deadband between them "
                "(declared: %s%s)" % (kind[1], u))
    if kind[0] == "pulse":
        if typ == "DO":
            return ("one commanded edge per declared event, plus a burst at the "
                    "highest event rate the recipe can produce")
        return ("counter span: zero, a mid-band frequency and the top of the declared "
                "speed range, from a function generator; then loss of pulses")
    return "both states of the device, at the command end and at the field end"


def injection(typ, signal, tag, rng):
    """How the point is provoked at the *field* end (metrology 2.2 test row 2,
    2.3's 'force the condition at the field end')."""
    s = signal.lower()
    extra = ""
    if "sr-911" in s:
        extra = (" This channel is also a safety-string input: it is provoked once "
                 "more, one channel at a time, in the controls 9.7 string test.")
    if typ == "AI":
        if "4-20 ma" in s:
            base = ("loop calibrator in mA-source mode at the field terminals with the "
                    "transmitter disconnected: 4.000 / 12.000 / 20.000 mA; then 3.6 mA "
                    "and 21.0 mA for the NAMUR NE43 under/over-range check, and the "
                    "loop opened for loss of signal")
        elif "pt100" in s or "rtd" in s:
            base = ("decade resistance box substituted for the RTD at the field "
                    "terminals, IEC 60751 resistances for the three test points; then "
                    "the leg opened and shorted for the sensor-burnout check")
        elif " tc" in s or "type-k" in s or "thermocouple" in s:
            base = ("thermocouple simulator / mV source at the terminal with the "
                    "cold-junction compensation active; then the leg opened for the "
                    "burnout check")
        elif "iepe" in s or "accelerometer" in s:
            base = ("IEPE reference shaker (or a charge/voltage simulator) at the "
                    "sensor connector; bias-voltage check with the cable open and "
                    "shorted, which is how an IEPE channel detects a dead sensor")
        elif "strain" in s:
            base = ("shunt-calibration resistor across the bridge plus a dead-weight "
                    "check on the cell; then one bridge leg opened")
        elif "log-linear" in s:
            base = ("0-10 V precision source at the field terminals, one point per "
                    "declared decade of the gauge's log-linear characteristic; "
                    "scaling is applied in the controller only (problem register G2), "
                    "so the raw volts and the engineering value are both recorded")
        elif "probe z result" in s:
            base = ("not an electrical injection: gauge blocks at three heights under "
                    "the touch-trigger probe per metrology 2.9, plus ten repeat "
                    "touches on the touch-off pad; the Z result is computed on the "
                    "AX-Z encoder at touch, so the encoder scaling is checked first")
        elif "0-10 v" in s:
            base = ("0-10 V precision source at the field terminals: 0.000 / 5.000 / "
                    "10.000 V; then the cable disconnected for loss of signal")
        elif "drive analog" in s:
            base = ("0-10 V source at the drive terminal, and the same value forced on "
                    "the drive's PDO; both paths are checked because either may be the "
                    "delivered one")
        else:
            base = ("source the declared signal at the field terminals at the three "
                    "test points, then open the loop for the loss-of-signal check")
        if "or fieldbus" in s:
            base += ("; if the device is delivered on the fieldbus instead of the "
                     "analog terminal, run the metrology 2.2 device check (every PDO "
                     "read and written once) in place of the injection")
        return base + extra
    if typ == "AO":
        return ("loop calibrator or DMM in series at the field-device terminals; "
                "command 0 / 50 / 100 % from the controller in the documented "
                "loop-check mode (controls 10.1 L3 - there is no interlock bypass), "
                "and read the device's own display or feedback where it has one" + extra)
    if typ == "DI":
        prefix = tag.split("-", 1)[0]
        if prefix in ("PSL", "PSH", "PDSH", "FSL", "FSH", "TSL", "TSH", "LSL", "LSH"):
            base = ("apply the process variable to the switch from a regulated source "
                    "or calibrator and walk it through the declared trip point in both "
                    "directions, recording trip, reset and the deadband between them; "
                    "then break the field wiring so the loss-of-contact case is "
                    "observed as well")
        elif "pulse input" in s:
            base = ("function generator at the high-speed counter terminal across the "
                    "declared span, checked against a reference frequency; then the "
                    "channel opened for the loss-of-pulses case")
        elif "overload" in s:
            base = ("trip the overload relay by hand at the cabinet and reset it by "
                    "hand; no controller reset path may exist")
        elif "momentary" in s or "maintained" in s:
            base = "operate the switch through every declared position and release it"
        elif "vfd dry contact" in s:
            base = ("force the drive's relay output from the drive keypad, then break "
                    "the field wiring at the drive terminal")
        elif prefix == "HS":
            base = ("operate the device itself - press the E-stop, unplug the "
                    "receptacle, turn the keyswitch - through every declared position "
                    "and release it; never by shorting terminals in the cabinet, which "
                    "proves nothing about the field device")
        elif "dry contact" in s:
            base = ("make and break the contact at the field device, then open the "
                    "field wiring at the device terminal")
        elif "pnp" in s:
            base = ("actuate the target mechanically so the sensor switches, then "
                    "short and open the sensor connector at the field end")
        elif "contact" in s:
            base = ("operate the field device so its contact changes state, then open "
                    "the field wiring at the device terminal")
        else:
            base = ("drive the input to each declared state at the field end, then "
                    "open the field wiring")
        if re.match(r"\d+ x", s) or "2 nc" in s or "dual" in s or "2 x" in s:
            base += ("; both channels, ONE CHANNEL AT A TIME, so the discrepancy / "
                     "plausibility fault is provoked and observed")
        return base + extra
    # DO
    if "lamp" in s:
        return ("command on and off from the controller; observe the lamp and the "
                "logger record" + extra)
    if "relay coil" in s:
        return ("command the coil from the controller; measure the relay contact at "
                "the receiving device's input terminal and confirm the device acts on "
                "it (a coil that energises into a broken contact passes a voltmeter "
                "test and fails the machine)" + extra)
    if "pwm" in s:
        return ("command 0 / 50 / 100 % duty and measure at the amplifier input; then "
                "prove the hardware enable is also required - the drive must not move "
                "on duty alone (H-11, v1 gap C11)" + extra)
    if "contactor" in s:
        return ("command from the controller; observe the contactor pulling in and its "
                "auxiliary contact following" + extra)
    if "brake" in s:
        return ("command brake release and brake apply; confirm the axis is held with "
                "the brake applied and the drive disabled - this channel is also part "
                "of the AX-Z Category 1 stop test in controls 9.7" + extra)
    fast = ""
    if "fast output" in s or "timestamp" in s or "ttl" in s:
        fast = ("; then command an edge and capture it on an oscilloscope against the "
                "distributed-clock timestamp and the encoder position - the jitter and "
                "timestamp acceptances belong to metrology 2.8, not to this sheet")
    if "solenoid" in s or "pilot" in s:
        return ("command open and closed from the controller in loop-check mode; "
                "measure the coil terminal, then watch the actuator move and its "
                "position feedback point follow" + fast + extra)
    if fast:
        return ("command each declared state from the controller and measure at the "
                "field terminal" + fast + extra)
    return ("command each declared state from the controller and measure at the field "
            "terminal" + extra)


def expected_indication(typ):
    if typ == "AI":
        return ("raw counts and engineering value in the controller at each test point "
                "(scaling in the controller only), the same value on the HMI, and the "
                "same value in the logger record with its timestamp; on open / short "
                "the point reads its declared failure state and raises its declared "
                "alarm")
    if typ == "AO":
        return ("commanded % -> measured signal at the field device -> the feedback tag "
                "agrees (REQ-CTL-05) -> logger record with timestamp; on loss of power "
                "or enable the output goes to its declared failure state")
    if typ == "DI":
        return ("state change in the controller, on the HMI and in the logger with a "
                "timestamp; on open wiring the point reads its declared failure state "
                "and raises its declared alarm; dual-channel points raise the declared "
                "discrepancy fault when driven one channel at a time")
    return ("command -> measured output at the field terminal -> actuator observed to "
            "move -> the feedback tag agrees (REQ-CTL-05) -> logger record; on loss of "
            "power, pilot, bus or enable the output assumes the state in the "
            "expected_failure_state column (controls 4.3)")


CLASS_PAT = re.compile(r"(\d+(?:\.\d+)?\s*%\s*(?:FS|of reading|rdg)?)", re.I)


RANGE_TOL = re.compile(r"\(([^)]*\+/-[^)]*)\)")
ACC_PAT = re.compile(r"accuracy\s*((?:<=)?\+/-\s*\d+(?:\.\d+)?\s*(?:ppm|K)\b)(?:\s+at\s+(\d+(?:\.\d+)?\s*ppm))?")


# ---- a class declared in bands, or with a floor (metrology 1.9.1, 2.2) --------
# CLASS_PAT keeps its first-match meaning: analysis/accuracy_classes.py imports it.
# The two parses below read the rest of what the owner states, from the signal text
# only (R-A).  Each refuses a text it cannot read whole, loudly: a band or a floor
# that is half read would print a tolerance the owner did not state.
_NUM = r"\d+(?:\.\d+)?"
BAND_PAT = re.compile(r"\+/-\s*(%s)\s*%%\s*(of reading\s+)?"
                      r"(?:(below)\s+(%s)|(%s)\s*-\s*(%s))\s+([^\s,;()]+)"
                      % (_NUM, _NUM, _NUM, _NUM))
FLOOR_HEAD = re.compile(r",\s*floor\s+(.*)", re.S)
FLOOR_PAT = re.compile(r"(%s)\s*(%%\s*FS|[^\s,;(\[]+)"
                       r"(?:\s+(at dT %s\s*degC(?:\s*\[WA\])?))?"
                       r"(?:,\s*of which resolution\s+(%s)\s*%%\s*FS)?" % (_NUM, _NUM, _NUM))
OWNER_PAT = re.compile(r"\(([^()]*§[^()]*)\)")


def _refuse(signal, why):
    raise SystemExit("gen_loop_checks: cannot read the accuracy class in the signal text "
                     "%r: %s. The points list owns the class (R-A): fix the signal text "
                     "in gen_points.py, not this script." % (signal, why))


def parse_bands(signal, units):
    """[(figure, lower limit or None, upper limit), ...] for a class declared as bands
    of the reading ('+/-5 % of reading below 1.5 Torr, +/-1 % 1.5-75 Torr, ...'), or
    [] if the signal text declares none.  The figure is kept as the text gives it.
    Only the lowest band may have no lower limit; only it need carry 'of reading',
    which is carried forward; each band starts where the last ended, in the row's
    unit.  Anything else is refused."""
    found = list(BAND_PAT.finditer(signal))
    if not found:
        return []
    if len(found) < 2:
        _refuse(signal, "one band alone is not a banded class")
    bands = []
    for i, m in enumerate(found):
        fig, basis, below, below_hi, lo, hi, unit = m.groups()
        if unit != units:
            _refuse(signal, "band %d is in %r, the row is in %r" % (i + 1, unit, units))
        if i == 0:
            if not basis:
                _refuse(signal, "the first band does not say 'of reading'")
            if not below:
                _refuse(signal, "the lowest band must read 'below <limit>'")
            bands.append((fig, None, float(below_hi)))
            continue
        if below:
            _refuse(signal, "band %d has no lower limit" % (i + 1))
        lo, hi = float(lo), float(hi)
        if lo != bands[-1][2]:
            _refuse(signal, "band %d starts at %s, the band before it ends at %s"
                    % (i + 1, fmt(lo), fmt(bands[-1][2])))
        if hi <= lo:
            _refuse(signal, "band %d's limits are not ascending" % (i + 1))
        bands.append((fig, lo, hi))
    return bands


def parse_floor(signal, rng, units):
    """The floor a `% of reading` class declares, or None.

    {'kind': 'dT', floor, basis, resolution, fs}: a floor in % FS that is a
    temperature term ('floor 1.01 % FS at dT 10 degC [WA], of which resolution
    0.01 % FS'); it must state both its dT basis and its resolution part.
    {'kind': 'unit', floor, unit}: an added term in the row's unit ('floor 0.25
    l/min'), which is not a temperature term and is taken whole."""
    head = FLOOR_HEAD.search(signal)
    if not head:
        return None
    cls = CLASS_PAT.search(signal)
    if not cls or "of reading" not in cls.group(1) or cls.start() > head.start():
        _refuse(signal, "a floor is declared on a class that is not '% of reading'")
    m = FLOOR_PAT.match(head.group(1))
    if not m:
        _refuse(signal, "the floor is not '<figure> % FS at dT <n> degC, of which "
                        "resolution <figure> % FS' or '<figure> <the row's unit>'")
    floor, unit, basis, res = m.groups()
    if unit.replace(" ", "") == "%FS":
        if not basis:
            _refuse(signal, "a floor in % FS states no dT basis")
        if not res:
            _refuse(signal, "a dT floor states no resolution part, so the part the "
                            "sheet accepts is not known")
        if float(res) > float(floor):
            _refuse(signal, "the resolution part is larger than the floor")
        kind = parse_range(rng)
        if kind[0] != "numeric" or kind[1] != 0:
            _refuse(signal, "a floor in % FS needs a range from 0 to full scale, "
                            "the row's range is " + repr(rng))
        return {"kind": "dT", "floor": floor, "basis": basis, "resolution": res,
                "fs": kind[2]}
    if basis or res:
        _refuse(signal, "a floor in the row's unit takes no dT basis or resolution part")
    if not (units == unit or units.startswith(unit + " ")):
        _refuse(signal, "the floor is in %r, the row is in %r" % (unit, units))
    return {"kind": "unit", "floor": floor, "unit": unit}


def decade_points(lo, hi):
    """Both endpoints and every power of ten between them: the points 'one point per
    decade of the declared span, plus both endpoints' names."""
    pts = {lo, hi}
    if lo > 0:
        k = int(math.ceil(math.log10(lo) - 1e-9))
        while 10.0 ** k < hi:
            if 10.0 ** k > lo:
                pts.add(10.0 ** k)
            k += 1
    return sorted(pts)


def point_values(lo, hi, signal):
    """The values test_points() names for a numeric range."""
    if "log-linear" in signal.lower():
        return decade_points(lo, hi)
    return [lo, lo + (hi - lo) / 2.0, hi]


def _g(x):
    return "%g" % round(x, 12)


def _owner(signal):
    cites = OWNER_PAT.findall(signal)
    if not cites:
        _refuse(signal, "the class cites no owner section")
    return "(%s)" % cites[-1]


SCALING = "plus the declared scaling; scaling exists in the controller only"


def banded_tolerance(signal, bands, rng, units):
    u = " " + units
    words = ["+/- %s %% of reading %s%s" % (
        fig, "below %s" % fmt(hi) if lo is None else "%s-%s" % (fmt(lo), fmt(hi)), u)
        for fig, lo, hi in bands]
    last = list(BAND_PAT.finditer(signal))[-1]
    qualifier = OWNER_PAT.split(signal[last.end():])[0].strip(" ,;")
    cell = " | ".join(words)
    if qualifier:
        cell += ", " + qualifier
    cell += ("; as declared in the points-list signal column: each test point against "
             "the band it falls in, " + SCALING)
    kind = parse_range(rng)
    if kind[0] == "numeric":
        for p in point_values(kind[1], kind[2], signal):
            if p > bands[-1][2]:
                cell += (". %s%s: recorded, no acceptance: no class is stated above %s%s %s"
                         % (fmt(p), u, fmt(bands[-1][2]), u, _owner(signal)))
    return cell


def floored_tolerance(signal, cls, floor, units):
    u = "" if units in ("-", "") else " " + units
    if floor["kind"] == "unit":
        return ("%s + %s %s as declared in the points-list signal column, at each test "
                "point, %s" % (cls, floor["floor"], floor["unit"], SCALING))
    res, whole, fs = float(floor["resolution"]), float(floor["floor"]), floor["fs"]
    drift = whole - res
    return ("%s + %s %% FS (%s%s), the resolution part of the declared floor, as "
            "declared in the points-list signal column, at each test point, %s. Not "
            "accepted on this sheet: the rest of the declared floor (%s %% FS %s), "
            "%s %% FS (%s%s), is its temperature-drift part, an in-service term that "
            "the margin check (analysis/accuracy_classes.py) counts once %s"
            % (cls, floor["resolution"], _g(res / 100.0 * fs), u, SCALING,
               floor["floor"], floor["basis"], _g(drift), _g(drift / 100.0 * fs), u,
               _owner(signal)))


def tolerance(typ, signal, rng="", units=""):
    """Accuracy class as declared in the points list, or the specific ask if the
    list does not declare one.  No class is invented here (R-A)."""
    m = CLASS_PAT.search(signal)
    rt = RANGE_TOL.search(rng)
    if typ in ("AI", "AO"):
        bands = parse_bands(signal, units)
        floor = parse_floor(signal, rng, units)
        if bands and floor:
            _refuse(signal, "it declares both bands and a floor")
        if (bands or floor) and rt:
            _refuse(signal, "the range column declares a tolerance as well")
        if bands:
            return banded_tolerance(signal, bands, rng, units)
        if floor:
            return floored_tolerance(signal, m.group(1).strip(), floor, units)
        if rt:
            u = "" if units in ("-", "") else " " + units
            return ("%s%s as declared in the points-list range column, at each test "
                    "point" % (rt.group(1).replace("+/-", "+/- ").strip(), u))
        if m:
            return ("%s as declared in the points-list signal column, at each test "
                    "point, plus the declared scaling; scaling exists in the "
                    "controller only" % m.group(1))
        a = ACC_PAT.search(signal)
        if a and a.group(2):
            # A class declared at one point of the span does not hold across it.
            return ("%s at %s as declared in the points-list signal column, at that "
                    "point only - TBD-VQ: enter the selected analyser's datasheet "
                    "class for the span test points here at C0, plus the declared "
                    "scaling; scaling exists in the controller only"
                    % (a.group(1).replace("+/-", "+/- "), a.group(2)))
        if a:
            return ("%s as declared in the points-list signal column, at each test "
                    "point, plus the declared scaling; scaling exists in the "
                    "controller only" % a.group(1).replace("+/-", "+/- "))
        return ("accuracy class not declared in the points list - TBD-VQ: enter the "
                "selected transmitter's datasheet class here at C0, before the sheet "
                "is printed; the loop must not be checked against a tolerance nobody "
                "wrote down")
    return ("discrete: pass is exact state agreement at every test point. The timing "
            "tolerance is the disagreement qualifier declared in the "
            "expected_failure_state column; where that column names a trip row, the "
            "value is controls 8.5's, not this sheet's")


def build():
    with open(SRC, newline="", encoding="utf-8") as fh:
        rows = list(csv.DictReader(fh))

    by_type = collections.Counter(r["type"] for r in rows)
    unknown = set(by_type) - KNOWN_TYPES
    if unknown:
        raise SystemExit("points list carries a type this sheet does not know how to "
                         "treat: %s - decide whether it is hardwired before running" % unknown)
    bus = bus_by_device(rows)
    PROVISION = [r["tag"] for r in rows if r["description"].endswith(" " + PROVISION_MARK)]
    chan = collections.Counter()
    for r in rows:
        if r["type"] in HARDWIRED:
            chan[r["type"]] += channels_of(r["type"], r["signal"])

    # Reconciliation against the generator's counts (controls 4.2) - fail loudly
    # rather than quietly publishing a sheet that disagrees with the count the
    # cabinet was ordered on.
    EXPECTED_CHANNELS, EXPECTED_HARDWIRED_CHANNELS, EXPECTED_FIELDBUS_DEVICES = load_expected_counts()
    expected_nonzero = {k: v for k, v in EXPECTED_CHANNELS.items() if v}
    if dict(chan) != expected_nonzero:
        raise SystemExit(
            "channel counts do not reconcile with points-counts.json (controls 4.2): got %s, "
            "expected %s.\nThis script's channels_of() and gen_points.py's channel rule have "
            "drifted apart - fix the rule here; the counts file is generated, never edited."
            % (dict(chan), expected_nonzero))
    fieldbus = by_type["serial"] + by_type["axis"]
    if fieldbus != EXPECTED_FIELDBUS_DEVICES:
        raise SystemExit("fieldbus device count %d does not reconcile with controls "
                         "4.2's %d" % (fieldbus, EXPECTED_FIELDBUS_DEVICES))

    hdr = [
        "sheet_no", "tag", "description", "area", "loop", "type", "signal",
        "channels", "module_slot_channel", "wiring_ref", "range", "units",
        "expected_failure_state", "injection_method", "test_points",
        "expected_indication", "tolerance", "as_found", "as_left",
        "failure_state_observed", "pass_fail", "deviation_no", "tester_initials",
        "witness_initials", "date", "gate", "notes",
    ]

    out, n = [], 0
    for r in rows:
        typ = r["type"]
        if typ not in HARDWIRED:
            continue
        n += 1
        tag = r["tag"]
        notes = []
        if tag in PROVISION:
            notes.append("PROVISION row (controls 4.2 designed-in provision) - confirm at design "
                         "freeze whether this point is built before the sheet is "
                         "printed")
        if "sr-911" in r["signal"].lower():
            notes.append("safety-string channel: also carried on the interlock "
                         "functional-test sheet")
        out.append([
            "LC-%03d" % n,
            tag,
            r["description"],
            r["subsystem"],
            loop_of(tag),
            typ,
            r["signal"],
            channels_of(typ, r["signal"]),
            "",   # module/slot/channel - added at C0 from the cabinet layout (TM 5-601 10-4)
            "",   # wiring reference - added at C0 from the loop diagrams
            r["range"],
            r["units"],
            r["failure_state"],
            injection(typ, r["signal"], tag, r["range"]),
            test_points(typ, r["range"], r["units"], r["signal"]),
            expected_indication(typ),
            tolerance(typ, r["signal"], r["range"], r["units"]),
            "",   # as-found
            "",   # as-left
            "",   # failure-state observed
            "",   # pass / fail
            "",   # deviation number
            "",   # tester initials
            "",   # witness initials
            "",   # date
            "C2 cabinet FAT (simulator); " + FIELD_GATE.get(r["subsystem"], "TBD"),
            "; ".join(notes),
        ])

    with open(OUT, "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh, lineterminator="\n")
        w.writerow(hdr)
        w.writerows(out)

    # ---- console report -------------------------------------------------
    print("source      :", os.path.relpath(SRC, REPO).replace("\\", "/"))
    print("output      :", os.path.relpath(OUT, REPO).replace("\\", "/"))
    print("points-list rows          :", len(rows))
    print("loop-check sheet rows     :", len(out), "(one per hardwired point)")
    print("hardwired channels covered:", sum(chan.values()),
          dict(chan), "- reconciles with points-counts.json (controls 4.2)")
    assert sum(chan.values()) == EXPECTED_HARDWIRED_CHANNELS

    per_area = collections.Counter(r[3] for r in out)
    for area in sorted(per_area):
        print("   %-30s %3d rows" % (area, per_area[area]))

    analog = [r for r in out if r[5] in ("AI", "AO")]
    undeclared = [r[1] for r in analog if "TBD-VQ" in r[16]]
    print("AI/AO rows with a declared tolerance:", len(analog) - len(undeclared), "of",
          len(analog), "| TBD-VQ (accuracy class not declared):", len(undeclared))

    prov_found = [r[1] for r in out if r[1] in PROVISION]
    prov_missing = [t for t in PROVISION if t not in prov_found]
    print("PROVISION rows flagged    :", len(prov_found), "of the", len(PROVISION),
          "rows the points list marks %s (controls 4.2 designed-in provision)" % PROVISION_MARK)
    if prov_missing:
        print("   not on this sheet         :", ", ".join(prov_missing),
              "- not a hardwired point (fieldbus device or calc), so it carries a "
              "device check instead")

    excluded = [r for r in rows if r["type"] in EXCLUDED_TYPES]
    print("excluded from this sheet  :", len(excluded), "rows -",
          by_type["serial"], "serial +", by_type["axis"], "axis (axes: of CTRL-804 on NET-805) =", fieldbus,
          "fieldbus devices (metrology 2.2 test row 4 device check),",
          by_type["bus"], "fieldbus data points (bus: in a device's process data, covered by "
          "that device's check),",
          by_type["calc"], "calc points (verified by inspection against the tags "
          "they consume), and", by_type["pc"], "PC-side devices (no controller "
          "channel; proven by the acceptance test that owns each: metrology for the cameras, "
          "vacuum 5.8 for AE-410)")
    for r in excluded:
        if r["type"] in ("serial", "axis"):
            print("   device: %-12s %s" % (r["tag"], r["description"][:70]))
    for dev, tags in bus.items():
        print("   bus   : %-12s %d data points in its process data, each read (and each command "
              "written) once in its device check: %s" % (dev, len(tags), ", ".join(tags)))
    for r in excluded:
        if r["type"] == "pc":
            print("   pc    : %-12s %s" % (r["tag"], r["description"][:70]))


if __name__ == "__main__":
    build()
