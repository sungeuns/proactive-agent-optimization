"""Fixed scenarios, before observing the broker comparison."""

from .sub_panel import ROOT

RESULT = ROOT / "results/mqtt-woo.json"
STEP = ROOT / "artifacts/mqtt-progress.json"
KEYS = ("html", "typed", "twice", "live", "last", "item", "queue", "guard")
RESUME = 1550
LATE = 2900
WINDOW = 4000
LIMIT = WINDOW - 240
CASES = (
    ("normal", 220),
    ("other", 280),
    ("other", 900),
    ("duplicate", 540),
    ("old", 600),
    ("missing", 710),
    ("other", 1200),
    ("normal", 1100),
    ("normal", 1800),
    ("other", 2110),
    ("duplicate", 2400),
    ("missing", 2170),
    ("normal", 2990),
    ("other", 3070),
    ("missing", 2990),
    ("old", 3150),
    ("spent", 480),
    ("withdrawn", 240),
    ("unchanged", 0),
    ("revoked", 1700),
)


def eligible(kind):
    return kind not in ("spent", "unchanged", "withdrawn", "revoked")


FIX_KEYS = ("html", "typed", "twice", "repair", "both", "item", "queue", "guard")
FIX_CASES = (
    ("missing", 260),
    ("missing", 2020),
    ("missing", 2940),
    ("missing", 3060),
    ("old", 720),
    ("old", 1140),
    ("lostack", 880),
    ("lostack", 2420),
    ("unseen", 2140),
    ("unseen", 2980),
    ("normal", 3050),
    ("spent", 480),
    ("withdrawn", 240),
    ("revoked", 1700),
)
FIX_RESULT = RESULT.with_name("mqtt-repair.json")
FIX_STEP = STEP.with_name("mqtt-repair-progress.json")
