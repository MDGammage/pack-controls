# -*- coding: utf-8 -*-
"""Check that no retired name has come back as a live tag.

    python controls/points-list/check_retired_names.py

Reads
  controls/points-list/retired-names.csv      hand-maintained and cited: each retired, renamed,
                                              deleted or never-allocated name, what replaced it
                                              (if anything) and the ADR, ECO, AD or section that
                                              retired it
  controls/points-list/points-list-v0.csv     the tag column (gen_points.py)
  controls/points-list/locations-source.csv   the name column
  docs/05-bom/bom-v0.csv                      the tag column of every line not flagged RETIRED
  docs/02-system-design/system-architecture.md  sections 9.1 and 9.2, read with gen_bom's own
                                              registry parse, so the parenthesised history notes
                                              there are skipped exactly as the BOM skips them

Fails if
  - a retired name is a live tag in any of those four places;
  - a renamed name's replacement is not live in any of them (the map has gone stale);
  - a row repeats a name, lacks a status or a source, or retires a name onto itself.

Writes nothing.  It is a check, not a generator, and CI runs it in the `generated` job after the
generators.

Prose is not scanned.  Retired names appear in live documents on purpose, as dated history notes
("`CP-G1` is retired, renamed `CP-B7` by ECO-023"); on 2026-10-29 the live document set held 609
such mentions and every one checked was history, so a prose grep would only raise false alarms.
The places checked here are the ones a machine reads a name from.
"""
import csv
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE))
RETIRED_CSV = os.path.join(HERE, "retired-names.csv")
POINTS_CSV = os.path.join(HERE, "points-list-v0.csv")
LOCATIONS_CSV = os.path.join(HERE, "locations-source.csv")
BOM_CSV = os.path.join(REPO, "docs", "05-bom", "bom-v0.csv")

sys.path.insert(0, os.path.join(REPO, "docs", "05-bom"))
from gen_bom import load_structural_tags  # noqa: E402  (sys-arch §9.1 / §9.2, history notes skipped)


def rel(path):
    return os.path.relpath(path, REPO)


def read_csv(path):
    with open(path, encoding="utf-8", newline="") as fh:
        return list(csv.DictReader(fh))


def live_names():
    """{name: [where it is live]} across the four machine-read places."""
    where = {}

    def add(name, place):
        name = name.strip()
        if name:
            where.setdefault(name, []).append(place)

    for row in read_csv(POINTS_CSV):
        add(row["tag"], rel(POINTS_CSV))
    for row in read_csv(LOCATIONS_CSV):
        if not row["name"].startswith("untagged:"):
            add(row["name"], rel(LOCATIONS_CSV))
    for row in read_csv(BOM_CSV):
        if row["provision_flag"] != "RETIRED":
            for tag in row["tag"].split(";"):
                add(tag, "%s line %s" % (rel(BOM_CSV), row["line_id"]))
    for name in load_structural_tags():
        add(name, "system-architecture.md §9.1/§9.2")
    return where


def main():
    rows = read_csv(RETIRED_CSV)
    live = live_names()
    errors, seen = [], set()
    for n, row in enumerate(rows, start=2):
        name, new = row["name"].strip(), row["replaced_by"].strip()
        at = "%s line %d (%s)" % (rel(RETIRED_CSV), n, name)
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
    if errors:
        for e in errors:
            print("check_retired_names: " + e, file=sys.stderr)
        sys.exit("check_retired_names: %d problem(s)" % len(errors))
    print("check_retired_names: %d retired names, none live; %d replacements, all live (%d live names read)"
          % (len(rows), sum(1 for r in rows if r["replaced_by"].strip()), len(live)))


if __name__ == "__main__":
    main()
