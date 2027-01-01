"""Replay one omitted SKU per frozen Woo cart decision, with no live shop or sends."""

import json
from collections import Counter
from pathlib import Path
from tempfile import TemporaryDirectory

from tools import lantern_latch_pulse_gap_window_overlap_batch as strict
from tools import lantern_latch_pulse_gap_window_overlap_partial as partial

from . import lantern_latch_pulse_gap_window_overlap_shop_gate as gate
from . import lantern_latch_pulse_gap_window_overlap_shop_kit as kit
from .lantern_forecast_trial import exact
from .lantern_latch_pulse_http import need

audit = kit.audit
PRIMARY, PEER = audit.SKUS
OPS = ("sync", "take", "sync", "take", "sync")


def omit(raw, sku):
    """Change exactly one public row. Keep the recorded clock and sibling intact."""
    packet = strict.one.merchant.parse(raw)
    exact([k for k, _ in packet[-1]], audit.SKUS)
    need(sku in audit.SKUS)
    packet[-1] = [row for row in packet[-1] if row[0] != sku]
    cut = strict.one.encode(packet)
    exact(strict.one.merchant.parse(cut), packet)
    return cut


def held(db, visit, raw):
    """A rejected strict sync must not advance the receipt or allow a new take."""
    before = db.read_bytes()
    for op, now in zip(OPS[:2], visit["clocks"][:2], strict=True):
        try:
            strict.handle(db, op, now, visit["at"], raw if op == "sync" else None)
        except ValueError as error:
            need(str(error) == "hold")
        else:
            raise ValueError("Strict reader accepted the incomplete update")
        need(db.read_bytes() == before)


def replay(reader, db, config, visits, recorded, missing=None):
    """Start afresh per decision so a first-window omission never affects the next."""
    need(len(visits) in (3, 4) and len(visits) == len(recorded))
    need(config["sku"] == PRIMARY and missing in (None, PRIMARY, PEER))
    for visit, log in zip(visits, recorded, strict=True):
        exact(visit["clocks"], [clock for clock, _ in log])
    users = {k: config | {"sku": k} for k in audit.SKUS}
    opening = visits[0]
    start = reader.handle(
        db,
        "init",
        opening["clocks"][0],
        opening["at"],
        opening["packet"].encode(),
        users,
    )
    exact(start, dict.fromkeys(users, recorded[0][0][1]))
    for index in range(1, len(visits)):
        visit = visits[index]
        at, raw = visit["at"], visit["packet"].encode()
        drop = missing if index == len(visits) - 1 else None
        if drop:
            raw = omit(raw, drop)
            if reader is strict:
                held(db, visit, raw)
                return None
        replies = [
            reader.handle(db, op, now, at, raw if op == "sync" else None)
            for op, now in zip(OPS, visit["clocks"], strict=True)
        ]
        for reply in replies:
            exact(sorted(reply), sorted(users))
        if drop:
            exact(
                [r[drop] for r in replies],
                [
                    audit.result("missing", through=at, pending=False)
                    if op == "sync"
                    else audit.result("missing")
                    for op in OPS
                ],
            )
        if drop != PRIMARY:
            # Compare all receipt fields, including amount, over_at and send flags.
            exact([r[PRIMARY] for r in replies], [r for _, r in recorded[index]])
    return replies


def decision(log, params, expected):
    first, again = log[1][PRIMARY], log[3][PRIMARY]
    exact(params["sku"], PRIMARY)
    ticket = first if first["status"] == "review" else None
    answer = {
        "over_at": first.get("over_at"),
        "status": gate.check(ticket, **params),
        "again": again["status"] == "review",
    }
    exact(answer, expected)
    return answer


def verify():
    doc = audit.read()
    challenge, expected, _ = kit.vectors(doc, audit.grade(doc))
    counts, statuses = Counter(), Counter()
    for row, case, answers in zip(doc["cases"], challenge, expected, strict=True):
        logs = [
            step["visit"]["readers"][kit.ARM][1]["log"]
            for step in row["steps"]
            if "visit" in step
        ]
        for end, want in zip((3, 4), answers, strict=True):
            visits = case["visits"][:end]
            args = (case["config"], visits, logs[:end])
            check = visits[-1]["check"]
            with TemporaryDirectory() as tmp:
                base = Path(tmp).resolve()
                full = replay(strict, base / "strict", *args)
                exact(replay(partial, base / "partial", *args), full)
                decision(full, check, want)
                counts["complete_matches"] += 1
                need(replay(strict, base / "blocked", *args, PEER) is None)
                counts["strict_held"] += 1
                kept = replay(partial, base / "kept", *args, PEER)
                result = decision(kept, check, want)
                counts["partial_matches"] += 1
                counts["reviews"] += result["over_at"] is not None
                counts["again"] += result["again"]
                statuses[result["status"]] += 1
                # Negative control. A legitimate peer review is never the primary's.
                reverse = replay(partial, base / "reverse", *args, PRIMARY)
                exact([r[PEER] for r in reverse], [r[PEER] for r in full])
                counts["primary_missing"] += 1
                counts["peer_reviews"] += reverse[1][PEER]["status"] == "review"
    return {
        "source_sha256": audit.PIN,
        "cases": len(challenge),
        "decisions": sum(map(len, expected)),
        **counts,
        "gate": dict(statuses),
        "sent": False,
    }


if __name__ == "__main__":
    print(json.dumps(verify(), sort_keys=True))
