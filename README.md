# pack-controls

A jig pack (framework, packs and products design, D1, D5 and D6): the method of a machine's PLC and
industrial controls, with the skill that says how to use it and the tests that hold it.

- `python/controls_pack/`:
  - `points`: point types, channel counting, the tally, the quotable count lines and the per-area table;
  - `ranges`: declared ranges read, test-point values printed without invented precision, and the
    resolution gate's band arithmetic;
  - `cables`: a field cable per hardwired point, classified by first-match rules the product supplies;
  - `retired`: a retired name never comes back live;
  - `drawing`: the sheets themselves. An SVG sheet writer with a provenance legend and a title block,
    ISA-5.1 instrument and P&ID symbols, IEC 60617-style electrical symbols, controls-network and
    state-machine blocks, orthogonal routing and a text-collision checker. Pure Python. A product
    sets its name, revision, generator path and datum note on a `Sheet` subclass.
- `bin/`: `ctl-tally`, `ctl-check-retired`.
- `skills/plc-controls/SKILL.md`: the rules, for the seats.
- `tests/`: `python3 -m unittest discover -s tests -t .`. `tests/reference/` holds verbatim copies of
  the MCS v2 code this pack came from (commit in `SOURCE_COMMIT`), and `tests/fixtures/` a made-up
  machine's points list, locations and retired names (`tests/make_fixtures.py` writes them; they reach
  every cable rule). Every function is held to its source on that data.

Where it came from: MCS v2's `controls/points-list/` (`point_types.py`, `resolution_gate.py`,
`check_retired_names.py`), `controls/cable-schedule/gen_cables.py` and
`docs/06-commissioning/gen_loop_checks.py`, and (v0.2) `cad/drawlib.py`. What stays in MCS: its tags, limits, cable rules, landing
rule, loop-check wording and every section it cites.

`drawing` serves MCS's GA sheets and explainers too, not only its P&ID and electrical sheets. MCS's
`cad/pid/pidlib.py` (its line-service palette and its sheet checks) stays MCS's.

A product pins it in `.jig/config.toml`:

```toml
[packs]
controls = "v0.2.0"
```

Versions are tags `vX.Y.Z`. A tag is never moved.
