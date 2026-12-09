# -*- coding: utf-8 -*-
"""Generate the cable schedule: one field cable per hardwired point.

    python controls/cable-schedule/gen_cables.py

Change cabinet-electrical-design-basis, task 3.2 (design D7).  The sixth generator
in CLAUDE.md's order, after gen_locations.py.

Reads
  controls/points-list/points-list-v0.csv   the tag authority (gen_points.py): type, signal
  controls/points-list/locations.csv        where each device is (gen_locations.py): unit,
                                            exits, and the electrical column's stated run
Writes
  controls/cable-schedule/cable-schedule.csv              one row per conductor group
  controls/cable-schedule/cable-schedule-by-landing.md    counts per landing node

Rules (design D7; the split from task 9.2, ChatGPT B's review of a64cfb5e):
  - One row per conductor group.  A hardwired point is one group, except a safety-string input
    (rule "safety-string input"), which is two: its safety group and its read-back group
    (controls 9.2; sheet E3's safety block, "DI only, no controller output into the string").
    The safety group lands on SR-911 in CAB-1; a process-head device's crosses J-PH1-3
    (architecture 5.1; controls 9.3 "Head conductors", D-156 A).  The process conditions
    PSL-192, XS-593 and FSL-595 are series dry contacts energising K-920, not SR-911 inputs, so
    their safety group lands on K-920's coil (controls 9.2 "Process conditions").  The read-back
    group lands by the landing rule below.  A clause of the signal naming "controller" is
    read-back; every other channel is safety.  The two groups' conductors sum to the point's.
  - Landing, from controls 2.1 "Where I/O lives" and sheet E3: process-head devices land on
    EC-3 in JB-3; stage-cartridge devices pass J-SC1-1/2; SOL-2 stations land on the SOL-2
    manifold on the gas-train panel; everything else lands on IO-803 in CAB-1.
  - Conductors and shield, from the points-list signal text by the first matching rule of
    RULES.  Each rule names the text it matches.  A signal no rule matches stops the
    generator: it never guesses.
  - Length, only where the locations electrical column states a run ("run >= 7.8 m",
    "run 5.8 m"); anything else is left empty and counted as unknown.
Nothing here is a tag: the schedule names points, not cables.  Cable numbers and the wire
markers follow the convention of docs/04-subsystems/electrical-power-and-cabinet.md.
"""

import csv
import os
import re

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE))
POINTS = os.path.join(REPO, "controls", "points-list", "points-list-v0.csv")
LOCS = os.path.join(REPO, "controls", "points-list", "locations.csv")
OUT_CSV = os.path.join(HERE, "cable-schedule.csv")
OUT_MD = os.path.join(HERE, "cable-schedule-by-landing.md")
HARDWIRED = ("AI", "AO", "DI", "DO")

# (name, types, pattern on the signal text, conductors, shield).  Order matters: the first match wins.
# conductors None = take the count from the text ("n x ..." channels x 2, "n-wire" n).
RULES = [
    ("no field wire (computed in a controller)", ("AI",), r"\bfrom CTRL-\d+|computed on the AX-", 0, False),
    ("force-guided mirror contact", ("DI",), r"mirror contact", 2, False),
    ("safety-string input (channels x 2)", ("DI",), r"SR-911", "safety", False),
    ("multi-channel contacts", ("DI",), r"^\s*(\d+)\s*x\b", None, False),
    ("RTD, n-wire", ("AI",), r"\b([234])-wire RTD", None, True),
    ("strain bridge, n-wire", ("AI",), r"\b([46])-wire strain", None, True),
    ("thermocouple", ("AI",), r"type-K|\bTC\b", 2, True),
    ("RTD with transmitter (4-20 mA)", ("AI",), r"RTD with 4-20 mA", 2, True),
    ("RTD / NTC, 4-wire by convention", ("AI",), r"\bRTD\b|PT100|PT1000|\bNTC\b", 4, True),
    ("IEPE / accelerometer", ("AI",), r"IEPE|accelerometer", 2, True),
    ("4-20 mA loop", ("AI",), r"4-20 mA", 2, True),
    ("0-10 V / log-linear active sensor (signal pair + supply pair)", ("AI",),
     r"0-10 V|log-linear|\bprobe\b|current-sense|drive analog", 4, True),
    ("analog output", ("AO",), r"0-10 V|4-20 mA", 2, True),
    ("pulse to a counter terminal", ("DI",), r"pulse input|high-speed counter", 3, True),
    ("PSO window line", ("DI",), r"PSO", 2, True),
    ("3-wire PNP sensor", ("DI",), r"PNP", 3, False),
    ("contact (dry, NC, aux, overload, status)", ("DI",),
     r"dry contact|\bNC\b|\bNO\b|aux contact|overload|contact|status|momentary|24 VDC$|24 VDC\b", 2, False),
    ("motorised valve open / close", ("DO",), r"open/close", 3, False),
    ("fast logic output", ("DO",), r"TTL|fast output", 2, True),
    ("24 VDC coil / lamp / PWM / run command", ("DO",),
     r"solenoid|relay coil|lamp|PWM|contactor|run\b|24 VDC|trigger|enable", 2, False),
]


def die(msg):
    raise SystemExit("gen_cables: " + msg)


def safety_channels(signal):
    """Channels named in a safety-string input's signal: "2 NC", "1 NO", "2 x 24 VDC status" count
    their number, a bare "aux" or "dry contact" counts one each (controls 9.2's wiring pattern)."""
    n = sum(int(k) for k in re.findall(r"(\d+)\s*(?:x\s*24 VDC status|NC|NO)\b", signal))
    n += len(re.findall(r"\baux\b", signal)) + len(re.findall(r"dry contact", signal))
    if n == 0:
        die("a safety-string input names no channel: %r" % signal)
    return n


# controls 9.2 "Process conditions": series dry contacts energising standard relay K-920
K920_INPUTS = ("PSL-192", "XS-593", "FSL-595")


def safety_groups(signal, tag, unit, exits):
    """Split a safety-string input into its safety group and its read-back group (task 9.2).
    Each clause of the signal (split at ";", "+" and "plus") is counted by safety_channels();
    a clause naming the controller is read-back, any other is safety."""
    ch = {"safety": 0, "read-back": 0}
    for clause in re.split(r";|\+|\bplus\b", signal):
        n = sum(int(k) for k in re.findall(r"(\d+)\s*(?:x\s*24 VDC status|NC|NO)\b", clause))
        n += len(re.findall(r"\baux\b", clause)) + len(re.findall(r"dry contact", clause))
        ch["read-back" if re.search(r"\bcontroller\b", clause) else "safety"] += n
    if ch["safety"] == 0 or ch["read-back"] == 0:
        die("%s: a safety-string input needs a safety and a read-back channel: %r" % (tag, signal))
    if tag in K920_INPUTS:
        s_land, s_exits = "K-920 coil (CAB-1)", exits
    elif unit == "process head":
        s_land, s_exits = "SR-911 (CAB-1) via J-PH1-3", "J-PH1-3"
    else:
        s_land, s_exits = "SR-911 (CAB-1)", exits
    rb_exits = "; ".join(e for e in (x.strip() for x in exits.split(";")) if e and e != "J-PH1-3")
    return [
        {"group": "safety", "landing": s_land, "exits": s_exits, "conductors": 2 * ch["safety"],
         "rule": "safety-string input: safety channels"},
        {"group": "read-back", "landing": landing(unit, signal), "exits": rb_exits,
         "conductors": 2 * ch["read-back"], "rule": "safety-string input: read-back"},
    ]


def classify(signal, typ, tag):
    for name, types, pat, cond, shield in RULES:
        if typ not in types:
            continue
        m = re.search(pat, signal, re.I)
        if not m:
            continue
        if cond == "safety":
            cond = 2 * safety_channels(signal)
        elif cond is None:
            n = int(m.group(1))
            cond = n * 2 if name.startswith("multi-channel") else n
        return {"rule": name, "conductors": cond, "shield": shield}
    die("%s (%s): no rule matches its signal %r; add a rule that names the text" % (tag, typ, signal))


# a run counts only when it is stated to CAB-1, not a power run elsewhere ("drawn VFD-motor run 4.6 m")
_RUN = re.compile(r"\brun\s*(>=|≥|about|~)?\s*(\d+(?:\.\d+)?)\s*m\b[^;]{0,60}?\bCAB-1", re.I)


def run_length(electrical):
    m = _RUN.search(electrical or "")
    if not m:
        return (None, "TBD")
    q = m.group(1)
    return (float(m.group(2)), ">=" if q in (">=", "≥") else ("~" if q else "="))


def landing(unit, signal):
    if unit == "process head":
        return "EC-3 (JB-3)"
    if unit == "stage cartridge":
        return "J-SC1-1/2"
    if unit == "gas-train panel" and re.search(r"\bSOL-2\b", signal):
        return "SOL-2"
    return "IO-803 (CAB-1)"


def read(path):
    with open(path, encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


def hardwired_tags():
    return {r["tag"] for r in read(POINTS) if r["type"] in HARDWIRED}


def build():
    locs = {r["name"]: r for r in read(LOCS)}
    out = []
    for p in read(POINTS):
        if p["type"] not in HARDWIRED:
            continue
        loc = locs.get(p["tag"])
        if loc is None:
            die("%s is hardwired but has no locations.csv row (run gen_locations.py)" % p["tag"])
        cls = classify(p["signal"], p["type"], p["tag"])
        length, q = run_length(loc["electrical"])
        if cls["rule"].startswith("safety-string"):
            groups = safety_groups(p["signal"], p["tag"], loc["unit"], loc["exits"])
            if sum(g["conductors"] for g in groups) != cls["conductors"]:
                die("%s: the safety split does not keep the point's %d conductors" % (p["tag"], cls["conductors"]))
        else:
            groups = [{"group": "", "landing": landing(loc["unit"], p["signal"]), "exits": loc["exits"],
                       "conductors": cls["conductors"], "rule": cls["rule"]}]
        for g in groups:
            out.append({
                "tag": p["tag"], "type": p["type"], "unit": loc["unit"], "exits": g["exits"],
                "landing": g["landing"], "group": g["group"], "signal_class": g["rule"],
                "conductors": g["conductors"], "shield": "yes" if cls["shield"] else "no",
                "length_m": "" if length is None else "%g" % length, "length_basis": q,
                "source": "points list %s signal; locations.csv %s" % (p["tag"], p["tag"]),
            })
    seen = set()
    for r in out:
        key = (r["tag"], r["group"])
        if key in seen:
            die("%s: its conductor group %r appears twice" % (r["tag"], r["group"] or "(whole point)"))
        seen.add(key)
    return out


COLUMNS = ("tag", "type", "unit", "exits", "landing", "group", "signal_class", "conductors", "shield",
           "length_m", "length_basis", "source")


def summary(sched):
    s = {}
    for r in sched:
        v = s.setdefault(r["landing"], {"cables": 0, "conductors": 0, "shielded": 0, "unknown_length": 0,
                                        "known_m": 0.0})
        v["cables"] += 1
        v["conductors"] += int(r["conductors"])
        v["shielded"] += r["shield"] == "yes"
        if r["length_m"] == "":
            v["unknown_length"] += 1
        else:
            v["known_m"] += float(r["length_m"])
    return s


def write(sched):
    with open(OUT_CSV, "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=COLUMNS, lineterminator="\n")
        w.writeheader()
        for r in sched:
            w.writerow(r)
    s = summary(sched)
    lines = ["<!-- generated by controls/cable-schedule/gen_cables.py, do not edit; run the generator -->",
             "", "# Cable schedule: counts per landing node", "",
             "One field cable per hardwired point of `points-list-v0.csv`, from `locations.csv` "
             "(design D7 of change `cabinet-electrical-design-basis`). A safety-string input is two "
             "cables: its safety channels to `SR-911` (or, for the process conditions, `K-920`'s coil) "
             "and its read-back to the I/O (task 9.2; controls 9.2). Lengths are only those an owner "
             "states; the rest are unknown, not estimated. The full list is `cable-schedule.csv`.", "",
             "| Landing | Cables | Conductors | Shielded | Length stated | Length unknown |",
             "|---|---|---|---|---|---|"]
    for k in sorted(s):
        v = s[k]
        lines.append("| %s | %d | %d | %d | %d (%.1f m) | %d |" % (
            k, v["cables"], v["conductors"], v["shielded"], v["cables"] - v["unknown_length"], v["known_m"],
            v["unknown_length"]))
    tot = {key: sum(v[key] for v in s.values()) for key in ("cables", "conductors", "shielded", "unknown_length")}
    lines.append("| **all** | **%d** | **%d** | **%d** | **%d** | **%d** |" % (
        tot["cables"], tot["conductors"], tot["shielded"], tot["cables"] - tot["unknown_length"],
        tot["unknown_length"]))
    cls = {}
    for r in sched:
        cls[r["signal_class"]] = cls.get(r["signal_class"], 0) + 1
    lines += ["", "## By signal class", "", "| Signal class | Cables |", "|---|---|"]
    lines += ["| %s | %d |" % (k, cls[k]) for k in sorted(cls)]
    with open(OUT_MD, "w", encoding="utf-8", newline="\n") as f:
        f.write("\n".join(lines) + "\n")
    return tot


def main():
    sched = build()
    if {r["tag"] for r in sched} != hardwired_tags():
        die("the schedule does not hold every hardwired tag")
    tot = write(sched)
    print("cable schedule: %d cables, %d conductors, %d shielded, %d with a stated length, %d unknown"
          % (tot["cables"], tot["conductors"], tot["shielded"], tot["cables"] - tot["unknown_length"],
             tot["unknown_length"]))
    for k, v in sorted(summary(sched).items()):
        print("  %-28s %3d cables  %4d conductors" % (k, v["cables"], v["conductors"]))
    print("wrote %s and %s" % (os.path.relpath(OUT_CSV, REPO), os.path.relpath(OUT_MD, REPO)))


if __name__ == "__main__":
    main()
