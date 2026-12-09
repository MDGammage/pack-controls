# -*- coding: utf-8 -*-
"""A retired name never comes back as a live tag.

A product keeps a hand-maintained, cited list of retired names (name, status, replaced_by, source),
and says where its live names are read from (its points list, its locations, its BOM, its
architecture registry). check() then fails when:
- a retired name is live anywhere;
- a renamed name's replacement is live nowhere (the map has gone stale);
- a row repeats a name, lacks a status or a source, or retires a name onto itself.

Prose is not scanned: retired names appear in live documents on purpose, as dated history notes.

From MCS v2's controls/points-list/check_retired_names.py, unchanged in behaviour.
"""
import csv


def read_csv(path):
    with open(path, encoding="utf-8", newline="") as fh:
        return list(csv.DictReader(fh))


def add_live(where, name, place):
    """Record name as live in place (a blank name is skipped)."""
    name = name.strip()
    if name:
        where.setdefault(name, []).append(place)


def check(rows, live, label):
    """The problems with the retired-names rows against {name: [places it is live]}. label is how the
    list is named in a message (its path), and row n is its line n + 2 (after the header)."""
    errors, seen = [], set()
    for n, row in enumerate(rows, start=2):
        name, new = row["name"].strip(), row["replaced_by"].strip()
        at = "%s line %d (%s)" % (label, n, name)
        if name in seen:
            errors.append("%s: name listed twice" % at)
        seen.add(name)
        if not row["status"].strip() or not row["source"].strip():
            errors.append("%s: status and source are both required" % at)
        if new == name:
            errors.append("%s: retired onto itself" % at)
        if name in live:
            errors.append("%s: retired, but live in %s" % (at, "; ".join(live[name])))
        if new and new not in live:
            errors.append("%s: its replacement %s is live nowhere" % (at, new))
    return errors
