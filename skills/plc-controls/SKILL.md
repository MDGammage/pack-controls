---
name: plc-controls
description: How to keep a machine's controls design (points list, ranges, cables, loop checks, retired names) with pack-controls. Use when adding or changing a tag, a range, a limit, a cable rule or a retired name in a product that pins pack-controls.
---

# PLC and industrial controls, with pack-controls

The points list is the tag authority. Every other controls artefact is generated from it or checked
against it. This pack holds the method. The product holds its data, its sources and its decisions.

## Rules

- **One number, one owner.** A tag, a range, a unit or a failure state is written once, in the
  points list, with its source. A document quotes a count by printing it (`ctl-tally`), never by
  typing it.
- **Tags come from the points list.** A drawing, a cable schedule or a loop-check sheet invents no
  tag.
- **A trip sits inside full scale.** A limit compared against a signal must fall inside its declared
  range, with ten quantisation steps across the tightest band between two levels
  (`ranges.band_check`, `MIN_STEPS = 10`). A log-linear signal is checked in decades.
- **Never guess a conductor count.** A cable is classified by the first rule that names its signal
  text (`cables.classify`). A signal no rule matches stops the run: add a rule that names the text.
- **Lengths are stated or unknown.** A run counts only where a source states it. An unknown length is
  counted as unknown, never estimated.
- **A retired name stays retired.** Keep a cited list (name, status, replaced_by, source), and run
  `ctl-check-retired` against every machine-read place a name is live. Prose is not scanned.

## Point types

| Type | What it is | Channels | Field cable | Loop check |
| --- | --- | --- | --- | --- |
| AI, AO, DI, DO | Hardwired | 1, or n for a DI/DO whose signal begins "n x" | One per point | One row per point |
| serial, axis | A device on a fieldbus or motion bus | 0 | Its bus | One device check |
| bus | A data point in a fieldbus device's process data | 0 | None | Covered by its device's check |
| calc | Computed in a controller | 0 | None | Inspection of its expression |
| pc | A device on the supervisory PC | 0 | None | The acceptance test that owns it |

## Tools

- `ctl-tally POINTS.csv [--area-table]`: the count lines and the per-area table.
- `ctl-check-retired RETIRED.csv LIVE.csv:COLUMN ...`: the retired-names check.
- Python, on `PYTHONPATH` in a seat's cycle: `controls_pack.points`, `.ranges`, `.cables`,
  `.retired`.

## When the pack is wrong

Never edit the pack's checkout (it is read-only). Leave a suggestion in pack-controls' box, with the
case that fails. A product moves to a new version only by a PR that pins its tag and shows its
generated files unchanged, or explains each change.
