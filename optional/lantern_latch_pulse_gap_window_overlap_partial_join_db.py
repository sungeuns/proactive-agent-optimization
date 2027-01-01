"""Offline cross-check of registration and terminal gaps with the SQLite reader."""

from pathlib import Path
from tempfile import TemporaryDirectory

from tools import lantern_latch_pulse_gap_window_overlap_partial as reader

from .lantern_forecast_trial import exact
from .lantern_latch_pulse_http import need

ORIGIN, HOUR, WEEK = 1_700_000_000, 3600, 168
PRICES = {"H": 101, "L": 99}
CONFIG = {"series": "Week", "cap": 100, "stop": ORIGIN + WEEK * HOUR}


def _sheet(rows, t, k, continuous):
    """Roll by observation hour, including hours when no packet could be sent."""
    start = max(0, t - k + 1)
    times = [ORIGIN + h * HOUR for h in range(start, t + 1)]
    visible = {}
    entries = []
    for i, row in enumerate(rows):
        window = row[start : t + 1]
        if "-" in window:
            continue
        sku = f"SKU{i:03d}"
        visible[i] = sku
        amounts = [PRICES[c] for c in window]
        points = [
            [j, price]
            for j, price in enumerate(amounts)
            if all(price > later for later in amounts[j + 1 :])
        ]
        entries.append([sku, points])
    if continuous:
        # Last lexicographically. This counterfactual row is never watched.
        entries.append(["ZZ", [[t - start, PRICES["H"]]]])
    if not entries:
        return visible, None
    return visible, reader.one.encode(["OfferWatch-Trail-1", "Week", times, entries])


def replay(rows, k, continuous, wait):
    """Return zero-based start hours, first terminal gap hours and (index, hour) reviews."""
    need(type(rows) is list and 1 <= len(rows) <= 500)
    need(all(type(r) is str and len(r) == WEEK and set(r) <= set("HL-") for r in rows))
    need(type(k) is int and k in (2, 8))
    need(type(continuous) is bool and type(wait) is bool)
    starts, closed, found = {}, {}, set()
    with TemporaryDirectory() as tmp:
        db = Path(tmp).resolve() / "week.db"
        for t in range(1, WEEK):
            visible, raw = _sheet(rows, t, k, continuous)
            if raw is None:
                continue
            at = ORIGIN + t * HOUR
            updates = {}
            if starts:
                updates = reader.handle(db, "sync", at, at, raw)
                exact(sorted(updates), sorted(map(str, starts)))
            users = {
                str(i): CONFIG | {"sku": sku}
                for i, sku in visible.items()
                if (wait or t == 1) and i not in starts
            }
            if users:
                op = "join" if starts else "init"
                added = reader.handle(db, op, at, at, raw, users)
                exact(
                    added, dict.fromkeys(users, reader.one.view("started", through=at))
                )
                starts.update((int(tag), t) for tag in added)
                updates.update(added)
            if not starts:
                continue
            receipts = reader.handle(db, "take", at, at)
            exact(sorted(receipts), sorted(updates))
            for tag, receipt in receipts.items():
                i = int(tag)
                status = updates[tag]["status"]
                if status == "gap":
                    closed.setdefault(i, t)
                if i in closed:
                    exact(updates[tag], reader.one.view("gap"))
                    exact(receipt, reader.one.view("gap"))
                elif i not in visible:
                    exact(
                        updates[tag],
                        reader.one.view("missing", through=at, pending=False),
                    )
                    exact(receipt, reader.one.view("missing"))
                elif receipt["status"] == "review":
                    need(status == "advanced" and rows[i][t - 1 : t + 1] == "HL")
                    exact(
                        receipt,
                        reader.one.view(
                            "review",
                            observed=at,
                            over_at=at - HOUR,
                            total=PRICES[rows[i][t]],
                        ),
                    )
                    found.add((i, t))
                else:
                    need(status in ("started", "advanced", "resumed"))
                    exact(receipt, reader.one.view("empty"))
    return starts, closed, found
