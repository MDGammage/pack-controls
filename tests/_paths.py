"""Puts the pack's python/ and the reference copies on the path for the tests."""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
FIXTURES = os.path.join(HERE, "fixtures")
REFERENCE = os.path.join(HERE, "reference")
for p in (os.path.join(ROOT, "python"), REFERENCE):
    if p not in sys.path:
        sys.path.insert(0, p)
sys.dont_write_bytecode = True


def fixture(name):
    return os.path.join(FIXTURES, name)
