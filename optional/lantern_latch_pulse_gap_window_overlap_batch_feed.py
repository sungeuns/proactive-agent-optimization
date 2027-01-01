"""Local hourly Trail inputs from French diesel histories or a paired control."""

from bisect import bisect_right
from datetime import datetime, timedelta, timezone
from itertools import islice

from tools.sale_times import require

from . import lantern_latch_pulse_gap_window_matched as source

YEAR = "2025"
LIMIT = 2000
HOUR = 3600
START = source.field.base.START
# The loader counts wall-clock seconds from Jan 1. All sampled dates are in CEST.
CEST = timezone(timedelta(hours=2))
EPOCH = int(datetime(2025, 1, 1, tzinfo=CEST).timestamp())
CREDIT = source.field.base.CREDIT | {
    "archive": source.CREDIT["archives"][YEAR]["url"],
    "sha256": source.YEARS[YEAR],
    "changes": (
        "First 2000 eligible 24-hour automated diesel stations in XML order, "
        "selected for a recent starting quote and uninterrupted records. "
        "Last public price carried forward hourly in May and June 2025 CEST. "
        "Milli-euro per litre integers retained as test totals, with synthetic "
        "SKU codes, a shared catalog and private limits one unit below hour 32. "
        "No conversion, actual discounts, subscriptions or deliveries inferred."
    ),
}


def fuel():
    """Load only the local annual archive, checked by the existing reader."""
    panel = list(islice(source.series("diesel", YEAR), LIMIT))
    require(len(panel) == LIMIT)
    return panel


def samples(panel, size, trial):
    """Return 35 source observations for overlapping 33-hour price sheets."""
    require(type(size) is int and 1 <= size <= LIMIT)
    require(type(trial) is int and 0 <= trial < 6)
    require(START == source.field.source.instant("2025-04-14T00:00:00"))
    end = START + (4 + trial) * source.WEEK + 11 * HOUR
    ticks = [end - i * HOUR for i in range(34, -1, -1)]
    times = [EPOCH + t for t in ticks]
    items, caps = [], []
    if panel is not None:
        require(len(panel) >= size)
    for index in range(size):
        if panel is None:
            values = [99000, 120000] * 16 + [
                99000,
                101000 if index % 2 == 0 else 99000,
                99000,
            ]
            cap = 100000
        else:
            stamps, amounts = panel[index]
            require(len(stamps) == len(amounts) > 0 and stamps[0] <= ticks[0])
            values = [amounts[bisect_right(stamps, t) - 1] for t in ticks]
            require(all(type(price) is int and price > 0 for price in values))
            cap = values[32] - 1
            require(cap > 0)
        items.append([f"SKU{index:04d}", values])
        caps.append(cap)
    return "Example" if panel is None else "Diesel", times, items, caps
