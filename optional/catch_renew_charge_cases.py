"""One emergency fee and two independently observable versions of a public schedule."""

from itertools import product

from . import catch_renew_clock_cases as old

TARGETS = tuple("OW-" + k for k in "ABCF")
METHODS = ("listed", "recheck", "posted", "both", "versioned")
GROUPS = tuple(product(("html", "json"), METHODS))
# Loose target, advertised fee, fee at current page, fee at checkout, B discount.
PRIMARY = {
    "over1": (False, 1, 1, 1, True),
    "over500": (False, 500, 500, 500, True),
    "over1001": (True, 1001, 1001, 1001, True),
    "still1": (True, 1, 1, 1, False),
    "still500": (True, 500, 500, 500, False),
    "still1000": (True, 1000, 1000, 1000, False),
}
ALL = {
    **PRIMARY,
    "oldOver": (False, 1, 0, 0, False),
    "oldUnder": (False, 0, 1, 1, True),
    "afterOver": (False, 1, 1, 0, False),
    "afterUnder": (False, 0, 0, 1, True),
    "changed": (True, 500, 1, 1, False),
    "held": (False, 1, 1, 1, True),
    "four": (False, 0, 0, 0, True),
    "last": (False, 1, 1, 1, True),
}


def arm(i, j, rep):
    return GROUPS[(-1 - i - j if rep else i + j) % len(GROUPS)]


def stage(scene, initial):
    loose, _, _, _, b = ALL[scene]
    if initial:
        units = [96] * 8
        units[5] = 97 if loose else 96
    else:
        units = [95, 95 if b else 96, 95, 96, 97, 95, 95, 96]
    ends = (
        [30] * 8
        if initial
        else ([2, 4, 6, 6, 6, 6, 6, 6] if scene == "last" else [6, 6, 4, 6, 6, 2, 6, 6])
    )
    return {
        "prices": dict(zip(old.SKUS, [x * 1000 for x in units], strict=True)),
        "rates": {"04524": 4000, "63122": 4001},
        "ends": dict(zip(old.SKUS, ends, strict=True)),
        "reserve": "OW-C" if scene == "held" and not initial else None,
        "out": None,
        "extra": "OW-F" if not initial and ALL[scene][2] else "",
    }


def read(page, fmt, method, notice):
    row, ends, size = old.read(page, fmt, True)
    if method in ("posted", "both", "versioned") and notice:
        from tools.offerwatch_renew_charge_notice import apply_fee, decode, encode

        raw = encode(notice, fmt)
        fee = decode(raw, fmt, page["fee_revision"] if method == "versioned" else None)
        if fee is not None:
            apply_fee(row, fee)
        size += len(raw)
    return row, ends, size
