# -*- coding: utf-8 -*-
"""The points list's types and the one tally every count is read from.

Split out of gen_points.py so the rule can be tested without writing the CSV
(test_point_types.py).  The type definitions are in gen_points.py's header.
"""
import collections, re

HARDWIRED = ("AI", "AO", "DI", "DO")          # one controller channel each ("n x" DI/DO: n)
DEVICES = ("serial", "axis")                  # one device check each (metrology §2.2 row 4)
BUS = "bus"                                   # a data point in a fieldbus device's process data
KNOWN_TYPES = set(HARDWIRED) | set(DEVICES) | {BUS, "calc", "pc"}
COLUMNS = ("AI", "AO", "DI", "DO", "serial", "axis", BUS, "calc", "pc")


def channels(typ, sig):
    """Controller channels a row takes: n for a DI/DO whose signal begins 'n x',
    1 for any other hardwired row, 0 for every other type."""
    if typ not in HARDWIRED:
        return 0
    m = re.match(r"(\d+) x", sig)
    return int(m.group(1)) if m and typ in ("DI", "DO") else 1


def tally(rows):
    """Count rows (tag, desc, area, type, signal, ...) by type and area."""
    by_area, chan_area = collections.OrderedDict(), collections.OrderedDict()
    by_type, chan = collections.Counter(), collections.Counter()
    for row in rows:
        a, t = row[2], row[3]
        by_area.setdefault(a, collections.Counter())[t] += 1
        by_type[t] += 1
        n = channels(t, row[4])
        if n:
            chan[t] += n
            chan_area.setdefault(a, collections.Counter())[t] += n
    assert set(by_type) <= KNOWN_TYPES, set(by_type) - KNOWN_TYPES
    return {
        "rows": len(rows), "by_type": by_type, "chan": chan,
        "by_area": by_area, "chan_area": chan_area,
        "hw_rows": sum(by_type[k] for k in HARDWIRED),
        "fieldbus": sum(by_type[k] for k in DEVICES),
        "bus": by_type[BUS], "calc": by_type["calc"], "pc": by_type["pc"],
    }


def quotable(t):
    """The two lines every document quotes, printed rather than typed."""
    total = t["hw_rows"] + t["fieldbus"] + t["bus"] + t["calc"] + t["pc"]
    return ("  %d rows = %d hardwired point rows carrying %d channels "
            "+ %d fieldbus devices + %d fieldbus data points "
            "+ %d computed points + %d PC-side devices"
            % (t["rows"], t["hw_rows"], sum(t["chan"].values()), t["fieldbus"],
               t["bus"], t["calc"], t["pc"]),
            "  check: %d + %d + %d + %d + %d = %d rows%s"
            % (t["hw_rows"], t["fieldbus"], t["bus"], t["calc"], t["pc"], total,
               "" if total == t["rows"] else "  *** MISMATCH ***"))


def area_table(t):
    """The per-area table (controls §4.2, architecture §6.3).  DI/DO columns are
    channels; serial, axis, bus, calc and pc are rows."""
    def cells(c, ch):
        return [ch.get(k, 0) if k in HARDWIRED else c.get(k, 0) for k in COLUMNS] + [sum(c.values())]
    tab = ["| Area | AI | AO | DI (ch) | DO (ch) | serial | axis | bus | calc | pc | Rows |",
           "|---|---|---|---|---|---|---|---|---|---|---|"]
    for a, c in t["by_area"].items():
        tab.append("| %s | %s |" % (a.replace(" / ", ", "),
                                    " | ".join(str(v) for v in cells(c, t["chan_area"].get(a, {})))))
    total = cells(t["by_type"], t["chan"])
    tab.append("| **Total** | %s |" % " | ".join("**%d**" % v for v in total))
    assert total[-1] == t["rows"]
    return "\n".join(tab)
