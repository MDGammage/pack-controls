# -*- coding: utf-8 -*-
"""A field cable per hardwired point, classified from the points list's signal text.

A product hands classify() its own rules: (name, types, pattern on the signal text, conductors,
shield), first match wins. conductors is a number, None (read n from the pattern's first group:
"n x" contacts are n pairs, an "n-wire" sensor n conductors), or "safety" (two per contact the
signal names, from count_contacts()). A signal no rule matches stops the run. The schedule never
guesses a conductor count.

From MCS v2's controls/cable-schedule/gen_cables.py, unchanged in behaviour (tests/test_cables.py
holds it to that file over every hardwired point of the MCS points list).
"""
import re

_CONTACTS = re.compile(r"(\d+)\s*(?:x\s*24 VDC status|NC|NO)\b")


def count_contacts(text):
    """Channels a contact signal names: "2 NC", "1 NO", "2 x 24 VDC status" count their number; a
    bare "aux" or "dry contact" counts one each. 0 when it names none."""
    n = sum(int(k) for k in _CONTACTS.findall(text))
    n += len(re.findall(r"\baux\b", text)) + len(re.findall(r"dry contact", text))
    return n


def classify(rules, signal, typ, tag, die):
    """{"rule", "conductors", "shield"} for a point, by the first matching rule; die(message)
    when none matches, or when a safety rule's signal names no channel."""
    for name, types, pat, cond, shield in rules:
        if typ not in types:
            continue
        m = re.search(pat, signal, re.I)
        if not m:
            continue
        if cond == "safety":
            n = count_contacts(signal)
            if n == 0:
                die("a safety-string input names no channel: %r" % signal)
            cond = 2 * n
        elif cond is None:
            n = int(m.group(1))
            cond = n * 2 if name.startswith("multi-channel") else n
        return {"rule": name, "conductors": cond, "shield": shield}
    die("%s (%s): no rule matches its signal %r; add a rule that names the text" % (tag, typ, signal))


def run_length(text, pattern):
    """(metres, basis) from a run a source states, or (None, "TBD"). pattern's groups are the
    qualifier (">=", "≥", "about", "~" or none) and the number; basis is ">=", "~" or "="."""
    m = pattern.search(text or "")
    if not m:
        return (None, "TBD")
    q = m.group(1)
    return (float(m.group(2)), ">=" if q in (">=", "≥") else ("~" if q else "="))


def summary(sched):
    """Per landing: cables, conductors, shielded, unknown lengths and the stated metres."""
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
