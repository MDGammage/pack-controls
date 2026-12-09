# -*- coding: utf-8 -*-
"""Drawing primitives for generated engineering sheets: an SVG sheet writer, ISA-5.1 instrument and
P&ID symbols, IEC 60617-style electrical symbols, controls-network and state-machine blocks, routing
helpers and a text-collision checker. Pure Python, no dependencies.

It carries two things every drawing set needs:

  * the **provenance classes** - the colour and dash language that says, on every line of every
    sheet, whether the thing drawn is frozen by a binding decision, owned and settled, a labelled
    working assumption, a declared TBD, or owned by nobody at all; and
  * a **minimal SVG sheet writer** - world-to-page mapping, dimensions, leaders, an annotation
    column and a title block that repeats the disclaimer on every sheet.

It owns no number: it draws what a generator hands it. A product sets its own name, revision,
default generator path and datum note on a subclass of Sheet (PROJECT, REV, REV_DATE, GENERATOR,
DATUM_NOTE).

Below the Sheet class sits a page-coordinate **symbol library** for schematic sheets (P&ID,
electrical, network, state machine) and an opt-in **layout checker**. Families are prefixed by the
convention they follow:

  isa_*   ISA-5.1 instrument symbols (bubble, panel bar, shared display, PLC,
          interlock diamond), tag split prefix / loop number
  pid_*   valves and process equipment, each with an optional fail state
  iec_*   IEC 60617-style electrical symbols, safety relay, drive with STO
  net_*   controls network blocks, cables and bus lines
  sm_*    state-machine nodes, transitions and start / end markers
  arrowhead, ortho_points, route, connector - shared arrow and routing helpers
  track_layout, layout_issues, layout_report, assert_legible, mark_issues -
          text-collision checking; tracking is off unless a sheet asks for it

Every symbol takes a Sheet first and page coordinates (like ptext / pline / prect), returns a dict
of named connection points in page coordinates, and records the tag it was given in
sheet.drawn_tags so a generator can check it against its points list.

From MCS v2's cad/drawlib.py, unchanged in behaviour once a Sheet subclass sets MCS's title-block
values (tests/test_drawing.py holds every symbol to that file, byte for byte).
"""

import math
import os
from collections import namedtuple


# ---------------------------------------------------------------------------
# Provenance classes - the whole legend of the drawing set
# ---------------------------------------------------------------------------
FROZEN = "frozen"    # a binding decision; moving it needs a change order
OWNED = "owned"      # a section owns it and has settled it
WA = "wa"            # working assumption, labelled [WA] by its owner
TBD = "tbd"          # declared TBD-MG or TBD-VQ by its owner
NONE = "none"        # no owner anywhere - drawing-only, decides nothing

PROV_LABEL = {
    FROZEN: "frozen (arbitration decision)",
    OWNED: "owned and settled",
    WA: "working assumption [WA]",
    TBD: "declared TBD",
    NONE: "no owner - drawing-only",
}
PROV_COLOUR = {
    FROZEN: "#0f766e",
    OWNED: "#3d4756",
    WA: "#b45309",
    TBD: "#7c3aed",
    NONE: "#b91c1c",
}
PROV_DASH = {
    FROZEN: None,
    OWNED: None,
    WA: "7 4",
    TBD: "9 3 2 3",
    NONE: "2 3",
}

# ---------------------------------------------------------------------------
# Minimal SVG writer.  World units are mm; each sheet maps them to page units.
# ---------------------------------------------------------------------------
class Sheet(object):
    """One drawing sheet.  World (mm) -> page via scale and origin."""

    # page zones, shared by every sheet
    PAGE_W, PAGE_H = 1440, 1020
    MODEL_L, MODEL_R = 46, 1046      # model area
    MODEL_T, MODEL_B = 30, 880
    ACOL = 1074                      # annotation column left edge
    ACOL_R = 1416

    # Heading of the provenance legend in the title block.  A family whose line colour means
    # something else (a P&ID, where it is the service) overrides it.
    PROV_LEGEND_TITLE = "Line provenance"

    # The product's title-block values, set on a subclass.  PROJECT is printed before the title
    # ("MCS v2 . <title>"); GENERATOR is the repo path printed when a sheet names none; DATUM_NOTE
    # is the default datum line; REV and REV_DATE are the set's one revision and date.
    PROJECT = None
    GENERATOR = None
    DATUM_NOTE = "Dimensions in mm."
    REV = "-"
    REV_DATE = ""

    # Layout logs (opt-in, see track_layout below).  None means "not tracking";
    # tracking only records boxes beside the output and never changes it.
    textlog = None
    symlog = None
    seglog = None

    def __init__(self, number, title, subtitle, scale, ox, oy, y_is_down=False,
                 total=6, page=None, acol=None, model_r=None, x_flip=False,
                 datum_note=None, generator=None, track_text=False):
        # generator: repo path printed in the title block (None: the class's GENERATOR).
        # datum_note: the datum line (None: the class's DATUM_NOTE).
        self.generator = generator
        if track_text:
            track_layout(self)
        self.number = number
        self.title = title
        self.subtitle = subtitle
        self.total = total
        self.datum_note = self.DATUM_NOTE if datum_note is None else datum_note
        if page is not None:
            self.PAGE_W, self.PAGE_H = page
        if acol is not None:
            self.ACOL, self.ACOL_R = acol, self.PAGE_W - 24
        if model_r is not None:
            self.MODEL_R = model_r
        self.w, self.h = self.PAGE_W, self.PAGE_H
        self.k = scale
        self.ox, self.oy = ox, oy
        self.y_is_down = y_is_down   # plan views: world +Y draws down the page
        self.x_flip = x_flip         # world +x draws to the left (a section seen from its -x side)
        self.body = []
        self.notes = []
        self.ay = 52                 # annotation-column cursor

    # -- coordinate transform ------------------------------------------
    def X(self, x):
        return self.ox - self.k * x if self.x_flip else self.ox + self.k * x

    def Y(self, z):
        # elevations: world +Z up.  plans: world +Y down.
        return self.oy + self.k * z if self.y_is_down else self.oy - self.k * z

    def L(self, mm):
        return self.k * mm

    # -- primitives ----------------------------------------------------
    def add(self, s):
        self.body.append(s)

    def line(self, x1, y1, x2, y2, cls=OWNED, w=0.9, dash=None, op=1.0):
        d = dash if dash is not None else PROV_DASH[cls]
        self.add('<line x1="%.2f" y1="%.2f" x2="%.2f" y2="%.2f" stroke="%s" '
                 'stroke-width="%.2f" opacity="%.2f"%s/>'
                 % (self.X(x1), self.Y(y1), self.X(x2), self.Y(y2),
                    PROV_COLOUR[cls], w, op,
                    ' stroke-dasharray="%s"' % d if d else ""))

    def rect(self, x, y, dx, dy, cls=OWNED, w=0.9, fill="none", dash=None, op=1.0):
        # the top-left page corner, whatever the signs of the extents and the senses of the axes
        px, py = min(self.X(x), self.X(x + dx)), min(self.Y(y), self.Y(y + dy))
        d = dash if dash is not None else PROV_DASH[cls]
        self.add('<rect x="%.2f" y="%.2f" width="%.2f" height="%.2f" fill="%s" '
                 'stroke="%s" stroke-width="%.2f" opacity="%.2f"%s/>'
                 % (px, py, self.L(abs(dx)), self.L(abs(dy)), fill, PROV_COLOUR[cls], w, op,
                    ' stroke-dasharray="%s"' % d if d else ""))

    def circle(self, cx, cy, r, cls=OWNED, w=0.9, fill="none", dash=None, op=1.0):
        d = dash if dash is not None else PROV_DASH[cls]
        self.add('<circle cx="%.2f" cy="%.2f" r="%.2f" fill="%s" stroke="%s" '
                 'stroke-width="%.2f" opacity="%.2f"%s/>'
                 % (self.X(cx), self.Y(cy), self.L(r), fill, PROV_COLOUR[cls], w, op,
                    ' stroke-dasharray="%s"' % d if d else ""))

    def poly(self, pts, cls=OWNED, w=0.9, fill="none", dash=None, op=1.0):
        d = dash if dash is not None else PROV_DASH[cls]
        s = " ".join("%.2f,%.2f" % (self.X(a), self.Y(b)) for a, b in pts)
        self.add('<polygon points="%s" fill="%s" stroke="%s" stroke-width="%.2f" '
                 'opacity="%.2f"%s/>' % (s, fill, PROV_COLOUR[cls], w, op,
                                         ' stroke-dasharray="%s"' % d if d else ""))

    def text(self, x, y, s, size=9.0, cls=OWNED, anchor="start", weight="400",
             dy=0.0, italic=False, colour=None):
        self.add('<text x="%.2f" y="%.2f" font-size="%.1f" fill="%s" '
                 'text-anchor="%s" font-weight="%s"%s>%s</text>'
                 % (self.X(x), self.Y(y) + dy, size, colour or PROV_COLOUR[cls],
                    anchor, weight, ' font-style="italic"' if italic else "",
                    esc(s)))
        if self.textlog is not None:
            self._log_text(self.X(x), self.Y(y) + dy, s, size, anchor)

    # page-space text (for annotation blocks that do not sit in the model)
    def ptext(self, px, py, s, size=9.0, colour="#3d4756", anchor="start",
              weight="400", italic=False):
        self.add('<text x="%.2f" y="%.2f" font-size="%.1f" fill="%s" '
                 'text-anchor="%s" font-weight="%s"%s>%s</text>'
                 % (px, py, size, colour, anchor, weight,
                    ' font-style="italic"' if italic else "", esc(s)))
        if self.textlog is not None:
            self._log_text(px, py, s, size, anchor)

    def _log_text(self, px, py, s, size, anchor):
        """Record the estimated page box of one emitted text (tracking only)."""
        s = str(s)
        if not s.strip():
            return
        w = TEXT_W_FACTOR * size * len(s)
        if anchor == "middle":
            x0 = px - w / 2.0
        elif anchor == "end":
            x0 = px - w
        else:
            x0 = px
        y0 = py - TEXT_ASCENT * size
        st = self.__dict__.get("_gstack")
        self.textlog.append(TextBox(s, (x0, y0, x0 + w, y0 + TEXT_H_FACTOR * size),
                                    st[0] if st else None, size))

    def pline(self, x1, y1, x2, y2, colour="#3d4756", w=0.8, dash=None, op=1.0):
        self.add('<line x1="%.2f" y1="%.2f" x2="%.2f" y2="%.2f" stroke="%s" '
                 'stroke-width="%.2f" opacity="%.2f"%s/>'
                 % (x1, y1, x2, y2, colour, w, op,
                    ' stroke-dasharray="%s"' % dash if dash else ""))

    def prect(self, x, y, dx, dy, colour="#3d4756", w=0.8, fill="none", dash=None):
        self.add('<rect x="%.2f" y="%.2f" width="%.2f" height="%.2f" fill="%s" '
                 'stroke="%s" stroke-width="%.2f"%s/>'
                 % (x, y, dx, dy, fill, colour, w,
                    ' stroke-dasharray="%s"' % dash if dash else ""))

    # -- dimensions ----------------------------------------------------
    def dim_v(self, z1, z2, x, label, cls=OWNED, side=1, tick=6.0, size=8.4,
              from_x=None):
        """Vertical dimension between two heights, witness lines back to from_x."""
        px = self.X(x)
        p1, p2 = self.Y(z1), self.Y(z2)
        c = PROV_COLOUR[cls]
        if from_x is not None:
            fx = self.X(from_x)
            self.pline(fx, p1, px + side * 3, p1, c, 0.45, "2 2", 0.8)
            self.pline(fx, p2, px + side * 3, p2, c, 0.45, "2 2", 0.8)
        self.pline(px, p1, px, p2, c, 0.7)
        for p in (p1, p2):
            self.pline(px - 2.6, p, px + 2.6, p, c, 0.9)
        mid = (p1 + p2) / 2.0
        anchor = "start" if side > 0 else "end"
        self.ptext(px + side * 4.5, mid + 3.0, label, size, c, anchor)

    def dim_h(self, x1, x2, z, label, cls=OWNED, above=True, size=8.4, from_z=None):
        py = self.Y(z)
        p1, p2 = self.X(x1), self.X(x2)
        c = PROV_COLOUR[cls]
        if from_z is not None:
            fz = self.Y(from_z)
            self.pline(p1, fz, p1, py + (3 if not above else -3), c, 0.45, "2 2", 0.8)
            self.pline(p2, fz, p2, py + (3 if not above else -3), c, 0.45, "2 2", 0.8)
        self.pline(p1, py, p2, py, c, 0.7)
        for p in (p1, p2):
            self.pline(p, py - 2.6, p, py + 2.6, c, 0.9)
        mid = (p1 + p2) / 2.0
        self.ptext(mid, py - 4.0 if above else py + 10.0, label, size, c, "middle")

    def leader(self, x, z, px, py, label, cls=OWNED, size=8.4, anchor="start"):
        """Leader from a model point to a page-space label."""
        c = PROV_COLOUR[cls]
        self.pline(self.X(x), self.Y(z), px, py, c, 0.5, "3 2", 0.9)
        self.add('<circle cx="%.2f" cy="%.2f" r="1.5" fill="%s"/>'
                 % (self.X(x), self.Y(z), c))
        off = 3 if anchor == "start" else -3
        self.ptext(px + off, py + 3.0, label, size, c, anchor)

    def note(self, s, cls=NONE):
        self.notes.append((s, cls))

    # -- annotation column ---------------------------------------------
    def annot(self, title, lines, cls=OWNED, at=None, gap=13):
        """A keyed block in the right-hand column, with an optional leader
        back to a model point `at` = (world_x, world_z)."""
        c = PROV_COLOUR[cls]
        y0 = self.ay
        # A leader is only worth drawing when it stays short. Across a whole
        # sheet it obscures more than it identifies, and the block title
        # already names its subject.
        if at is not None and self.X(at[0]) > self.ACOL - 430:
            mx, my = self.X(at[0]), self.Y(at[1])
            self.pline(mx, my, self.ACOL - 12, y0 - 3.4, c, 0.5, "3 2", 0.85)
            self.add('<circle cx="%.2f" cy="%.2f" r="1.6" fill="%s"/>' % (mx, my, c))
            self.pline(self.ACOL - 12, y0 - 3.4, self.ACOL - 4, y0 - 3.4, c, 0.5,
                       "3 2", 0.85)
        if title:
            self.ptext(self.ACOL, self.ay, title, 9.2, c, weight="650")
            self.ay += 13.5
        for ln in lines:
            self.ptext(self.ACOL, self.ay, ln, 8.3, c)
            self.ay += 11.6
        self.ay += gap
        return y0

    def ladder(self, x, entries, size=8.2, tick=16):
        """Short in-model labels hung off a column of heights: [(z, text, cls)].
        Entries closer together than the text leading are stacked, not merged."""
        used = []
        for z, txt, cls in entries:
            py = self.Y(z)
            while any(abs(py - u) < 10.5 for u in used):
                py -= 10.5
            used.append(py)
            c = PROV_COLOUR[cls]
            self.pline(self.X(x), self.Y(z), self.X(x) + tick, self.Y(z), c, 0.6)
            if abs(py - self.Y(z)) > 0.5:
                self.pline(self.X(x) + tick, self.Y(z), self.X(x) + tick + 8, py, c, 0.5)
            self.ptext(self.X(x) + tick + 11, py + 3.0, txt, size, c)

    def atable(self, title, rows, cls=OWNED, w1=44, w2=88):
        """A three-column table in the annotation column: value, term, source."""
        c = PROV_COLOUR[cls]
        if title:
            self.ptext(self.ACOL, self.ay, title, 9.2, c, weight="650")
            self.ay += 14
        for val, term, src, rcls in rows:
            rc = PROV_COLOUR[rcls]
            self.ptext(self.ACOL + w1, self.ay, val, 8.4, rc, anchor="end",
                       weight="600")
            self.ptext(self.ACOL + w1 + 8, self.ay, term, 8.3, rc)
            self.ptext(self.ACOL_R, self.ay, src, 7.6, rc, anchor="end")
            self.ay += 11.8
        self.ay += 13

    # -- output --------------------------------------------------------
    def render(self):
        parts = []
        parts.append('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 %d %d" '
                     'width="%d" height="%d" font-family="Inter, \'Helvetica Neue\', '
                     'Arial, sans-serif">' % (self.w, self.h, self.w, self.h))
        parts.append('<rect width="%d" height="%d" fill="#ffffff"/>' % (self.w, self.h))
        parts.append("\n".join(self.body))
        parts.append(self._title_block())
        parts.append("</svg>")
        return "\n".join(parts)

    def _title_block(self):
        b = []
        W, H = self.w, self.h
        # sheet border
        b.append('<rect x="10" y="10" width="%d" height="%d" fill="none" '
                 'stroke="#c3c9d2" stroke-width="1"/>' % (W - 20, H - 20))
        ty = H - 92
        b.append('<line x1="10" y1="%d" x2="%d" y2="%d" stroke="#c3c9d2" '
                 'stroke-width="1"/>' % (ty, W - 10, ty))
        b.append('<text x="24" y="%d" font-size="14" font-weight="650" '
                 'fill="#1c222c">%s</text>' % (ty + 24, (esc(self.PROJECT) + " &#183; " if self.PROJECT else "")
                                                + esc(self.title)))
        b.append('<text x="24" y="%d" font-size="9.5" fill="#5b6472">%s</text>'
                 % (ty + 40, esc(self.subtitle)))
        b.append('<text x="24" y="%d" font-size="8.6" fill="#8a929e">Derived view. '
                 'Generated by %s from the sections named on the '
                 'drawing. It owns no number and is not a fabrication '
                 'drawing.</text>' % (ty + 55, esc(self.generator or self.GENERATOR
                                                   or "its generator")))
        b.append('<text x="24" y="%d" font-size="8.6" fill="#8a929e">%s '
                 'Sheet %s of %s &#183; rev %s &#183; %s</text>'
                 % (ty + 69, esc(self.datum_note), self.number, self.total,
                    self.REV, self.REV_DATE))

        # provenance legend
        lx = W - 300
        b.append('<text x="%d" y="%d" font-size="8.6" font-weight="600" '
                 'fill="#5b6472">%s</text>' % (lx, ty + 20,
                                              esc(self.PROV_LEGEND_TITLE)))
        order = [FROZEN, OWNED, WA, TBD, NONE]
        for i, p in enumerate(order):
            yy = ty + 32 + i * 11.5
            d = PROV_DASH[p]
            b.append('<line x1="%d" y1="%.1f" x2="%d" y2="%.1f" stroke="%s" '
                     'stroke-width="1.6"%s/>'
                     % (lx, yy - 3, lx + 26, yy - 3, PROV_COLOUR[p],
                        ' stroke-dasharray="%s"' % d if d else ""))
            b.append('<text x="%d" y="%.1f" font-size="8.2" fill="%s">%s</text>'
                     % (lx + 32, yy, PROV_COLOUR[p], esc(PROV_LABEL[p])))

        # sheet notes
        for i, (s, cls) in enumerate(self.notes):
            b.append('<text x="24" y="%.1f" font-size="8.4" fill="%s">%s</text>'
                     % (H - 108 - (len(self.notes) - 1 - i) * 11.5,
                        PROV_COLOUR[cls], esc(s)))
        return "\n".join(b)


def esc(s):
    return (str(s).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;"))


def hatch_def(sheet, ident, colour="#3d4756", op=0.30):
    sheet.add('<defs><pattern id="%s" width="6" height="6" '
              'patternTransform="rotate(45)" patternUnits="userSpaceOnUse">'
              '<line x1="0" y1="0" x2="0" y2="6" stroke="%s" stroke-width="1.1" '
              'opacity="%.2f"/></pattern></defs>' % (ident, colour, op))


# ===========================================================================
# Schematic symbol library and layout checker
# ===========================================================================
# Everything below works in page coordinates (px), like ptext / pline / prect:
# on a schematic a position carries no dimension.  Point symbols are centred
# on (x, y); block symbols take a box (x, y = top-left corner, w, h).  Every
# symbol returns a dict of named connection points in page coordinates, plus
# "box" = the body's bounding box (x0, y0, x1, y1), labels excluded.  Symbols
# that can turn take rot = 0 / 90 / 180 / 270 (degrees clockwise on the page);
# geometry turns, text stays upright.  Style matches gen_pid.py: ink #1c222c,
# white-filled bodies so a line passing behind is masked, 1.2-1.4 outlines,
# 7.0-8.6 text, fail actions in FAIL_COLOUR (neutral ink, not a provenance or
# service colour).

INK, INK2, INK3 = "#1c222c", "#5b6472", "#8a929e"
PAPER = "#ffffff"
FILL = "#f6f8fa"
# Fail-action text (FC / FO / FL / FI): neutral ink, as ISA-5.1 prints the fail
# action.  It is deliberately not PROV_COLOUR[NONE] (the no-owner red), not the
# safety service and not any other service colour.
FAIL_COLOUR = "#1c222c"
# The safety string's, the fieldbus's and the supervisory network's colours.  A product whose
# line palette names them should check at import that they still match, so the symbols that use
# them (iec_drive_sto, net_*) draw in the same colours as the sheets' lines.
SAFETY_COLOUR = "#c81e74"      # hardwired safety string
BUS_COLOUR = "#1e3a8a"         # EtherCAT fieldbus
NET_COLOUR = "#9ca3af"         # supervisory network
NET_DASH = "6 3"
TAG_SIZE, NOTE_SIZE, FAIL_SIZE, PIN_SIZE = 7.4, 7.0, 7.0, 6.4
TITLE_SIZE, LINE_SIZE = 8.6, 7.4
SYM_W = 1.3                    # symbol outline stroke
WIRE_W = 1.2                   # wire / connector stroke
LEAD = 9.0                     # pitch of the label lines under a symbol
LINE_PITCH = 10.4              # pitch of body lines inside a block
FAIL_STATES = ("NC", "NO", "FC", "FO", "FL", "FI", "FLC", "FLO")
# The fail actions the set prints (drawing round 3, resolution R12): FC fail
# closed, FO fail open, FL fail last / locked, FI fail indeterminate - what the
# valve does on loss of power or pilot air.  A spring-return valve that is
# closed de-energised is FC; open de-energised is FO.  NC / NO stay accepted in
# FAIL_STATES only so older calls still build; they are contact types (IEC),
# not fail states, and are no longer printed as one.
FAIL_ACTIONS = ("FC", "FO", "FL", "FI")

# Layout-check estimates.  Deliberately rough.  The sheets name Inter /
# Helvetica, but the review renderer (cairosvg) has neither and falls back to
# DejaVu Sans, which is wider.  Measured 2026-10-16 with PIL over every text of
# the 19 generated SVGs: DejaVu Sans averages 0.52 x size per character
# (95th percentile 0.62) and DejaVu Sans Bold 0.60 (median 0.62).  0.62 covers
# regular text to its 95th percentile and the median bold label (was 0.56,
# tuned for Inter, which under-reserved space under the fallback).
TEXT_W_FACTOR = 0.62           # width  ~ 0.62 x font size x characters
TEXT_H_FACTOR = 1.2            # height ~ 1.2 x font size
TEXT_ASCENT = 0.95             # box top sits 0.95 x size above the baseline

TextBox = namedtuple("TextBox", "text box gid size")
SymBox = namedtuple("SymBox", "name box gid")
Segment = namedtuple("Segment", "p1 p2 gid")
LayoutIssue = namedtuple("LayoutIssue", "kind a b box_a box_b")


class LayoutError(Exception):
    """Raised by assert_legible when a sheet has more layout issues than allowed."""


# ---------------------------------------------------------------------------
# Opt-in layout tracking.  Nothing is recorded until track_layout(sheet) is
# called (or Sheet(..., track_text=True)); recording never alters the SVG.
# ---------------------------------------------------------------------------
def track_layout(s):
    """Start recording text boxes, symbol bodies and connector segments on
    sheet s.  Output is unchanged.  Text emitted before the call is not seen,
    so call it straight after constructing the sheet.  Returns s."""
    if s.textlog is None:
        s.textlog, s.symlog, s.seglog = [], [], []
        s._gstack, s._gseq = [], 0
    return s


def layout_keepout(s, x0, y0, x1, y1, name="keep-out"):
    """Register a page area text must not cover - e.g. a block a generator
    drew with raw SVG.  No-op unless the sheet is tracking."""
    if s.symlog is not None:
        s.symlog.append(SymBox(name, _norm((x0, y0, x1, y1)), None))


def layout_segment(s, p1, p2):
    """Register a line (page coords) for the text-over-line check, e.g. a
    pipe drawn by a generator's own helper.  No-op unless tracking."""
    if s.seglog is not None:
        s.seglog.append(Segment(tuple(p1), tuple(p2), None))


def drawn_tags(s):
    """Tags handed to library symbols on this sheet, in drawing order (to check against the
    product's points list)."""
    return list(s.__dict__.get("drawn_tags", []))


def _tag(s, tag):
    if tag:
        s.__dict__.setdefault("drawn_tags", []).append(tag)


def _gopen(s):
    """Open a symbol group: texts and segments emitted until _gclose belong
    to it, so a symbol's own labels are not reported against its own body.
    Nested symbols join the outermost group."""
    if s.textlog is None:
        return None
    st = s._gstack
    if st:
        gid = st[0]
    else:
        s._gseq += 1
        gid = s._gseq
    st.append(gid)
    return gid


def _gclose(s, gid, name=None, box=None):
    if gid is None:
        return
    s._gstack.pop()
    if box is not None:
        s.symlog.append(SymBox(name or "symbol", _norm(box), gid))


def _gseg(s, pts):
    if s.seglog is None:
        return
    st = s._gstack
    gid = st[0] if st else None
    for a, b in zip(pts[:-1], pts[1:]):
        s.seglog.append(Segment(tuple(a), tuple(b), gid))


# ---------------------------------------------------------------------------
# Low-level emitters (page coordinates)
# ---------------------------------------------------------------------------
def _ink(colour=None, cls=None, default=INK):
    """Resolve (colour, dash): an explicit colour wins; a provenance class
    gives its colour and dash; otherwise the default ink, solid."""
    c = colour or (PROV_COLOUR[cls] if cls else default)
    return c, (PROV_DASH[cls] if cls else None)


def _st(c, w, dash=None):
    return ('stroke="%s" stroke-width="%.2f"%s'
            % (c, w, ' stroke-dasharray="%s"' % dash if dash else ""))


def _pts(pts):
    return " ".join("%.2f,%.2f" % (a, b) for a, b in pts)


def _ln(s, x1, y1, x2, y2, c=INK, w=SYM_W, dash=None):
    s.add('<line x1="%.2f" y1="%.2f" x2="%.2f" y2="%.2f" %s/>'
          % (x1, y1, x2, y2, _st(c, w, dash)))


def _pl(s, pts, c=INK, w=SYM_W, dash=None, fill="none"):
    s.add('<polyline points="%s" fill="%s" %s stroke-linejoin="round" '
          'stroke-linecap="round"/>' % (_pts(pts), fill, _st(c, w, dash)))


def _pg(s, pts, c=INK, w=SYM_W, fill=PAPER, dash=None):
    s.add('<polygon points="%s" fill="%s" %s/>' % (_pts(pts), fill, _st(c, w, dash)))


def _ci(s, cx, cy, r, c=INK, w=SYM_W, fill=PAPER, dash=None):
    s.add('<circle cx="%.2f" cy="%.2f" r="%.2f" fill="%s" %s/>'
          % (cx, cy, r, fill, _st(c, w, dash)))


def _dot(s, cx, cy, r, c=INK):
    s.add('<circle cx="%.2f" cy="%.2f" r="%.2f" fill="%s"/>' % (cx, cy, r, c))


def _re(s, x, y, w_, h_, c=INK, w=SYM_W, fill=PAPER, dash=None, rx=0):
    s.add('<rect x="%.2f" y="%.2f" width="%.2f" height="%.2f"%s fill="%s" %s/>'
          % (x, y, w_, h_, ' rx="%.1f"' % rx if rx else "", fill, _st(c, w, dash)))


def _pa(s, d, c=INK, w=SYM_W, fill="none", dash=None):
    s.add('<path d="%s" fill="%s" %s stroke-linejoin="round"/>'
          % (d, fill, _st(c, w, dash)))


def _tx(s, x, y, text, size=TAG_SIZE, colour=INK, anchor="middle", weight="400",
        italic=False):
    s.ptext(x, y, text, size, colour, anchor, weight, italic)


def _tw(text, size):
    return TEXT_W_FACTOR * size * len(str(text))


def _backed(s, x, y, text, size, colour, anchor="middle", weight="400", pad=1.6):
    """Text on a white backing, for labels that sit on top of lines."""
    w = _tw(text, size)
    x0 = x - w / 2.0 if anchor == "middle" else (x - w if anchor == "end" else x)
    s.add('<rect x="%.2f" y="%.2f" width="%.2f" height="%.2f" fill="#ffffff" '
          'opacity="0.92"/>' % (x0 - pad, y - TEXT_ASCENT * size - pad / 2.0,
                                 w + 2 * pad, TEXT_H_FACTOR * size + pad))
    _tx(s, x, y, text, size, colour, anchor, weight)


def _norm(b):
    return (min(b[0], b[2]), min(b[1], b[3]), max(b[0], b[2]), max(b[1], b[3]))


def _union(*boxes):
    return (min(b[0] for b in boxes), min(b[1] for b in boxes),
            max(b[2] for b in boxes), max(b[3] for b in boxes))


# -- rotation: geometry turns inside an SVG group, text stays upright ------
def _rot_open(s, x, y, rot):
    if rot % 360:
        s.add('<g transform="rotate(%g %.2f %.2f)">' % (rot % 360, x, y))


def _rot_close(s, rot):
    if rot % 360:
        s.add('</g>')


def _rp(p, x, y, rot):
    """Rotate page point p about (x, y) by rot degrees clockwise (SVG sense)."""
    r = rot % 360
    dx, dy = p[0] - x, p[1] - y
    if r == 0:
        return (p[0], p[1])
    if r == 90:
        return (x - dy, y + dx)
    if r == 180:
        return (x - dx, y - dy)
    if r == 270:
        return (x + dy, y - dx)
    a = math.radians(r)
    return (x + dx * math.cos(a) - dy * math.sin(a),
            y + dx * math.sin(a) + dy * math.cos(a))


def _rbox(b, x, y, rot):
    pts = [_rp(p, x, y, rot) for p in ((b[0], b[1]), (b[2], b[1]),
                                        (b[0], b[3]), (b[2], b[3]))]
    return (min(p[0] for p in pts), min(p[1] for p in pts),
            max(p[0] for p in pts), max(p[1] for p in pts))


def _rports(d, x, y, rot):
    return dict((k, _rp(v, x, y, rot)) for k, v in d.items())


def _rtexts(s, texts, x, y, rot, c):
    """Upright glyphs centred on (rotated) local points: (text, lx, ly, size)."""
    for t, lx, ly, sz in texts:
        px, py = _rp((lx, ly), x, y, rot)
        _tx(s, px, py + 0.36 * sz, t, sz, c, "middle", "600")


def _pin_labels(s, items, x, y, rot, c=INK3, size=6.2):
    """Small terminal numbers at local points: (text, lx, ly, refx) where
    refx is the local x of the lead the number belongs to.  The anchor
    follows which side of that lead the label lands after rotation."""
    for item in items:
        t, lx, ly = item[:3]
        if not t:
            continue
        refx = item[3] if len(item) > 3 else x
        px, py = _rp((lx, ly), x, y, rot)
        rx, _ = _rp((refx, ly), x, y, rot)
        anchor = "end" if px < rx - 0.5 else ("start" if px > rx + 0.5 else "middle")
        _tx(s, px, py + 2.2, t, size, c, anchor)


def _check_fail(fail):
    if fail and fail not in FAIL_STATES:
        raise ValueError("fail state %r is not one of %s" % (fail, ", ".join(FAIL_STATES)))


def _labels(s, box, tag=None, fail=None, note=None, side="below", colour=INK):
    """The label stack beside a symbol: tag (bold), fail action (FAIL_COLOUR), note
    line(s) (grey).  side: below | above | right | left | none."""
    lines = []
    if tag:
        lines.append((tag, TAG_SIZE, colour, "600"))
    if fail:
        lines.append((fail, FAIL_SIZE, FAIL_COLOUR, "600"))
    if note:
        for n in ([note] if isinstance(note, str) else note):
            lines.append((n, NOTE_SIZE, INK3, "400"))
    if not lines or not side or side == "none":
        return
    x0, y0, x1, y1 = box
    cx, cy = (x0 + x1) / 2.0, (y0 + y1) / 2.0
    if side == "below":
        yy = y1 + 9.0
        for t, sz, c, wt in lines:
            _tx(s, cx, yy, t, sz, c, "middle", wt)
            yy += LEAD
    elif side == "above":
        yy = y0 - 4.0
        for t, sz, c, wt in lines:
            _tx(s, cx, yy, t, sz, c, "middle", wt)
            yy -= LEAD
    elif side in ("right", "left"):
        yy = cy - (len(lines) - 1) * LEAD / 2.0 + 2.6
        xx, anchor = (x1 + 5.0, "start") if side == "right" else (x0 - 5.0, "end")
        for t, sz, c, wt in lines:
            _tx(s, xx, yy, t, sz, c, anchor, wt)
            yy += LEAD
    else:
        raise ValueError("label side %r" % side)


def box_port(box, side, frac=0.5):
    """A point on a box edge: side n/s/e/w, frac 0..1 along it (left to right
    on n/s, top to bottom on e/w).  Use it to spread several connections."""
    x0, y0, x1, y1 = box
    if side == "n":
        return (x0 + frac * (x1 - x0), y0)
    if side == "s":
        return (x0 + frac * (x1 - x0), y1)
    if side == "w":
        return (x0, y0 + frac * (y1 - y0))
    if side == "e":
        return (x1, y0 + frac * (y1 - y0))
    raise ValueError("side %r" % side)


def _compass(box):
    x0, y0, x1, y1 = box
    cx, cy = (x0 + x1) / 2.0, (y0 + y1) / 2.0
    return {"n": (cx, y0), "s": (cx, y1), "e": (x1, cy), "w": (x0, cy),
            "c": (cx, cy), "box": box}


# ---------------------------------------------------------------------------
# Arrowheads and orthogonal routing
# ---------------------------------------------------------------------------
def arrowhead(s, tip, frm, size=6.0, colour=INK2, style="filled", cls=None):
    """Arrowhead with its point at `tip`, pointing away from `frm`.
    style: filled | closed (white fill, outlined) | open (two strokes).
    Returns the base-centre point, where a line should stop."""
    c, _ = _ink(colour, cls, INK2)
    dx, dy = tip[0] - frm[0], tip[1] - frm[1]
    n = math.hypot(dx, dy) or 1.0
    ux, uy = dx / n, dy / n
    px, py = -uy, ux
    hw = 0.5 * size
    bx, by = tip[0] - size * ux, tip[1] - size * uy
    a = (bx + hw * px, by + hw * py)
    b = (bx - hw * px, by - hw * py)
    if style == "open":
        _pl(s, [a, tip, b], c, 1.1)
    elif style == "closed":
        _pg(s, [tip, a, b], c, 1.0, PAPER)
    else:
        s.add('<polygon points="%s" fill="%s"/>' % (_pts([tip, a, b]), c))
    return (bx, by)


_DIRS = {"e": (1, 0), "w": (-1, 0), "n": (0, -1), "s": (0, 1)}


def _clean(pts):
    """Drop repeated points and the middle of collinear runs."""
    out = []
    for p in pts:
        p = (float(p[0]), float(p[1]))
        if out and abs(p[0] - out[-1][0]) < 0.01 and abs(p[1] - out[-1][1]) < 0.01:
            continue
        out.append(p)
    i = 1
    while i < len(out) - 1:
        (ax, ay), (bx, by), (cx, cy) = out[i - 1], out[i], out[i + 1]
        if (abs(ax - bx) < 0.01 and abs(bx - cx) < 0.01) or \
           (abs(ay - by) < 0.01 and abs(by - cy) < 0.01):
            out.pop(i)
        else:
            i += 1
    return out


def ortho_points(p1, p2, start=None, end=None, mode="auto", mid=None, stub=10.0):
    """Orthogonal route from p1 to p2 as a point list.
    start: side of the source the wire leaves from (n/s/e/w); end: side of
    the target it lands on.  Each gets a straight stub of `stub` px.
    mode: auto | hv | vh | hvh | vhv.  mid: x of the vertical run in hvh, or
    y of the horizontal run in vhv (default halfway)."""
    a = (float(p1[0]), float(p1[1]))
    b = (float(p2[0]), float(p2[1]))
    a2, b2 = a, b
    if start:
        a2 = (a[0] + stub * _DIRS[start][0], a[1] + stub * _DIRS[start][1])
    if end:
        b2 = (b[0] + stub * _DIRS[end][0], b[1] + stub * _DIRS[end][1])
    if mode == "auto":
        first_h = (start in ("e", "w")) if start else None
        last_h = (end in ("e", "w")) if end else None
        if first_h is None and last_h is None:
            mode = "hv"
        elif first_h is None:
            mode = "vh" if last_h else "hv"
        elif last_h is None:
            mode = "hv" if first_h else "vh"
        elif first_h and last_h:
            mode = "hvh"
        elif not first_h and not last_h:
            mode = "vhv"
        else:
            mode = "hv" if first_h else "vh"
        # a stub that points away from the target would fold back on itself;
        # turn once more instead
        if mode == "hvh" and start in ("e", "w") and \
                (b2[0] - a2[0]) * _DIRS[start][0] < 0:
            mode = "vhv"
        if mode == "vhv" and start in ("n", "s") and \
                (b2[1] - a2[1]) * _DIRS[start][1] < 0:
            mode = "hvh"
        if mode == "hv" and start in ("e", "w") and \
                (b2[0] - a2[0]) * _DIRS[start][0] < 0:
            mode = "vh"
        if mode == "vh" and start in ("n", "s") and \
                (b2[1] - a2[1]) * _DIRS[start][1] < 0:
            mode = "hv"
    if mode == "hv":
        inner = [a2, (b2[0], a2[1]), b2]
    elif mode == "vh":
        inner = [a2, (a2[0], b2[1]), b2]
    elif mode == "hvh":
        mx = mid if mid is not None else (a2[0] + b2[0]) / 2.0
        if mid is None and start and start == end and start in ("e", "w"):
            mx = max(a2[0], b2[0]) if start == "e" else min(a2[0], b2[0])
        inner = [a2, (mx, a2[1]), (mx, b2[1]), b2]
    elif mode == "vhv":
        my = mid if mid is not None else (a2[1] + b2[1]) / 2.0
        if mid is None and start and start == end and start in ("n", "s"):
            my = max(a2[1], b2[1]) if start == "s" else min(a2[1], b2[1])
        inner = [a2, (a2[0], my), (b2[0], my), b2]
    else:
        raise ValueError("mode %r" % mode)
    return _clean([a] + inner + [b])


def route(s, pts, colour=INK2, w=WIRE_W, dash=None, arrow="end", size=6.0,
          cls=None, style="filled"):
    """Polyline through page points with arrowheads.  arrow: end | start |
    both | None.  The line stops at the arrow base so the tip stays sharp.
    Returns the point list."""
    c, d = _ink(colour, cls, INK2)
    d = dash if dash is not None else d
    pts = _clean(pts)
    if len(pts) < 2:
        return pts
    g = _gopen(s)
    if arrow is True:
        arrow = "end"
    line = list(pts)
    trim = size * 0.8 if style == "filled" else 0.0
    if arrow in ("end", "both"):
        line[-1] = _towards(line[-1], line[-2], trim)
    if arrow in ("start", "both"):
        line[0] = _towards(line[0], line[1], trim)
    _pl(s, line, c, w, d)
    if arrow in ("end", "both"):
        arrowhead(s, pts[-1], pts[-2], size, c, style)
    if arrow in ("start", "both"):
        arrowhead(s, pts[0], pts[1], size, c, style)
    _gseg(s, pts)
    _gclose(s, g)
    return pts


def _towards(p, q, dist):
    dx, dy = q[0] - p[0], q[1] - p[1]
    n = math.hypot(dx, dy)
    if n < 1e-9 or dist <= 0:
        return p
    dist = min(dist, n * 0.9)
    return (p[0] + dx / n * dist, p[1] + dy / n * dist)


def connector(s, p1, p2, start=None, end=None, mode="auto", mid=None, stub=10.0,
              **kw):
    """Orthogonal connector: ortho_points(...) drawn with route(...).  Extra
    keywords go to route (colour, w, dash, arrow, size, cls, style)."""
    return route(s, ortho_points(p1, p2, start, end, mode, mid, stub), **kw)


def junction(s, x, y, r=2.4, colour=INK2, cls=None):
    """A filled connection dot where wires or pipes tee."""
    c, _ = _ink(colour, cls, INK2)
    _dot(s, x, y, r, c)
    return (x, y)


def _path_point(pts, frac):
    """Point and segment direction at a fraction of a polyline's length."""
    segs = [(a, b, math.hypot(b[0] - a[0], b[1] - a[1]))
            for a, b in zip(pts[:-1], pts[1:])]
    total = sum(L for _, _, L in segs) or 1.0
    want = frac * total
    for a, b, L in segs:
        if want <= L or (a, b, L) == segs[-1]:
            t = want / L if L else 0.0
            t = max(0.0, min(1.0, t))
            return (a[0] + t * (b[0] - a[0]), a[1] + t * (b[1] - a[1])), (a, b)
        want -= L
    return pts[-1], (pts[-2], pts[-1])


def _longest_mid(pts):
    best = max(zip(pts[:-1], pts[1:]),
               key=lambda ab: math.hypot(ab[1][0] - ab[0][0], ab[1][1] - ab[0][1]))
    a, b = best
    return ((a[0] + b[0]) / 2.0, (a[1] + b[1]) / 2.0), best


def _line_label(s, at, seg, lines, size, colour, weight="400"):
    """Backed label beside a line: above a horizontal run, right of a vertical
    one, offset perpendicular otherwise."""
    if isinstance(lines, str):
        lines = [lines]
    (ax, ay), (bx, by) = seg
    x, y = at
    n = len(lines)
    pitch = size * 1.25
    if abs(ay - by) < 0.5:                     # horizontal: stack above
        y0 = y - 4.0 - (n - 1) * pitch
        for i, t in enumerate(lines):
            _backed(s, x, y0 + i * pitch, t, size, colour, "middle", weight)
    elif abs(ax - bx) < 0.5:                   # vertical: to the right
        y0 = y + 2.6 - (n - 1) * pitch / 2.0
        for i, t in enumerate(lines):
            _backed(s, x + 5.0, y0 + i * pitch, t, size, colour, "start", weight)
    else:
        dx, dy = bx - ax, by - ay
        L = math.hypot(dx, dy) or 1.0
        px, py = dy / L, -dx / L
        if py > 0:
            px, py = -px, -py
        y0 = y + py * 8.0 + 2.6 - (n - 1) * pitch / 2.0
        anchor = "start" if px > 0.2 else ("end" if px < -0.2 else "middle")
        for i, t in enumerate(lines):
            _backed(s, x + px * 8.0, y0 + i * pitch, t, size, colour, anchor, weight)


# ---------------------------------------------------------------------------
# ISA-5.1 instrument symbols
# ---------------------------------------------------------------------------
ISA_LOCATIONS = ("field", "panel", "behind", "local")
ISA_FUNCTIONS = ("discrete", "shared", "plc", "computer", "interlock")


def isa_instrument(s, x, y, tag, location="field", function="discrete", r=13.0,
                   note=None, colour=None, cls=None, size=TAG_SIZE):
    """ISA-5.1 instrument symbol centred on (x, y), tag split at the first
    hyphen: function letters over loop number ("PT-361" -> PT / 361).
    location: field  - no bar (field mounted)
              panel  - solid bar (main panel / HMI, operator accessible)
              behind - dashed bar (behind the panel, not accessible)
              local  - double bar (auxiliary / local panel)
    function: discrete (circle) | shared (circle in square: shared display or
              shared control, i.e. HMI) | plc (diamond in square: PLC logic) |
              computer (hexagon) | interlock (diamond)."""
    if location not in ISA_LOCATIONS:
        raise ValueError("location %r" % location)
    if function not in ISA_FUNCTIONS:
        raise ValueError("function %r" % function)
    c, d = _ink(colour, cls)
    g = _gopen(s)
    hx = hy = r
    avail, avail1 = 1.2 * r, 1.6 * r     # split-tag line width, single-line width
    if function == "discrete":
        _ci(s, x, y, r, c, 1.2, PAPER, d)
    elif function == "shared":
        _re(s, x - r, y - r, 2 * r, 2 * r, c, 1.2, PAPER, d)
        _ci(s, x, y, r, c, 1.2, PAPER, d)
    elif function == "plc":
        hx = hy = 1.3 * r
        _re(s, x - hx, y - hy, 2 * hx, 2 * hy, c, 1.2, PAPER, d)
        _pg(s, [(x, y - hy), (x + hx, y), (x, y + hy), (x - hx, y)], c, 1.0, PAPER, d)
        avail, avail1 = 1.05 * r, 1.5 * r
    elif function == "computer":
        hx = 1.15 * r
        _pg(s, [(x - hx, y), (x - 0.58 * r, y - r), (x + 0.58 * r, y - r),
                (x + hx, y), (x + 0.58 * r, y + r), (x - 0.58 * r, y + r)],
            c, 1.2, PAPER, d)
        avail, avail1 = 1.4 * r, 1.9 * r
    else:                                           # interlock diamond
        hx = hy = 1.3 * r
        _pg(s, [(x, y - hy), (x + hx, y), (x, y + hy), (x - hx, y)], c, 1.2, PAPER, d)
        avail, avail1 = 1.05 * r, 1.5 * r
    bx = hx
    if location == "panel":
        _ln(s, x - bx, y, x + bx, y, c, 1.1)
    elif location == "behind":
        _ln(s, x - bx, y, x + bx, y, c, 1.1, "3 2")
    elif location == "local":
        _ln(s, x - bx, y - 1.3, x + bx, y - 1.3, c, 0.9)
        _ln(s, x - bx, y + 1.3, x + bx, y + 1.3, c, 0.9)
    a, b = (str(tag).split("-", 1) + [""])[:2]

    def fit(t, room):
        sz = size
        while sz > 5.6 and _tw(t, sz) > room:
            sz -= 0.2
        return sz
    if b:
        sz = min(fit(a, avail), fit(b, avail))
        _tx(s, x, y - 0.23 * r, a, sz, c, "middle", "600")
        _tx(s, x, y + 0.65 * r, b, sz, c)
    else:
        _tx(s, x, y + 2.6, a, fit(a, avail1), c, "middle", "600")
    box = (x - hx, y - hy, x + hx, y + hy)
    _labels(s, box, None, None, note, "below", c)
    _tag(s, tag)
    _gclose(s, g, "isa %s" % tag, box)
    return _compass(box)


def isa_field(s, x, y, tag, **kw):
    """Field-mounted discrete instrument (plain bubble)."""
    return isa_instrument(s, x, y, tag, "field", "discrete", **kw)


def isa_panel(s, x, y, tag, **kw):
    """Discrete instrument on the main panel / HMI (bubble with a bar)."""
    return isa_instrument(s, x, y, tag, "panel", "discrete", **kw)


def isa_shared(s, x, y, tag, location="panel", **kw):
    """Shared display / shared control function (circle in square)."""
    return isa_instrument(s, x, y, tag, location, "shared", **kw)


def isa_plc(s, x, y, tag, location="panel", **kw):
    """PLC logic function (diamond in square)."""
    return isa_instrument(s, x, y, tag, location, "plc", **kw)


def isa_interlock(s, x, y, tag, location="field", **kw):
    """Interlock / binary logic (diamond), e.g. "I-H04" or an interlock id."""
    return isa_instrument(s, x, y, tag, location, "interlock", **kw)


# ---------------------------------------------------------------------------
# Valves and process equipment (ISA-5.1 / ISO 10628 style, DIN 28401 pumps)
# Local orientation: flow left to right, actuator up; rot turns the lot.
# ---------------------------------------------------------------------------
VALVE_ACTUATORS = (None, "diaphragm", "solenoid", "manual", "motor")
VALVE_BODIES = ("gate", "globe", "ball", "butterfly")


def _bowtie(s, x, y, c, d, hw=7.0, hh=5.5, w=SYM_W):
    _pg(s, [(x - hw, y - hh), (x - hw, y + hh), (x + hw, y - hh), (x + hw, y + hh)],
        c, w, PAPER, d)


def _actuator(s, x, y, kind, c, d):
    """Actuator on a body centred at (x, y).  Returns (top_y, upright texts)."""
    if not kind:
        return y, []
    if kind == "diaphragm":
        _ln(s, x, y, x, y - 10, c, 1.1)
        _pa(s, "M %.2f %.2f A 7 7 0 0 1 %.2f %.2f Z" % (x - 7, y - 10, x + 7, y - 10),
            c, SYM_W, PAPER, d)
        return y - 17, []
    if kind == "solenoid":
        _ln(s, x, y, x, y - 9, c, 1.1)
        _re(s, x - 5.5, y - 18, 11, 9, c, SYM_W, PAPER, d)
        return y - 18, [("S", x, y - 13.5, 7.0)]
    if kind == "manual":
        _ln(s, x, y, x, y - 10, c, 1.1)
        _ln(s, x - 5.5, y - 10, x + 5.5, y - 10, c, 1.6)
        return y - 10.8, []
    if kind == "motor":
        _ln(s, x, y, x, y - 9, c, 1.1)
        _ci(s, x, y - 14.5, 5.5, c, SYM_W, PAPER, d)
        return y - 20, [("M", x, y - 14.5, 7.0)]
    raise ValueError("actuator %r; one of %s" % (kind, VALVE_ACTUATORS))


def _body_mark(s, x, y, body, c, d):
    if body == "gate":
        _bowtie(s, x, y, c, d)
    elif body == "globe":
        _bowtie(s, x, y, c, d)
        _dot(s, x, y, 2.2, c)
    elif body == "ball":
        _bowtie(s, x, y, c, d)
        _ci(s, x, y, 3.3, c, 1.0, PAPER)
    elif body == "butterfly":
        _re(s, x - 6.5, y - 6.5, 13, 13, c, 0.0, PAPER)        # mask the line
        _ln(s, x - 6.5, y - 6.5, x - 6.5, y + 6.5, c, SYM_W, d)
        _ln(s, x + 6.5, y - 6.5, x + 6.5, y + 6.5, c, SYM_W, d)
        _ln(s, x - 3.6, y + 5.2, x + 3.6, y - 5.2, c, SYM_W)
        _dot(s, x, y, 1.7, c)
    else:
        raise ValueError("body %r; one of %s" % (body, VALVE_BODIES))


def _sense_line(s, x, y, side, c, reach=14.0, top=10.0):
    """Dashed impulse line from the dome edge to the pipe, upstream (side=-1)
    or downstream (side=+1)."""
    ex = x + side * 7.0
    tx = x + side * reach
    _pl(s, [(ex, y - top), (tx, y - top), (tx, y - 1.4)], c, 0.8, "2 1.6")
    _dot(s, tx, y, 1.4, c)
    return (tx, y)


def pid_valve(s, x, y, tag=None, actuator=None, fail=None, body="gate", rot=0,
              note=None, side="below", colour=None, cls=None):
    """Two-way valve.  actuator: None | diaphragm (pneumatic) | solenoid |
    manual | motor.  body: gate (plain bowtie) | globe | ball | butterfly.
    fail: FC / FO / FL / FI (FAIL_ACTIONS), printed in FAIL_COLOUR; NC / NO /
    FLC / FLO are still accepted for older calls.
    Ports: in/w, out/e, act (actuator top), c."""
    _check_fail(fail)
    c, d = _ink(colour, cls)
    g = _gopen(s)
    _rot_open(s, x, y, rot)
    _body_mark(s, x, y, body, c, d)
    top, texts = _actuator(s, x, y, actuator, c, d)
    _rot_close(s, rot)
    _rtexts(s, texts, x, y, rot, c)
    hw = 6.5 if body == "butterfly" else 7.0
    box = _rbox((x - hw, min(y - 6.5 if body == "butterfly" else y - 5.5, top),
                 x + hw, y + (6.5 if body == "butterfly" else 5.5)), x, y, rot)
    p = _rports({"w": (x - hw, y), "e": (x + hw, y), "c": (x, y), "act": (x, top)},
                x, y, rot)
    p["in"], p["out"], p["box"] = p["w"], p["e"], box
    _labels(s, box, tag, fail, note, side, c)
    _tag(s, tag)
    _gclose(s, g, "valve %s" % (tag or ""), box)
    return p


def pid_valve3(s, x, y, tag=None, actuator=None, fail=None, rot=0, note=None,
               side="above", colour=None, cls=None):
    """Three-way valve body: ports a (w), b (e), c (s, the branch).  The fail
    state names the de-energised path in the note if it needs more than a
    code.  Default labels sit above, clear of the branch."""
    _check_fail(fail)
    c, d = _ink(colour, cls)
    g = _gopen(s)
    _rot_open(s, x, y, rot)
    _bowtie(s, x, y, c, d)
    _pg(s, [(x - 5.5, y + 7.0), (x + 5.5, y + 7.0), (x, y)], c, SYM_W, PAPER, d)
    top, texts = _actuator(s, x, y, actuator, c, d)
    _rot_close(s, rot)
    _rtexts(s, texts, x, y, rot, c)
    box = _rbox((x - 7, min(y - 5.5, top), x + 7, y + 7), x, y, rot)
    p = _rports({"a": (x - 7, y), "b": (x + 7, y), "c": (x, y + 7), "act": (x, top)},
                x, y, rot)
    p["box"] = box
    _labels(s, box, tag, fail, note, side, c)
    _tag(s, tag)
    _gclose(s, g, "valve3 %s" % (tag or ""), box)
    return p


def pid_valve_angle(s, x, y, tag=None, actuator=None, fail=None, rot=0, note=None,
                    side="left", colour=None, cls=None):
    """Angle valve (common for vacuum isolation): in from below (s), out to
    the right (e)."""
    _check_fail(fail)
    c, d = _ink(colour, cls)
    g = _gopen(s)
    _rot_open(s, x, y, rot)
    _pg(s, [(x - 5.5, y + 7.0), (x + 5.5, y + 7.0), (x, y)], c, SYM_W, PAPER, d)
    _pg(s, [(x + 7.0, y - 5.5), (x + 7.0, y + 5.5), (x, y)], c, SYM_W, PAPER, d)
    top, texts = _actuator(s, x, y, actuator, c, d)
    _rot_close(s, rot)
    _rtexts(s, texts, x, y, rot, c)
    box = _rbox((x - 5.5, min(y - 5.5, top), x + 7, y + 7), x, y, rot)
    p = _rports({"in": (x, y + 7), "out": (x + 7, y), "act": (x, top)}, x, y, rot)
    p["s"], p["e"], p["box"] = p["in"], p["out"], box
    _labels(s, box, tag, fail, note, side, c)
    _tag(s, tag)
    _gclose(s, g, "angle valve %s" % (tag or ""), box)
    return p


def pid_check(s, x, y, tag=None, fail=None, rot=0, note=None, side="below",
              colour=None, cls=None):
    """Check valve, flow in the arrow direction (local +x).  Ports in, out."""
    _check_fail(fail)
    c, d = _ink(colour, cls)
    g = _gopen(s)
    _rot_open(s, x, y, rot)
    _pg(s, [(x - 6, y - 6), (x - 6, y + 6), (x + 6, y)], c, 1.2, PAPER, d)
    _ln(s, x + 6, y - 6, x + 6, y + 6, c, 1.7)
    _rot_close(s, rot)
    box = _rbox((x - 6, y - 6, x + 6.8, y + 6), x, y, rot)
    p = _rports({"in": (x - 6, y), "out": (x + 6, y)}, x, y, rot)
    p["box"] = box
    _labels(s, box, tag, fail, note, side, c)
    _tag(s, tag)
    _gclose(s, g, "check %s" % (tag or ""), box)
    return p


def pid_regulator(s, x, y, tag=None, sense="down", spring=True, fail=None, rot=0,
                  note=None, side="below", colour=None, cls=None):
    """Self-contained pressure-reducing regulator: body, diaphragm, loading
    spring, and a dashed impulse line to the downstream pipe (sense="down"),
    upstream ("up") or none (None, internally sensed).  Ports in, out, sense."""
    _check_fail(fail)
    c, d = _ink(colour, cls)
    g = _gopen(s)
    _rot_open(s, x, y, rot)
    _bowtie(s, x, y, c, d)
    _ln(s, x, y, x, y - 10, c, 1.1)
    _pa(s, "M %.2f %.2f A 7 7 0 0 1 %.2f %.2f Z" % (x - 7, y - 10, x + 7, y - 10),
        c, SYM_W, PAPER, d)
    top = y - 17
    if spring:
        _pl(s, [(x, y - 17), (x + 3.5, y - 18.6), (x - 3.5, y - 21.2),
                (x + 3.5, y - 23.8), (x - 3.5, y - 26.4), (x, y - 28)], c, 1.0)
        top = y - 28
    sp = None
    if sense:
        sp = _sense_line(s, x, y, 1 if sense == "down" else -1, c)
    _rot_close(s, rot)
    lx = x - 14 if sense == "up" else x - 7
    rx = x + 14 if sense == "down" else x + 7
    box = _rbox((lx, top, rx, y + 5.5), x, y, rot)
    p = _rports({"in": (x - 7, y), "out": (x + 7, y)}, x, y, rot)
    if sp:
        p["sense"] = _rp(sp, x, y, rot)
    p["w"], p["e"], p["box"] = p["in"], p["out"], box
    _labels(s, box, tag, fail, note, side, c)
    _tag(s, tag)
    _gclose(s, g, "regulator %s" % (tag or ""), box)
    return p


def pid_bpr(s, x, y, tag=None, sense="up", fail=None, rot=0, note=None,
            side="below", colour=None, cls=None):
    """Dome-loaded back-pressure regulator: body, dome, a loading connection
    on top of the dome (port "dome"), and the impulse line to the upstream
    pipe it holds (sense="up"; "down" or None also allowed).
    Ports in, out, dome, sense."""
    _check_fail(fail)
    c, d = _ink(colour, cls)
    g = _gopen(s)
    _rot_open(s, x, y, rot)
    _bowtie(s, x, y, c, d)
    _ln(s, x, y, x, y - 10, c, 1.1)
    _pa(s, "M %.2f %.2f A 7 7 0 0 1 %.2f %.2f Z" % (x - 7, y - 10, x + 7, y - 10),
        c, SYM_W, PAPER, d)
    _ln(s, x - 4.6, y - 12.4, x + 4.6, y - 12.4, c, 0.8)     # dome chamber line
    _ln(s, x, y - 17, x, y - 24, c, 1.1)                     # loading port
    _ci(s, x, y - 25.6, 1.6, c, 1.0, PAPER)
    sp = None
    if sense:
        sp = _sense_line(s, x, y, 1 if sense == "down" else -1, c)
    _rot_close(s, rot)
    lx = x - 14 if sense == "up" else x - 7
    rx = x + 14 if sense == "down" else x + 7
    box = _rbox((lx, y - 27.2, rx, y + 5.5), x, y, rot)
    p = _rports({"in": (x - 7, y), "out": (x + 7, y), "dome": (x, y - 27.2)},
                x, y, rot)
    if sp:
        p["sense"] = _rp(sp, x, y, rot)
    p["w"], p["e"], p["box"] = p["in"], p["out"], box
    _labels(s, box, tag, fail, note, side, c)
    _tag(s, tag)
    _gclose(s, g, "bpr %s" % (tag or ""), box)
    return p


def pid_relief(s, x, y, tag=None, fail=None, rot=0, note=None, side="left",
               colour=None, cls=None):
    """Spring-loaded relief valve (PSV), angle body: in from below (s), out to
    the right (e), spring on top."""
    _check_fail(fail)
    c, d = _ink(colour, cls)
    g = _gopen(s)
    _rot_open(s, x, y, rot)
    _pg(s, [(x - 5.5, y + 7.0), (x + 5.5, y + 7.0), (x, y)], c, SYM_W, PAPER, d)
    _pg(s, [(x + 7.0, y - 5.5), (x + 7.0, y + 5.5), (x, y)], c, SYM_W, PAPER, d)
    _pl(s, [(x, y), (x, y - 5), (x + 3.5, y - 6.6), (x - 3.5, y - 9.2),
            (x + 3.5, y - 11.8), (x - 3.5, y - 14.4), (x, y - 16)], c, 1.0)
    _ln(s, x - 3.5, y - 16.8, x + 3.5, y - 16.8, c, 1.1)
    _rot_close(s, rot)
    box = _rbox((x - 5.5, y - 17.4, x + 7, y + 7), x, y, rot)
    p = _rports({"in": (x, y + 7), "out": (x + 7, y)}, x, y, rot)
    p["s"], p["e"], p["box"] = p["in"], p["out"], box
    _labels(s, box, tag, fail, note, side, c)
    _tag(s, tag)
    _gclose(s, g, "relief %s" % (tag or ""), box)
    return p


def pid_filter(s, x, y, tag=None, style="box", fail=None, rot=0, note=None,
               side="below", colour=None, cls=None):
    """Inline filter.  style: box (rectangle with a diagonal element, as on
    sheets P1/P2) | diamond (diamond with a dashed element)."""
    _check_fail(fail)
    c, d = _ink(colour, cls)
    g = _gopen(s)
    _rot_open(s, x, y, rot)
    if style == "diamond":
        _pg(s, [(x - 10, y), (x, y - 10), (x + 10, y), (x, y + 10)], c, 1.2, PAPER, d)
        _ln(s, x, y - 10, x, y + 10, c, 0.9, "2 1.6")
        hw, hh = 10.0, 10.0
    else:
        _re(s, x - 8, y - 10, 16, 20, c, 1.2, PAPER, d)
        _ln(s, x - 8, y + 10, x + 8, y - 10, c, 0.9)
        hw, hh = 8.0, 10.0
    _rot_close(s, rot)
    box = _rbox((x - hw, y - hh, x + hw, y + hh), x, y, rot)
    p = _rports({"in": (x - hw, y), "out": (x + hw, y)}, x, y, rot)
    p["w"], p["e"], p["box"] = p["in"], p["out"], box
    _labels(s, box, tag, fail, note, side, c)
    _tag(s, tag)
    _gclose(s, g, "filter %s" % (tag or ""), box)
    return p


def pid_orifice(s, x, y, tag=None, fail=None, rot=0, note=None, side="below",
                colour=None, cls=None):
    """Restriction orifice: a pair of plates across the line."""
    _check_fail(fail)
    c, d = _ink(colour, cls)
    g = _gopen(s)
    _rot_open(s, x, y, rot)
    _re(s, x - 2.2, y - 2.0, 4.4, 4.0, c, 0.0, PAPER)
    _ln(s, x - 2.2, y - 8, x - 2.2, y + 8, c, 1.6)
    _ln(s, x + 2.2, y - 8, x + 2.2, y + 8, c, 1.6)
    _rot_close(s, rot)
    box = _rbox((x - 3.0, y - 8, x + 3.0, y + 8), x, y, rot)
    p = _rports({"in": (x - 2.2, y), "out": (x + 2.2, y)}, x, y, rot)
    p["w"], p["e"], p["box"] = p["in"], p["out"], box
    _labels(s, box, tag, fail, note, side, c)
    _tag(s, tag)
    _gclose(s, g, "orifice %s" % (tag or ""), box)
    return p


def pid_flow_switch(s, x, y, tag, fail=None, rot=0, note=None, side="right",
                    r=11.0, location="field", colour=None, cls=None):
    """Flow switch: an inline paddle element on the line with its ISA bubble
    above it (local orientation), tag split in the bubble.  Ports in, out,
    bubble (bubble centre)."""
    _check_fail(fail)
    c, d = _ink(colour, cls)
    g = _gopen(s)
    _rot_open(s, x, y, rot)
    _ln(s, x, y - 6.5, x + 3.2, y + 4.5, c, 1.6)               # paddle
    _dot(s, x, y - 6.5, 1.6, c)                                 # pivot
    _ln(s, x, y - 6.5, x, y - 13, c, 1.0)                      # stem
    _rot_close(s, rot)
    bc = _rp((x, y - 13 - r), x, y, rot)
    bp = isa_instrument(s, bc[0], bc[1], tag, location, "discrete", r=r, colour=c,
                        cls=None)
    box = _union(_rbox((x - 6, y - 13, x + 6, y + 5), x, y, rot), bp["box"])
    p = _rports({"in": (x - 6, y), "out": (x + 6, y)}, x, y, rot)
    p["w"], p["e"], p["bubble"], p["box"] = p["in"], p["out"], bc, box
    _labels(s, bp["box"], None, fail, note, side, c)
    _gclose(s, g, "flow switch %s" % tag, box)
    return p


def pid_mfc(s, x, y, tag, rng=None, fail=None, w=60.0, h=26.0, note=None,
            side="below", colour=None, cls=None):
    """Mass-flow controller box centred on (x, y): tag and range inside, fail
    state below.  Ports in/w, out/e, sig/n (setpoint and readback), s."""
    _check_fail(fail)
    c, d = _ink(colour, cls)
    g = _gopen(s)
    _re(s, x - w / 2, y - h / 2, w, h, c, 1.4, PAPER, d, rx=2)
    _tx(s, x, y - 1 if rng else y + 3, tag, 8.0, c, "middle", "650")
    if rng:
        _tx(s, x, y + 9, rng, NOTE_SIZE, INK3)
    box = (x - w / 2, y - h / 2, x + w / 2, y + h / 2)
    p = _compass(box)
    p["in"], p["out"], p["sig"] = p["w"], p["e"], p["n"]
    _labels(s, box, None, fail, note, side, c)
    _tag(s, tag)
    _gclose(s, g, "mfc %s" % tag, box)
    return p


def _peanut(s, cx, cy, a, r, vertical, c):
    """Two-lobe rotor outline: circles of radius r at +-a along one axis."""
    h = math.sqrt(max(r * r - a * a, 0.01))
    if vertical:
        d = ("M %.2f %.2f A %.2f %.2f 0 1 1 %.2f %.2f A %.2f %.2f 0 1 1 %.2f %.2f Z"
             % (cx - h, cy, r, r, cx + h, cy, r, r, cx - h, cy))
    else:
        d = ("M %.2f %.2f A %.2f %.2f 0 1 1 %.2f %.2f A %.2f %.2f 0 1 1 %.2f %.2f Z"
             % (cx, cy - h, r, r, cx, cy + h, r, r, cx, cy - h))
    _pa(s, d, c, 1.0, PAPER)


def pid_roots(s, x, y, tag=None, r=15.0, fail=None, rot=0, note=None,
              side="right", colour=None, cls=None):
    """Roots (lobe) vacuum booster, DIN 28401 style: casing circle with two
    meshing two-lobe rotors.  Ports in/n (high vacuum), out/s (to backing)."""
    _check_fail(fail)
    c, d = _ink(colour, cls)
    g = _gopen(s)
    _rot_open(s, x, y, rot)
    _ci(s, x, y, r, c, 1.4, PAPER, d)
    k = r / 15.0
    _peanut(s, x - 6.0 * k, y, 3.1 * k, 3.6 * k, True, c)
    _peanut(s, x + 3.3 * k, y, 3.1 * k, 3.6 * k, False, c)
    _rot_close(s, rot)
    box = (x - r, y - r, x + r, y + r)
    p = _compass(box)
    p.update(_rports({"in": (x, y - r), "out": (x, y + r)}, x, y, rot))
    _labels(s, box, tag, fail, note, side, c)
    _tag(s, tag)
    _gclose(s, g, "roots %s" % (tag or ""), box)
    return p


def pid_screw_pump(s, x, y, tag=None, r=15.0, fail=None, rot=0, note=None,
                   side="right", colour=None, cls=None):
    """Dry screw vacuum pump, DIN 28401 style: casing circle with a pair of
    meshing screw rotors.  Ports in/n (inlet), out/e (exhaust)."""
    _check_fail(fail)
    c, d = _ink(colour, cls)
    g = _gopen(s)
    _rot_open(s, x, y, rot)
    _ci(s, x, y, r, c, 1.4, PAPER, d)
    k = r / 15.0
    for yy in (y - 3.4 * k, y + 3.4 * k):
        _re(s, x - 9.5 * k, yy - 2.6 * k, 19 * k, 5.2 * k, c, 0.9, PAPER, rx=2.4 * k)
        for i in range(5):
            xx = x - 7.6 * k + i * 3.8 * k
            _ln(s, xx - 1.3 * k, yy + 2.6 * k, xx + 1.3 * k, yy - 2.6 * k, c, 0.8)
    _rot_close(s, rot)
    box = (x - r, y - r, x + r, y + r)
    p = _compass(box)
    p.update(_rports({"in": (x, y - r), "out": (x + r, y)}, x, y, rot))
    _labels(s, box, tag, fail, note, side, c)
    _tag(s, tag)
    _gclose(s, g, "screw pump %s" % (tag or ""), box)
    return p


def pid_vessel(s, x, y, w, h, tag=None, lines=(), heads="ellipse", fail=None,
               note=None, colour=None, cls=None, fill=PAPER, title_size=TITLE_SIZE):
    """Vessel or tank in box (x, y, w, h).  heads: ellipse (2:1 heads, on the
    short ends) | flat (rounded box, e.g. a chamber) | none.  Tag and body
    lines inside, centred.  Ports n/s/e/w/c + box."""
    _check_fail(fail)
    c, d = _ink(colour, cls)
    g = _gopen(s)
    if heads == "ellipse" and h >= w:
        hd = w / 4.0
        _pa(s, "M %.2f %.2f A %.2f %.2f 0 0 1 %.2f %.2f L %.2f %.2f "
               "A %.2f %.2f 0 0 1 %.2f %.2f Z"
            % (x, y + hd, w / 2.0, hd, x + w, y + hd, x + w, y + h - hd,
               w / 2.0, hd, x, y + h - hd), c, 1.4, fill, d)
        ty = y + hd + 12
    elif heads == "ellipse":
        hd = h / 4.0
        _pa(s, "M %.2f %.2f L %.2f %.2f A %.2f %.2f 0 0 1 %.2f %.2f L %.2f %.2f "
               "A %.2f %.2f 0 0 1 %.2f %.2f Z"
            % (x + hd, y, x + w - hd, y, hd, h / 2.0, x + w - hd, y + h,
               x + hd, y + h, hd, h / 2.0, x + hd, y), c, 1.4, fill, d)
        ty = y + 15
    elif heads == "flat":
        _re(s, x, y, w, h, c, 1.4, fill, d, rx=4)
        ty = y + 15
    else:
        _re(s, x, y, w, h, c, 1.4, fill, d)
        ty = y + 15
    cx = x + w / 2.0
    if tag:
        _tx(s, cx, ty, tag, title_size, c, "middle", "650")
        ty += 13
    for ln in lines:
        _tx(s, cx, ty, ln, LINE_SIZE, INK2)
        ty += LINE_PITCH
    box = (x, y, x + w, y + h)
    _labels(s, box, None, fail, note, "below", c)
    _tag(s, tag)
    _gclose(s, g, "vessel %s" % (tag or ""), box)
    return _compass(box)


def pid_hx(s, x, y, tag=None, r=13.0, cw=True, fail=None, rot=0, note=None,
           side="below", colour=None, cls=None):
    """Heat exchanger / cooling-water jacket: shell circle with the coil
    passing through.  With cw=True the coil stubs are labelled CWS (supply,
    left) and CWR (return, right).  Ports cws, cwr (coil), n, s (shell side)."""
    _check_fail(fail)
    c, d = _ink(colour, cls)
    g = _gopen(s)
    _rot_open(s, x, y, rot)
    _ci(s, x, y, r, c, 1.3, PAPER, d)
    k = r / 13.0
    _pl(s, [(x - r - 9, y), (x - 8 * k, y), (x - 5 * k, y - 6 * k),
            (x - 1.6 * k, y + 6 * k), (x + 1.6 * k, y - 6 * k), (x + 5 * k, y + 6 * k),
            (x + 8 * k, y), (x + r + 9, y)], c, 1.1)
    _rot_close(s, rot)
    if cw:
        for t, lx in (("CWS", x - r - 2.0), ("CWR", x + r + 2.0)):
            px, py = _rp((lx, y - 4.0), x, y, rot)
            anchor = "end" if px < x - 0.5 else ("start" if px > x + 0.5 else "middle")
            if anchor == "middle":
                px += 4.0 if t == "CWR" else -4.0
                anchor = "start" if t == "CWR" else "end"
            _tx(s, px, py, t, 6.2, INK3, anchor, "600")
    box = _rbox((x - r - 9, y - r, x + r + 9, y + r), x, y, rot)
    p = _rports({"cws": (x - r - 9, y), "cwr": (x + r + 9, y), "n": (x, y - r),
                 "s": (x, y + r)}, x, y, rot)
    p["box"] = _rbox((x - r, y - r, x + r, y + r), x, y, rot)
    _labels(s, p["box"], tag, fail, note, side, c)
    _tag(s, tag)
    _gclose(s, g, "hx %s" % (tag or ""), p["box"])
    return p


# ---------------------------------------------------------------------------
# IEC 60617-style electrical symbols.  Local orientation: current flows top to
# bottom; a two-terminal element spans y-15 .. y+15 (ports "top", "bottom").
# Multi-pole devices repeat at `pitch` px to the right and name their ports
# t1/b1, t2/b2 ...; `terminals` prints terminal numbers per pole, e.g.
# (("1", "2"), ("3", "4"), ("5", "6")) or ("13", "14") for one pole.
# ---------------------------------------------------------------------------
def _terms(terminals, poles):
    if not terminals:
        return [None] * poles
    if isinstance(terminals[0], str):
        terminals = [terminals]
    return list(terminals) + [None] * (poles - len(terminals))


def _two_terminal_ports(xs, y, x, rot, half=15.0):
    p = {}
    for i, xi in enumerate(xs):
        p["t%d" % (i + 1)] = _rp((xi, y - half), x, y, rot)
        p["b%d" % (i + 1)] = _rp((xi, y + half), x, y, rot)
    p["top"], p["bottom"] = p["t1"], p["b1"]
    return p


def _leads(s, xi, y, c, gap=6.0, half=15.0):
    _ln(s, xi, y - half, xi, y - gap, c, WIRE_W)
    _ln(s, xi, y + gap, xi, y + half, c, WIRE_W)


def _pole_link(s, xs, y, c, x_from=None):
    """Dashed mechanical link through the blade midpoints of ganged poles."""
    if len(xs) > 1 or x_from is not None:
        x0 = x_from if x_from is not None else xs[0] - 3.0
        _ln(s, x0, y, xs[-1] - 3.0, y, c, 0.8, "2 1.6")


def _finish_el(s, g, name, local_box, x, y, rot, tag, note, side, c, ports,
               term_items=()):
    box = _rbox(local_box, x, y, rot)
    _pin_labels(s, term_items, x, y, rot)
    ports["box"] = box
    _labels(s, box, tag, None, note, side, c)
    _tag(s, tag)
    _gclose(s, g, "%s %s" % (name, tag or ""), box)
    return ports


def _term_items(xs, y, terms, half=15.0):
    out = []
    for xi, t in zip(xs, terms):
        if t:
            out.append((t[0], xi - 3.0, y - half + 1.2, xi))
            out.append((t[1], xi - 3.0, y + half - 1.0, xi))
    return out


def iec_breaker(s, x, y, tag=None, poles=1, pitch=14.0, terminals=None, rot=0,
                note=None, side="right", colour=None, cls=None):
    """Circuit breaker (IEC 60617 07-13-05): switch blade with the breaker
    cross at the fixed contact; ganged poles share a dashed link."""
    c, d = _ink(colour, cls)
    g = _gopen(s)
    xs = [x + i * pitch for i in range(poles)]
    _rot_open(s, x, y, rot)
    for xi in xs:
        _leads(s, xi, y, c)
        _ln(s, xi, y + 6, xi - 6.5, y - 7, c, SYM_W)
        _ln(s, xi - 2.4, y - 8.4, xi + 2.4, y - 3.6, c, 1.1)
        _ln(s, xi - 2.4, y - 3.6, xi + 2.4, y - 8.4, c, 1.1)
    _pole_link(s, xs, y - 0.5, c)
    _rot_close(s, rot)
    terms = _terms(terminals, poles)
    return _finish_el(s, g, "breaker", (x - 7, y - 15, xs[-1] + 3, y + 15), x, y,
                      rot, tag, note, side, c, _two_terminal_ports(xs, y, x, rot),
                      _term_items(xs, y, terms))


def iec_disconnect(s, x, y, tag=None, poles=1, pitch=14.0, handle=False,
                   terminals=None, rot=0, note=None, side="right", colour=None,
                   cls=None):
    """Disconnector / isolator (IEC 60617 07-13-06): blade with the isolating
    bar at the fixed contact.  handle=True adds a manual operator."""
    c, d = _ink(colour, cls)
    g = _gopen(s)
    xs = [x + i * pitch for i in range(poles)]
    _rot_open(s, x, y, rot)
    for xi in xs:
        _leads(s, xi, y, c)
        _ln(s, xi, y + 6, xi - 6.5, y - 7, c, SYM_W)
        _ln(s, xi - 3.0, y - 6, xi + 3.0, y - 6, c, 1.3)
    x0 = x - 7
    if handle:
        _pole_link(s, xs, y - 0.5, c, x_from=x - 17)
        _ln(s, x - 17, y - 4.5, x - 17, y + 3.5, c, 1.3)
        x0 = x - 18
    else:
        _pole_link(s, xs, y - 0.5, c)
    _rot_close(s, rot)
    terms = _terms(terminals, poles)
    return _finish_el(s, g, "disconnect", (x0, y - 15, xs[-1] + 3.5, y + 15), x, y,
                      rot, tag, note, side, c, _two_terminal_ports(xs, y, x, rot),
                      _term_items(xs, y, terms))


def iec_fuse(s, x, y, tag=None, poles=1, pitch=14.0, terminals=None, rot=0,
             note=None, side="right", colour=None, cls=None):
    """Fuse (IEC 60617 07-21-01): rectangle with the conductor through it."""
    c, d = _ink(colour, cls)
    g = _gopen(s)
    xs = [x + i * pitch for i in range(poles)]
    _rot_open(s, x, y, rot)
    for xi in xs:
        _re(s, xi - 3.2, y - 8, 6.4, 16, c, SYM_W, PAPER, d)
        _ln(s, xi, y - 15, xi, y + 15, c, WIRE_W)
    _rot_close(s, rot)
    terms = _terms(terminals, poles)
    return _finish_el(s, g, "fuse", (x - 3.2, y - 15, xs[-1] + 3.2, y + 15), x, y,
                      rot, tag, note, side, c, _two_terminal_ports(xs, y, x, rot),
                      _term_items(xs, y, terms))


def iec_coil(s, x, y, tag=None, terminals=("A1", "A2"), rot=0, note=None,
             side="right", colour=None, cls=None):
    """Relay / contactor coil (IEC 60617 07-15-01) with A1 / A2 terminals."""
    c, d = _ink(colour, cls)
    g = _gopen(s)
    _rot_open(s, x, y, rot)
    _leads(s, x, y, c, gap=5.0)
    _re(s, x - 8, y - 5, 16, 10, c, SYM_W, PAPER, d)
    _rot_close(s, rot)
    p = _two_terminal_ports([x], y, x, rot)
    p["link"] = _rp((x - 8, y), x, y, rot)
    return _finish_el(s, g, "coil", (x - 8, y - 15, x + 8, y + 15), x, y, rot, tag,
                      note, side, c, p, _term_items([x], y, _terms(terminals, 1)))


def iec_contact(s, x, y, kind="no", tag=None, main=False, link=False, mirror=False,
                terminals=None, rot=0, note=None, side="right", colour=None,
                cls=None):
    """Make (kind="no", 07-02-01) or break (kind="nc", 07-02-03) contact.
    main=True adds the contactor main-contact arc at the fixed contact.
    link=True draws the mechanical link stub to the left (to a coil or an
    actuator); mirror=True draws that link as the double line of a
    mechanically linked / mirror contact (IEC 60947-5-1 Annex L,
    IEC 60947-4-1 Annex F).  Ports top, bottom, link."""
    if kind not in ("no", "nc"):
        raise ValueError("kind %r" % kind)
    c, d = _ink(colour, cls)
    g = _gopen(s)
    _rot_open(s, x, y, rot)
    _leads(s, x, y, c)
    if kind == "no":
        _ln(s, x, y + 6, x - 6.5, y - 7, c, SYM_W)
        my, mx = y - 0.5, x - 3.25
    else:
        _ln(s, x, y - 6, x + 7, y - 6, c, WIRE_W)
        _ln(s, x, y + 6, x + 7.6, y - 7.6, c, SYM_W)
        my, mx = y - 0.8, x + 3.8
    if main:
        _pa(s, "M %.2f %.2f A 2.3 2.3 0 0 1 %.2f %.2f" % (x, y - 10.6, x, y - 6.0),
            c, 1.0)
    lx = x - 16
    if link and mirror:
        _ln(s, lx, my - 1.2, mx, my - 1.2, c, 0.9)
        _ln(s, lx, my + 1.2, mx, my + 1.2, c, 0.9)
    elif link:
        _ln(s, lx, my, mx, my, c, 0.8, "2 1.6")
    _rot_close(s, rot)
    p = _two_terminal_ports([x], y, x, rot)
    if link:
        p["link"] = _rp((lx, my), x, y, rot)
    if kind == "no":
        x0, x1 = x - 7.0, x + (2.8 if main else 1.0)
    else:
        x0, x1 = x - 1.0, x + 8.2
    if link:
        x0 = lx
    return _finish_el(s, g, "contact", (x0, y - 15, x1, y + 15), x, y, rot, tag,
                      note, side, c, p, _term_items([x], y, _terms(terminals, 1)))


def iec_contact_no(s, x, y, tag=None, **kw):
    """Normally-open (make) contact."""
    return iec_contact(s, x, y, "no", tag, **kw)


def iec_contact_nc(s, x, y, tag=None, **kw):
    """Normally-closed (break) contact."""
    return iec_contact(s, x, y, "nc", tag, **kw)


def iec_contact_mirror(s, x, y, tag=None, kind="nc", **kw):
    """Force-guided / mirror contact: an NC auxiliary contact mechanically
    linked to the main contacts (the welded-contact monitor used for EDM)."""
    kw.setdefault("link", True)
    return iec_contact(s, x, y, kind, tag, mirror=True, **kw)


def iec_overload(s, x, y, tag=None, poles=3, pitch=14.0, terminals=None, rot=0,
                 note=None, side="right", colour=None, cls=None):
    """Thermal overload relay element (IEC 60617 07-15-21): one housing with
    the heater bend in each pole."""
    c, d = _ink(colour, cls)
    g = _gopen(s)
    xs = [x + i * pitch for i in range(poles)]
    _rot_open(s, x, y, rot)
    _re(s, x - 6, y - 8, xs[-1] - x + 12, 16, c, SYM_W, PAPER, d)
    for xi in xs:
        _ln(s, xi, y - 15, xi, y - 8, c, WIRE_W)
        _ln(s, xi, y + 8, xi, y + 15, c, WIRE_W)
        _pl(s, [(xi, y - 8), (xi, y - 3.5), (xi + 4, y - 3.5), (xi + 4, y + 3.5),
                (xi, y + 3.5), (xi, y + 8)], c, 1.1)
    _rot_close(s, rot)
    terms = _terms(terminals, poles)
    return _finish_el(s, g, "overload", (x - 6, y - 15, xs[-1] + 6, y + 15), x, y,
                      rot, tag, note, side, c, _two_terminal_ports(xs, y, x, rot),
                      _term_items(xs, y, terms))


def iec_motor(s, x, y, tag=None, phases=3, dc=False, r=14.0, note=None,
              side="right", colour=None, cls=None):
    """Motor: M in a circle with the supply under it ("3~", "1~" or "=" for
    DC).  Ports n (supply), s, e, w."""
    c, d = _ink(colour, cls)
    g = _gopen(s)
    _ci(s, x, y, r, c, 1.4, PAPER, d)
    _tx(s, x, y + 0.6, "M", 10.5, c, "middle", "600")
    _tx(s, x, y + 10.2, "=" if dc else "%d~" % phases, 7.0, c, "middle", "600")
    box = (x - r, y - r, x + r, y + r)
    p = _compass(box)
    _labels(s, box, tag, None, note, side, c)
    _tag(s, tag)
    _gclose(s, g, "motor %s" % (tag or ""), box)
    return p


def _glyph(s, cx, cy, kind, c, k=1.0):
    """AC / DC marks drawn as paths so they read the same in any font."""
    if kind == "~":
        _pa(s, "M %.2f %.2f q %.2f %.2f %.2f 0 t %.2f 0"
            % (cx - 5 * k, cy, 2.5 * k, -3.6 * k, 5 * k, 5 * k), c, 1.1)
    elif kind == "=":
        _ln(s, cx - 4.5 * k, cy - 1.6 * k, cx + 4.5 * k, cy - 1.6 * k, c, 1.1)
        _ln(s, cx - 4.5 * k, cy + 1.6 * k, cx + 4.5 * k, cy + 1.6 * k, c, 1.1)
    else:
        _tx(s, cx, cy + 3.0 * k, kind, 8.4 * k, c, "middle", "600")


def _converter(s, x, y, w, h, a, b, c, d):
    x0, y0 = x - w / 2.0, y - h / 2.0
    _re(s, x0, y0, w, h, c, 1.4, PAPER, d)
    _ln(s, x0, y0 + h, x0 + w, y0, c, 0.9)
    k = min(w, h) / 34.0
    _glyph(s, x0 + w * 0.28, y0 + h * 0.28, a, c, k)
    _glyph(s, x0 + w * 0.72, y0 + h * 0.74, b, c, k)
    return (x0, y0, x0 + w, y0 + h)


def iec_vfd(s, x, y, tag=None, w=34.0, h=34.0, inp="~", out="~", note=None,
            side="right", colour=None, cls=None):
    """Frequency converter (VFD / servo drive): square with diagonal, input
    form upper-left, output lower-right.  Ports n (line in), s (motor out)."""
    c, d = _ink(colour, cls)
    g = _gopen(s)
    box = _converter(s, x, y, w, h, inp, out, c, d)
    p = _compass(box)
    _labels(s, box, tag, None, note, side, c)
    _tag(s, tag)
    _gclose(s, g, "vfd %s" % (tag or ""), box)
    return p


def iec_dc_psu(s, x, y, tag=None, w=34.0, h=34.0, note=None, side="right",
               colour=None, cls=None):
    """DC power supply (AC/DC converter): square with diagonal, ~ in and =
    out.  Put the output voltage in note, e.g. "24 V DC"."""
    c, d = _ink(colour, cls)
    g = _gopen(s)
    box = _converter(s, x, y, w, h, "~", "=", c, d)
    p = _compass(box)
    _labels(s, box, tag, None, note, side, c)
    _tag(s, tag)
    _gclose(s, g, "psu %s" % (tag or ""), box)
    return p


def iec_transformer(s, x, y, tag=None, r=8.0, rot=0, note=None, side="right",
                    colour=None, cls=None):
    """Two-winding transformer (IEC 60617 06-09-01, form 1): two overlapping
    circles.  Ports top (primary), bottom (secondary)."""
    c, d = _ink(colour, cls)
    g = _gopen(s)
    _rot_open(s, x, y, rot)
    off = 0.62 * r
    for cy in (y - off, y + off):
        s.add('<circle cx="%.2f" cy="%.2f" r="%.2f" fill="#ffffff"/>' % (x, cy, r))
    for cy in (y - off, y + off):
        _ci(s, x, cy, r, c, SYM_W, "none", d)
    _ln(s, x, y - off - r - 9, x, y - off - r, c, WIRE_W)
    _ln(s, x, y + off + r, x, y + off + r + 9, c, WIRE_W)
    _rot_close(s, rot)
    half = off + r + 9
    p = {"top": _rp((x, y - half), x, y, rot), "bottom": _rp((x, y + half), x, y, rot)}
    return _finish_el(s, g, "transformer", (x - r, y - half, x + r, y + half), x, y,
                      rot, tag, note, side, c, p)


def iec_ups(s, x, y, tag=None, w=46.0, h=34.0, note=None, side="right",
            colour=None, cls=None):
    """Uninterruptible power supply: box with UPS and a battery cell.
    Ports n (in), s (out), e, w."""
    c, d = _ink(colour, cls)
    g = _gopen(s)
    x0, y0 = x - w / 2.0, y - h / 2.0
    _re(s, x0, y0, w, h, c, 1.4, PAPER, d)
    _tx(s, x, y0 + 12, "UPS", 7.6, c, "middle", "650")
    _ln(s, x - 8, y + 3, x + 8, y + 3, c, 1.3)                 # battery cell
    _ln(s, x - 4, y + 7.5, x + 4, y + 7.5, c, 2.4)
    _ln(s, x, y + 7.5, x, y + 11, c, 0.9)
    _ln(s, x, y - 0.5, x, y + 3, c, 0.9)
    _tx(s, x + 11, y + 4.6, "+", 6.4, INK3, "middle")
    box = (x0, y0, x0 + w, y0 + h)
    p = _compass(box)
    _labels(s, box, tag, None, note, side, c)
    _tag(s, tag)
    _gclose(s, g, "ups %s" % (tag or ""), box)
    return p


def iec_terminal(s, x, y, label=None, side="right", r=2.6, colour=None, cls=None):
    """Terminal (IEC 60617 03-02-02): small open circle with its number."""
    c, d = _ink(colour, cls)
    g = _gopen(s)
    _ci(s, x, y, r, c, 1.0, PAPER)
    if label:
        if side == "right":
            _tx(s, x + r + 2.5, y + 2.3, label, PIN_SIZE, INK2, "start")
        elif side == "left":
            _tx(s, x - r - 2.5, y + 2.3, label, PIN_SIZE, INK2, "end")
        elif side == "above":
            _tx(s, x, y - r - 2.5, label, PIN_SIZE, INK2, "middle")
        else:
            _tx(s, x, y + r + 7.5, label, PIN_SIZE, INK2, "middle")
    box = (x - r, y - r, x + r, y + r)
    _gclose(s, g, "terminal %s" % (label or ""), box)
    return {"c": (x, y), "box": box}


def iec_pe(s, x, y, circled=True, label="PE", colour=None, cls=None):
    """Earth from a connection point (x, y) above it; circled=True is the
    protective-earth symbol (IEC 60417-5019).  Ports top."""
    c, d = _ink(colour, cls)
    g = _gopen(s)
    if circled:
        _ci(s, x, y + 12, 9.0, c, 1.1, PAPER)
    _ln(s, x, y, x, y + 8.5, c, WIRE_W)
    _ln(s, x - 6, y + 8.5, x + 6, y + 8.5, c, 1.3)
    _ln(s, x - 3.8, y + 11.8, x + 3.8, y + 11.8, c, 1.3)
    _ln(s, x - 1.6, y + 15.1, x + 1.6, y + 15.1, c, 1.3)
    box = (x - 9, y, x + 9, y + 21)
    if label:
        _tx(s, x + 12, y + 14.5, label, PIN_SIZE, INK2, "start", "600")
    _gclose(s, g, "pe", box)
    return {"top": (x, y), "box": box}


def _nc_channels(s, xs, y, c):
    for xi in xs:
        _leads(s, xi, y, c)
        _ln(s, xi, y - 6, xi + 7, y - 6, c, WIRE_W)
        _ln(s, xi, y + 6, xi + 7.6, y - 7.6, c, SYM_W)


def _positive_opening(s, cx, cy, c):
    """IEC 60947-5-1 Annex K positive-opening mark on an actuator link."""
    _ci(s, cx, cy, 3.4, c, 0.9, PAPER)
    s.add('<polygon points="%.2f,%.2f %.2f,%.2f %.2f,%.2f" fill="%s"/>'
          % (cx + 2.2, cy, cx - 1.4, cy - 2.0, cx - 1.4, cy + 2.0, c))


def iec_estop(s, x, y, tag=None, channels=2, pitch=22.0, terminals=None, rot=0,
              note=None, side="right", colour=None, cls=None):
    """Emergency-stop pushbutton: mushroom-head actuator, positive-opening
    mark, and `channels` NC contacts on one dashed link.  terminals per
    channel, e.g. (("11", "12"), ("21", "22")).  Ports t1/b1, t2/b2 ..."""
    c, d = _ink(colour, cls)
    g = _gopen(s)
    xs = [x + i * pitch for i in range(channels)]
    my = y - 0.8
    _rot_open(s, x, y, rot)
    _nc_channels(s, xs, y, c)
    _ln(s, x - 17, my, xs[-1] + 3.8, my, c, 0.8, "2 1.6")
    _pa(s, "M %.2f %.2f A 6.2 6.2 0 0 0 %.2f %.2f Z"
        % (x - 17, my - 6.2, x - 17, my + 6.2), c, SYM_W, PAPER, d)
    _positive_opening(s, x - 8.0, my, c)
    _rot_close(s, rot)
    terms = _terms(terminals, channels)
    return _finish_el(s, g, "estop", (x - 23.4, y - 15, xs[-1] + 8, y + 15), x, y,
                      rot, tag, note, side, c, _two_terminal_ports(xs, y, x, rot),
                      _term_items(xs, y, terms))


def iec_safety_switch(s, x, y, tag=None, actuator="coded", channels=2, pitch=22.0,
                      terminals=None, rot=0, note=None, side="right", colour=None,
                      cls=None):
    """Guard / door safety switch with NC contacts on one link.
    actuator: coded - non-contact coded (RFID / magnetic) sensor, drawn with
              the proximity diamond and labelled "coded";
              tongue - separate-actuator (tongue) switch with the
              positive-opening mark."""
    if actuator not in ("coded", "tongue"):
        raise ValueError("actuator %r" % actuator)
    c, d = _ink(colour, cls)
    g = _gopen(s)
    xs = [x + i * pitch for i in range(channels)]
    my = y - 0.8
    _rot_open(s, x, y, rot)
    _nc_channels(s, xs, y, c)
    _ln(s, x - 17, my, xs[-1] + 3.8, my, c, 0.8, "2 1.6")
    if actuator == "coded":
        _pg(s, [(x - 23, my), (x - 17.5, my - 5.5), (x - 12, my), (x - 17.5, my + 5.5)],
            c, SYM_W, PAPER, d)
        _re(s, x - 19.5, my - 2.0, 4.0, 4.0, c, 0.0, c)
    else:
        _pg(s, [(x - 24, my - 5), (x - 24, my + 5), (x - 16, my)], c, SYM_W, PAPER, d)
        _positive_opening(s, x - 8.0, my, c)
    _rot_close(s, rot)
    terms = _terms(terminals, channels)
    if note is None and actuator == "coded":
        note = "coded"
    return _finish_el(s, g, "safety switch", (x - 24, y - 15, xs[-1] + 8, y + 15), x,
                      y, rot, tag, note, side, c, _two_terminal_ports(xs, y, x, rot),
                      _term_items(xs, y, terms))


def _pin(s, px, py, side, label, c, lc=None, stub=12.0):
    """A block terminal: stub out of the box edge with an open terminal circle
    and its label beside the stub.  Returns the outer connection point."""
    dx, dy = _DIRS[side]
    ex, ey = px + dx * stub, py + dy * stub
    _ln(s, px, py, ex, ey, c, WIRE_W)
    _ci(s, ex, ey, 2.2, c, 1.0, PAPER)
    lc = lc or INK2
    if side == "w":
        _tx(s, px - 4.0, py - 3.0, label, PIN_SIZE, lc, "end")
    elif side == "e":
        _tx(s, px + 4.0, py - 3.0, label, PIN_SIZE, lc, "start")
    elif side == "n":
        _tx(s, px + 4.0, py - 6.0, label, PIN_SIZE, lc, "start")
    else:
        _tx(s, px + 4.0, py + 10.0, label, PIN_SIZE, lc, "start")
    return (ex + dx * 2.2, ey + dy * 2.2)


def iec_safety_relay(s, x, y, tag, w=150.0, inputs=(("S11", "S12"), ("S21", "S22")),
                     reset=("S33", "S34"), outputs=(("13", "14"), ("23", "24")),
                     aux=(("41", "42"),), power=("A1", "A2"), lines=(),
                     colour=None, cls=None, fill=FILL):
    """Safety relay block, box top-left at (x, y).  Input channels on the
    left are numbered CH1, CH2 ...; the reset loop sits under them.  Safety
    outputs on the right are drawn as NO contacts between their terminal
    pairs, auxiliary (signalling) outputs as NC.  A1 on top, A2 underneath.
    Returns a dict terminal label -> outer connection point, plus box."""
    c, d = _ink(colour, cls)
    g = _gopen(s)
    pitch, gap = 14.0, 10.0
    head = 22.0 + LINE_PITCH * len(lines)
    left = [("CH%d" % (i + 1), pr) for i, pr in enumerate(inputs)]
    if reset:
        left.append(("RESET", reset))
    right = [("no", pr) for pr in outputs] + [("nc", pr) for pr in aux]

    def span(groups):
        n = len(groups)
        return n * pitch * 2 - pitch + max(n - 1, 0) * gap if n else 0
    body = max(span(left), span(right))
    h = head + body + 20.0
    _re(s, x, y, w, h, c, 1.4, fill, d, rx=2)
    _tx(s, x + 9, y + 15, tag, TITLE_SIZE, c, "start", "650")
    for i, ln in enumerate(lines):
        _tx(s, x + 9, y + 28 + i * LINE_PITCH, ln, LINE_SIZE, INK2, "start")
    p = {}
    yy = y + head + 12.0
    for name, (ta, tb) in left:
        ya, yb = yy, yy + pitch
        p[ta] = _pin(s, x, ya, "w", ta, c)
        p[tb] = _pin(s, x, yb, "w", tb, c)
        _pl(s, [(x + 5, ya + 1), (x + 8, ya + 1), (x + 8, yb - 1), (x + 5, yb - 1)],
            INK3, 0.8)
        _tx(s, x + 13, (ya + yb) / 2.0 + 2.4, name, 6.8, INK2, "start", "600")
        yy = yb + pitch + gap
    yy = y + head + 12.0
    xc = x + w - 22.0
    for kind, (ta, tb) in right:
        ya, yb = yy, yy + pitch
        p[ta] = _pin(s, x + w, ya, "e", ta, c)
        p[tb] = _pin(s, x + w, yb, "e", tb, c)
        _ln(s, x + w, ya, xc, ya, c, 0.9)
        _ln(s, x + w, yb, xc, yb, c, 0.9)
        _ln(s, xc, ya, xc, ya + 3.0, c, 0.9)
        _ln(s, xc, yb, xc, yb - 3.0, c, 0.9)
        if kind == "no":
            _ln(s, xc, yb - 3.0, xc - 4.6, ya + 2.0, c, 1.1)
        else:
            _ln(s, xc, ya + 3.0, xc + 5.0, ya + 3.0, c, 0.9)
            _ln(s, xc, yb - 3.0, xc + 5.4, ya + 1.6, c, 1.1)
        _tx(s, xc - 8, (ya + yb) / 2.0 + 2.4, "%s-%s" % (ta, tb), 6.4, INK3, "end")
        yy = yb + pitch + gap
    if power:
        p[power[0]] = _pin(s, x + w - 46, y, "n", power[0], c, stub=10.0)
        p[power[1]] = _pin(s, x + w - 46, y + h, "s", power[1], c, stub=10.0)
    box = (x, y, x + w, y + h)
    p["box"] = box
    _tag(s, tag)
    _gclose(s, g, "safety relay %s" % tag, box)
    return p


def iec_drive_sto(s, x, y, tag, w=120.0, h=None, lines=(), sto=("STO1", "STO2"),
                  sto_common="STO0V", line_in="L1 L2 L3", motor_out="U V W",
                  ecat=True, colour=None, cls=None, fill=FILL):
    """Drive block (box top-left at (x, y)) with its Safe Torque Off inputs
    on the left in safety red, line in on top, motor out underneath and,
    with ecat=True, EtherCAT IN / OUT on the right.  Returns terminal label
    -> point (STO names, "in", "out", "ecat_in", "ecat_out"), plus box."""
    c, d = _ink(colour, cls)
    g = _gopen(s)
    pins = list(sto) + ([sto_common] if sto_common else [])
    pitch = 14.0
    if h is None:
        h = max(20.0 + LINE_PITCH * len(lines) + 20.0 + pitch * (len(pins) - 1) + 10.0,
                66.0 if ecat else 0.0)
    _re(s, x, y, w, h, c, 1.4, fill, d, rx=2)
    _converter(s, x + w - 16, y + 15, 18, 18, "~", "~", c, None)
    _tx(s, x + 9, y + 15, tag, TITLE_SIZE, c, "start", "650")
    for i, ln in enumerate(lines):
        _tx(s, x + 9, y + 28 + i * LINE_PITCH, ln, LINE_SIZE, INK2, "start")
    p = {}
    y0 = y + h - 10.0 - pitch * (len(pins) - 1)
    for i, t in enumerate(pins):
        p[t] = _pin(s, x, y0 + i * pitch, "w", t, SAFETY_COLOUR, SAFETY_COLOUR)
    _tx(s, x + 6, y0 + 2.4, "STO", 6.6, SAFETY_COLOUR, "start", "650")
    p["in"] = _pin(s, x + w / 2.0, y, "n", line_in, c, stub=10.0)
    p["out"] = _pin(s, x + w / 2.0, y + h, "s", motor_out, c, stub=10.0)
    if ecat:
        for i, (nm, lab) in enumerate((("ecat_in", "IN"), ("ecat_out", "OUT"))):
            py = y + h - 30.0 + i * 14.0
            _re(s, x + w - 4.0, py - 3.5, 8.0, 7.0, BUS_COLOUR, 1.1, PAPER)
            _tx(s, x + w - 8.0, py + 2.4, lab, 6.2, BUS_COLOUR, "end", "600")
            p[nm] = (x + w + 4.0, py)
    box = (x, y, x + w, y + h)
    p["box"] = box
    _tag(s, tag)
    _gclose(s, g, "drive %s" % tag, box)
    return p


# ---------------------------------------------------------------------------
# Controls network blocks
# ---------------------------------------------------------------------------
def _block(s, x, y, w, h, tag, lines, c, d, fill, sub=None):
    _re(s, x, y, w, h, c, 1.4, fill, d, rx=2)
    _tx(s, x + 9, y + 15, tag, TITLE_SIZE, c, "start", "650")
    if sub:
        _tx(s, x + w - 7, y + 14, sub, 6.6, INK3, "end", "600")
    for i, ln in enumerate(lines):
        _tx(s, x + 9, y + 28 + i * LINE_PITCH, ln, LINE_SIZE, INK2, "start")


def _port_tab(s, px, py, side, label, c):
    """Small port tab straddling a block edge, label inside the block.
    Returns the outer connection point."""
    _re(s, px - 5.0, py - 3.5, 10.0, 7.0, c, 1.1, PAPER)
    if side == "s":
        _tx(s, px, py - 6.0, label, 6.2, c, "middle", "600")
        return (px, py + 3.5)
    if side == "n":
        _tx(s, px, py + 12.0, label, 6.2, c, "middle", "600")
        return (px, py - 3.5)
    if side == "w":
        _tx(s, px + 8.0, py + 2.3, label, 6.2, c, "start", "600")
        return (px - 5.0, py)
    _tx(s, px - 8.0, py + 2.3, label, 6.2, c, "end", "600")
    return (px + 5.0, py)


def net_controller(s, x, y, w, h, tag, lines=(), ports=("X1", "X2"),
                   port_side="s", port_colours=None, sub=None, colour=None,
                   cls=None, fill=FILL):
    """Controller block (box top-left (x, y)) with named port tabs spread
    along one edge.  port_colours: optional list, e.g. [BUS_COLOUR,
    NET_COLOUR].  Returns port name -> outer point, plus compass and box."""
    c, d = _ink(colour, cls)
    g = _gopen(s)
    _block(s, x, y, w, h, tag, lines, c, d, fill, sub)
    box = (x, y, x + w, y + h)
    p = _compass(box)
    n = len(ports)
    for i, nm in enumerate(ports):
        pc = port_colours[i] if port_colours else c
        frac = (i + 1.0) / (n + 1.0)
        bp = box_port(box, port_side, frac)
        p[nm] = _port_tab(s, bp[0], bp[1], port_side, nm, pc)
    _tag(s, tag)
    _gclose(s, g, "controller %s" % tag, box)
    return p


def net_ecat_slave(s, x, y, w, h, tag, lines=(), kind="slave", colour=None,
                   cls=None, fill=FILL, bus_colour=BUS_COLOUR):
    """EtherCAT slave or coupler block (box top-left (x, y)): IN port on the
    left edge, OUT on the right, kind printed top-right.  Ports in, out."""
    c, d = _ink(colour, cls)
    g = _gopen(s)
    _block(s, x, y, w, h, tag, lines, c, d, fill,
           "EtherCAT coupler" if kind == "coupler" else "EtherCAT")
    box = (x, y, x + w, y + h)
    p = _compass(box)
    py = y + h - 10.0 if h >= 34 else y + h / 2.0
    p["in"] = _port_tab(s, x, py, "w", "IN", bus_colour)
    p["out"] = _port_tab(s, x + w, py, "e", "OUT", bus_colour)
    _tag(s, tag)
    _gclose(s, g, "ecat %s" % tag, box)
    return p


def net_switch(s, x, y, tag, nports=5, w=None, h=34.0, colour=None, cls=None,
               fill=FILL):
    """Network switch (box top-left (x, y)): exchange arrows, tag, and
    numbered port tabs along the bottom edge.  Ports p1..pn, n, e, w."""
    c, d = _ink(colour, cls)
    g = _gopen(s)
    if w is None:
        w = max(70.0, 16.0 * nports + 20.0)
    _re(s, x, y, w, h, c, 1.4, fill, d, rx=2)
    ax = x + 8.0
    _ln(s, ax, y + 7, ax + 14, y + 7, c, 1.0)
    arrowhead(s, (ax + 16, y + 7), (ax, y + 7), 4.0, c)
    _ln(s, ax + 2, y + 13, ax + 16, y + 13, c, 1.0)
    arrowhead(s, (ax, y + 13), (ax + 16, y + 13), 4.0, c)
    _tx(s, ax + 22, y + 13.5, tag, TITLE_SIZE, c, "start", "650")
    box = (x, y, x + w, y + h)
    p = _compass(box)
    for i in range(nports):
        frac = (i + 1.0) / (nports + 1.0)
        bp = box_port(box, "s", frac)
        _re(s, bp[0] - 4.0, bp[1] - 3.5, 8.0, 7.0, c, 1.0, PAPER)
        _tx(s, bp[0], bp[1] - 6.0, str(i + 1), 6.0, INK3, "middle")
        p["p%d" % (i + 1)] = (bp[0], bp[1] + 3.5)
    _tag(s, tag)
    _gclose(s, g, "switch %s" % tag, box)
    return p


def net_pc(s, x, y, tag, lines=(), kind="pc", colour=None, cls=None):
    """PC (monitor on a stand) or HMI (panel with bezel) centred on (x, y),
    tag and lines underneath.  Ports n, s, e, w."""
    c, d = _ink(colour, cls)
    g = _gopen(s)
    if kind == "hmi":
        _re(s, x - 21, y - 15, 42, 30, c, 1.4, PAPER, d, rx=3)
        _re(s, x - 16, y - 11, 32, 18, c, 0.8, FILL, rx=1)
        for i in range(3):
            _ci(s, x - 6 + 6 * i, y + 11, 1.4, c, 0.8, PAPER)
        box = (x - 21, y - 15, x + 21, y + 15)
    else:
        _re(s, x - 20, y - 15, 40, 26, c, 1.4, PAPER, d, rx=2)
        _re(s, x - 16, y - 11.5, 32, 19, c, 0.8, FILL, rx=1)
        _ln(s, x, y + 11, x, y + 16, c, 1.4)
        _ln(s, x - 9, y + 16.5, x + 9, y + 16.5, c, 1.8)
        box = (x - 20, y - 15, x + 20, y + 17.5)
    p = _compass(box)
    _labels(s, box, tag, None, list(lines) or None, "below", c)
    _tag(s, tag)
    _gclose(s, g, "%s %s" % (kind, tag), box)
    return p


def net_cable(s, pts, label=None, colour=INK2, w=WIRE_W, dash=None, arrow="end",
              size=6.0, label_at=None, label_size=7.0, cls=None):
    """Cable / signal run through page points with arrowhead(s) and a backed
    label on its longest run (or at label_at = fraction of its length).
    label may be a string or a list of lines.  Returns the point list."""
    c, d = _ink(colour, cls, INK2)
    d = dash if dash is not None else d
    g = _gopen(s)
    pts = route(s, pts, c, w, d, arrow, size)
    if label:
        if label_at is None:
            at, seg = _longest_mid(pts)
        else:
            at, seg = _path_point(pts, label_at)
        _line_label(s, at, seg, label, label_size, c)
    _gclose(s, g)
    return pts


def net_bus(s, x1, x2, y, label=None, drops=(), drop_len=18.0, side="below",
            colour=BUS_COLOUR, w=2.4, dash=None, label_size=7.4):
    """Horizontal bus line from x1 to x2 at y, with junction dots and drop
    ties at each x in drops (downward for side="below", up for "above").
    The label sits at the left end on the side away from the drops.
    Returns the list of drop end points."""
    g = _gopen(s)
    _ln(s, x1, y, x2, y, colour, w, dash)
    sgn = 1 if side == "below" else -1
    ends = []
    for dx in drops:
        _ln(s, dx, y, dx, y + sgn * drop_len, colour, max(w * 0.7, 1.2), dash)
        _dot(s, dx, y, w + 0.9, colour)
        ends.append((dx, y + sgn * drop_len))
    if label:
        _tx(s, x1 + 2, y - 5.0 if sgn > 0 else y + 11.0, label, label_size, colour,
            "start", "650")
    _gseg(s, [(x1, y), (x2, y)])
    for e in ends:
        _gseg(s, [(e[0], y), e])
    _gclose(s, g)
    return ends


# ---------------------------------------------------------------------------
# State machine
# ---------------------------------------------------------------------------
def sm_state(s, x, y, w, h=None, title="", lines=(), code=None, active=False,
             colour=None, cls=None, fill=FILL, rx=8.0):
    """State node: rounded box top-left (x, y), title centred, sub-lines
    under it, optional state code in a tab above the top-left corner, and a
    double border for active=True (e.g. the safe state).  h defaults to fit.
    Ports n/s/e/w/c + box; use box_port(p["box"], side, frac) to spread."""
    c, d = _ink(colour, cls)
    g = _gopen(s)
    if h is None:
        h = 26.0 + LINE_PITCH * len(lines)
    _re(s, x, y, w, h, c, 1.4, fill, d, rx=rx)
    if active:
        _re(s, x + 2.6, y + 2.6, w - 5.2, h - 5.2, c, 0.8, "none", d,
            rx=max(rx - 2.6, 1))
    cx = x + w / 2.0
    _tx(s, cx, y + 16.5, title, TITLE_SIZE, c, "middle", "650")
    for i, ln in enumerate(lines):
        _tx(s, cx, y + 29.5 + i * LINE_PITCH, ln, LINE_SIZE, INK2)
    if code:
        _tx(s, x + 3, y - 3.5, code, 6.8, INK3, "start", "650")
    box = (x, y, x + w, y + h)
    _gclose(s, g, "state %s" % (code or title), box)
    return _compass(box)


def sm_transition(s, p1, p2, label=None, mode="straight", start=None, end=None,
                  mid=None, via=None, colour=INK2, w=1.1, dash=None, size=6.0,
                  label_at=None, label_size=7.0, arrow="end", cls=None, stub=10.0):
    """Transition arrow from p1 to p2.  mode: straight | auto | hv | vh | hvh
    | vhv (orthogonal, see ortho_points; start / end name the box sides), or
    pass via = [waypoints].  label (string or list of lines: guard, action)
    is backed in white on the longest run, or at label_at (fraction of the
    path length) when given.  Returns the points."""
    c, d = _ink(colour, cls, INK2)
    d = dash if dash is not None else d
    g = _gopen(s)
    if via:
        pts = [p1] + list(via) + [p2]
    elif mode == "straight":
        pts = [p1, p2]
    else:
        pts = ortho_points(p1, p2, start, end, mode, mid, stub)
    pts = route(s, pts, c, w, d, arrow, size)
    if label:
        if label_at is None:
            at, seg = _longest_mid(pts)
        else:
            at, seg = _path_point(pts, label_at)
        _line_label(s, at, seg, label, label_size, c)
    _gclose(s, g)
    return pts


def sm_initial(s, x, y, r=5.0, to=None, colour=INK, **kw):
    """Initial-state marker (filled dot); with to=(x, y) it also draws the
    arrow into the first state (keywords go to connector).  Returns ports."""
    g = _gopen(s)
    _dot(s, x, y, r, colour)
    if to is not None:
        dx, dy = to[0] - x, to[1] - y
        if abs(dx) < 0.5 or abs(dy) < 0.5:
            st = _towards((x, y), to, r)
            route(s, [st, to], colour, arrow="end")
        else:
            connector(s, (x, y), to, colour=colour, **kw)
    box = (x - r, y - r, x + r, y + r)
    _gclose(s, g, "initial", box)
    return _compass(box)


def sm_terminal(s, x, y, r=7.0, colour=INK):
    """Final-state marker: ring with a filled centre."""
    g = _gopen(s)
    _ci(s, x, y, r, colour, 1.3, PAPER)
    _dot(s, x, y, r - 3.0, colour)
    box = (x - r, y - r, x + r, y + r)
    _gclose(s, g, "terminal", box)
    return _compass(box)


# ---------------------------------------------------------------------------
# Layout checking
# ---------------------------------------------------------------------------
def _ov(a, b, tol):
    return (min(a[2], b[2]) - max(a[0], b[0]) > tol and
            min(a[3], b[3]) - max(a[1], b[1]) > tol)


def _same(g1, g2):
    return g1 is not None and g1 == g2


def _seg_hits_box(p1, p2, b, tol):
    """Liang-Barsky: does segment p1-p2 pass through box b shrunk by tol?"""
    x0, y0, x1, y1 = b[0] + tol, b[1] + tol, b[2] - tol, b[3] - tol
    if x0 >= x1 or y0 >= y1:
        return False
    dx, dy = p2[0] - p1[0], p2[1] - p1[1]
    t0, t1 = 0.0, 1.0
    for p, q in ((-dx, p1[0] - x0), (dx, x1 - p1[0]), (-dy, p1[1] - y0),
                 (dy, y1 - p1[1])):
        if abs(p) < 1e-12:
            if q < 0:
                return False
        else:
            t = q / p
            if p < 0:
                t0 = max(t0, t)
            else:
                t1 = min(t1, t)
            if t0 > t1:
                return False
    return True


def text_boxes(s, title_block=True):
    """The recorded text boxes (TextBox: text, box, gid, size), plus the
    sheet notes the title block will print, when title_block is True."""
    if s.textlog is None:
        raise ValueError("layout tracking is off for this sheet - call "
                         "track_layout(sheet) right after creating it")
    out = list(s.textlog)
    if title_block:
        n = len(s.notes)
        for i, (t, _) in enumerate(s.notes):
            py = s.h - 108 - (n - 1 - i) * 11.5
            w = _tw(t, 8.4)
            out.append(TextBox(t, (24, py - TEXT_ASCENT * 8.4, 24 + w,
                                   py - TEXT_ASCENT * 8.4 + TEXT_H_FACTOR * 8.4),
                               "title", 8.4))
    return out


def layout_issues(s, symbols=True, lines=False, title_block=True, page=True,
                  tol=0.5):
    """Find illegible spots on a tracked sheet.  Returns a list of
    LayoutIssue(kind, a, b, box_a, box_b), kind one of:
      text-text    two text boxes overlap
      text-symbol  a text box overlaps the body of another symbol, a
                   keep-out, or (title_block=True) the title-block band
      text-line    a connector / bus segment from another group crosses a
                   text box (only with lines=True)
      off-sheet    a text box crosses the sheet border (page=True)
    A symbol's own labels are never reported against that symbol.  Boxes
    are estimates (TEXT_W_FACTOR, TEXT_H_FACTOR); tol is the overlap in px
    ignored on each axis."""
    texts = text_boxes(s, title_block)
    syms = list(s.symlog)
    if title_block:
        syms.append(SymBox("title block", (10, s.h - 92, s.w - 10, s.h - 10), "title"))
    issues = []
    order = sorted(range(len(texts)), key=lambda i: texts[i].box[0])
    active = []
    for i in order:
        bi = texts[i].box
        active = [j for j in active if texts[j].box[2] > bi[0] + tol]
        for j in active:
            if _ov(bi, texts[j].box, tol):
                a, b = (j, i) if j < i else (i, j)
                issues.append(LayoutIssue("text-text", texts[a].text, texts[b].text,
                                          texts[a].box, texts[b].box))
        active.append(i)
    if symbols:
        for t in texts:
            for sb in syms:
                if not _same(t.gid, sb.gid) and _ov(t.box, sb.box, tol):
                    issues.append(LayoutIssue("text-symbol", t.text, sb.name,
                                              t.box, sb.box))
    if lines:
        own = {}
        for sb in s.symlog:
            if sb.gid is not None:
                own.setdefault(sb.gid, []).append(sb.box)
        for t in texts:
            # symbol bodies are white-filled: a label inside its own body is
            # masked from any line drawn before the symbol
            if any(b[0] <= t.box[0] and b[1] <= t.box[1] and b[2] >= t.box[2] and
                   b[3] >= t.box[3] for b in own.get(t.gid, ())):
                continue
            seen = set()
            for sg in s.seglog:
                if _same(t.gid, sg.gid) or (sg.gid is not None and sg.gid in seen):
                    continue
                if _seg_hits_box(sg.p1, sg.p2, t.box, tol):
                    if sg.gid is not None:
                        seen.add(sg.gid)
                    issues.append(LayoutIssue("text-line", t.text, "line",
                                              t.box, _norm(sg.p1 + sg.p2)))
    if page:
        for t in texts:
            b = t.box
            if b[0] < 10 or b[1] < 10 or b[2] > s.w - 10 or b[3] > s.h - 10:
                issues.append(LayoutIssue("off-sheet", t.text, "sheet border", b,
                                          (10, 10, s.w - 10, s.h - 10)))
    rank = {"off-sheet": 0, "text-text": 1, "text-symbol": 2, "text-line": 3}
    issues.sort(key=lambda it: (rank[it.kind], round(it.box_a[1], 1),
                                round(it.box_a[0], 1)))
    return issues


def layout_report(s, issues=None, limit=40, **kw):
    """Human-readable summary of layout_issues (computed if not given)."""
    if issues is None:
        issues = layout_issues(s, **kw)
    counts = {}
    for it in issues:
        counts[it.kind] = counts.get(it.kind, 0) + 1
    head = "sheet %s: %d layout issue(s)%s" % (
        s.number, len(issues),
        " (" + ", ".join("%d %s" % (v, k) for k, v in sorted(counts.items())) + ")"
        if issues else "")
    out = [head]
    for it in issues[:limit]:
        out.append("  %-11s %r  vs  %r  at (%.0f, %.0f)"
                   % (it.kind, it.a, it.b, it.box_a[0], it.box_a[1]))
    if len(issues) > limit:
        out.append("  ... %d more" % (len(issues) - limit))
    return "\n".join(out)


def assert_legible(s, allow=0, kinds=None, **kw):
    """Raise LayoutError when the sheet has more than `allow` issues of the
    given kinds (default all).  Returns the issue list otherwise."""
    issues = layout_issues(s, **kw)
    if kinds:
        issues = [it for it in issues if it.kind in kinds]
    if len(issues) > allow:
        raise LayoutError(layout_report(s, issues))
    return issues


def mark_issues(s, issues, colour="#e11d48"):
    """Debug overlay: outline every offending text box on the sheet.  This
    DOES change the sheet's output, so call it only on a review copy."""
    for it in issues:
        b = it.box_a
        s.add('<rect x="%.2f" y="%.2f" width="%.2f" height="%.2f" fill="%s" '
              'fill-opacity="0.12" stroke="%s" stroke-width="0.8"/>'
              % (b[0], b[1], b[2] - b[0], b[3] - b[1], colour, colour))
