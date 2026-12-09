"""Writes tests/fixtures/demo-*.csv: a made-up machine's points list, locations and retired names.

It holds no product's data. Its rows are built to reach every rule the tests hold the pack to: each
point type, each cable class, safety-string inputs, stated and unstated runs, and log, linear,
state, trip and pulse ranges. Run it after changing it; the fixtures are committed.

    python3 tests/make_fixtures.py
"""
import csv
import os

HERE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures")

AREAS = ["1 supply", "2 process", "3 chamber", "4 controls", "5 safety"]
# (prefix, type, signal, range, units)
KINDS = [
    ("FY", "AI", "from CTRL-801, computed", "0-100", "%"),
    ("TE", "AI", "3-wire RTD, PT100", "0-200", "degC"),
    ("WT", "AI", "6-wire strain bridge", "0-50", "kg"),
    ("TT", "AI", "type-K TC", "0-1200", "degC"),
    ("TT", "AI", "RTD with 4-20 mA transmitter", "0-150", "degC"),
    ("TE", "AI", "PT1000 element", "-20 to +80", "degC"),
    ("VT", "AI", "IEPE accelerometer", "0-50", "g"),
    ("PT", "AI", "4-20 mA, 16-bit", "0-3000", "psig"),
    ("PT", "AI", "log-linear 0-10 V", "1e-4 to 1000", "Torr"),
    ("PDT", "AI", "0-10 V, 16-bit", "-100 to +100", "Torr"),
    ("FV", "AO", "0-10 V setpoint", "0-100", "%"),
    ("SC", "AO", "4-20 mA speed reference", "0-60", "Hz"),
    ("ZS", "DI", "force-guided mirror contact of K-1", "open / closed", "-"),
    ("ZS", "DI", "2 x 24 VDC status", "open / closed", "-"),
    ("ST", "DI", "pulse input, high-speed counter", "pulse 0-2 kHz", "Hz"),
    ("ZT", "DI", "PSO window from the motion controller", "-", "-"),
    ("ZS", "DI", "PNP proximity", "on / off", "-"),
    ("PSL", "DI", "dry contact NC", "trip 5 psig", "psig"),
    ("HS", "DI", "momentary 24 VDC", "pressed / released", "-"),
    ("XV", "DO", "motor valve open/close", "open / closed", "-"),
    ("TY", "DO", "TTL fast output", "-", "-"),
    ("XV", "DO", "solenoid 24 VDC", "open / closed", "-"),
    ("KY", "DO", "relay coil", "on / off", "-"),
]
SAFETY = [
    "2 NC to SR-911; 2 x 24 VDC status to controller",
    "dry contact to SR-911 + aux to controller",
]
OTHERS = [("MFC", "serial", "fieldbus device", "0-20", "SLPM"),
          ("AX", "axis", "motion bus axis", "-", "-"),
          ("CAM", "pc", "camera on the supervisory PC", "-", "-"),
          ("FQ", "calc", "totaliser in the controller", "0-1e6", "SL")]
UNITS = ["cabinet", "process head", "panel", "skid"]
ELECTRICAL = ["run 5.8 m to CAB-1", "run >= 7.8 m to CAB-1", "run about 3 m to CAB-1", "", "local"]


def main():
    points, locs, n = [], [], 100
    for i, area in enumerate(AREAS):
        for j, (pre, typ, sig, rng, units) in enumerate(KINDS):
            n += 1
            tag = "%s-%d" % (pre, n)
            points.append([tag, "demo point %d" % n, area, typ, sig, rng, units, "loss -> alarm", "demo spec"])
            locs.append([tag, UNITS[(i + j) % len(UNITS)], "J-%d" % (j % 3), ELECTRICAL[(i + j) % len(ELECTRICAL)]])
        for sig in SAFETY:
            n += 1
            tag = "XS-%d" % n
            points.append([tag, "demo safety input", area, "DI", sig, "open / closed", "-", "de-energised", "demo"])
            locs.append([tag, UNITS[n % len(UNITS)], "J-1; J-2", ELECTRICAL[n % len(ELECTRICAL)]])
        for pre, typ, sig, rng, units in OTHERS:
            n += 1
            points.append(["%s-%d" % (pre, n), "demo", area, typ, sig, rng, units, "-", "demo"])
        n += 1
        points.append(["XS-%d" % n, "demo bus point", area, "bus", "MFC-%d process data: status" % (n - 4), "-", "-",
                       "-", "demo"])
    with open(os.path.join(HERE, "demo-points-list.csv"), "w", encoding="utf-8", newline="") as f:
        w = csv.writer(f, lineterminator="\n")
        w.writerow(["tag", "description", "subsystem", "type", "signal", "range", "units", "failure_state",
                    "source_section"])
        w.writerows(points)
    with open(os.path.join(HERE, "demo-locations.csv"), "w", encoding="utf-8", newline="") as f:
        w = csv.writer(f, lineterminator="\n")
        w.writerow(["name", "unit", "exits", "electrical"])
        w.writerows(locs + [["untagged: demo gland", "cabinet", "", ""]])
    with open(os.path.join(HERE, "demo-retired-names.csv"), "w", encoding="utf-8", newline="") as f:
        w = csv.writer(f, lineterminator="\n")
        w.writerow(["name", "status", "replaced_by", "source"])
        w.writerows([["PT-001", "renamed", points[7][0], "demo ECO-1"], ["XV-002", "deleted", "", "demo ECO-2"],
                     ["PH-2", "does not exist", "", "demo spec"]])


if __name__ == "__main__":
    main()
