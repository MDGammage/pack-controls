# pack-controls

A jig pack (framework, packs and products design, D1, D5 and D6): the method of a machine's PLC and
industrial controls, with the skill that says how to use it and the tests that hold it.

- `python/controls_pack/`:
  - `points`: point types, channel counting, the tally, the quotable count lines and the per-area table;
  - `ranges`: declared ranges read, test-point values printed without invented precision, and the
    resolution gate's band arithmetic;
  - `cables`: a field cable per hardwired point, classified by first-match rules the product supplies;
  - `retired`: a retired name never comes back live.
- `bin/`: `ctl-tally`, `ctl-check-retired`.
- `skills/plc-controls/SKILL.md`: the rules, for the seats.
- `tests/`: `python3 -m unittest discover -s tests -t .`. `tests/reference/` holds verbatim copies of
  the MCS v2 code this pack came from (commit in `SOURCE_COMMIT`), and `tests/fixtures/` a made-up
  machine's points list, locations and retired names (`tests/make_fixtures.py` writes them; they reach
  every cable rule). Every function is held to its source on that data.

Where it came from: MCS v2's `controls/points-list/` (`point_types.py`, `resolution_gate.py`,
`check_retired_names.py`), `controls/cable-schedule/gen_cables.py` and
`docs/06-commissioning/gen_loop_checks.py`. What stays in MCS: its tags, limits, cable rules, landing
rule, loop-check wording and every section it cites.

Not yet in the pack: the P&ID and electrical symbol library (MCS's `cad/drawlib.py` and
`cad/pid/pidlib.py`), which MCS's GA drawings share.

A product pins it in `.jig/config.toml`:

```toml
[packs]
controls = "v0.1.0"
```

Versions are tags `vX.Y.Z`. A tag is never moved.
