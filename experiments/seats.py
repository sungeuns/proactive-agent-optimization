"""Offline seat-opening experiment. Run python3 -B -m experiments.seats --check."""

import argparse
import json
from dataclasses import dataclass, replace
from itertools import pairwise
from pathlib import Path
from tempfile import TemporaryDirectory

from pao.core import EVENT, Agent, check_event, integer, iso, require
from pao.demo import offer

REPORT = Path(__file__).resolve().parents[1] / "results/seats.json"
START = 1893456000  # Jan 1, 2030 UTC
SCOPE = ("Orchard", "2030-01-06T19:00:00+09:00", "Floor")
SKU = "orchard-sun-1900-floor-2"
LIMIT = 120_000
# Each contiguous block stops at an aisle or a row boundary.
BLOCKS = (
    ("A1", "A3", "A5"),
    ("A2", "A4", "A6"),
    ("B1", "B3", "B5"),
    ("B2", "B4", "B6"),
)
SEATS = tuple(sorted(s for block in BLOCKS for s in block))
FLAT = (57000,) * 12
TIERED = (
    63000,
    63000,
    57000,
    57000,
    62000,
    62000,
    48000,
    48500,
    51000,
    52000,
    57000,
    58000,
)


@dataclass(frozen=True)
class Map:
    version: int = 2
    free: tuple[str, ...] = ("A1", "A3")
    scope: tuple[str, ...] = SCOPE
    prices: tuple[int, ...] = FLAT
    fee_per_ticket: int = 2000
    order_fee: int | None = 2000
    currency: str = "KRW"
    until: int = 180  # Exclusive relative second


def choose(snapshot, checked=True):
    """Return the cheapest proposed group total and seat IDs, or decline."""
    if (
        snapshot.scope != SCOPE
        or len(snapshot.free) != len(set(snapshot.free))
        or not set(snapshot.free) <= set(SEATS)
        or len(snapshot.prices) != len(SEATS)
        or not all(integer(p) for p in snapshot.prices)
        or not integer(snapshot.fee_per_ticket, 0)
        or not integer(snapshot.order_fee, 0)
        or len(snapshot.free) < 2
    ):
        return None
    prices = dict(zip(SEATS, snapshot.prices))
    if checked:
        pairs = [
            pair
            for row in BLOCKS
            for pair in pairwise(row)
            if set(pair) <= set(snapshot.free)
        ]
    else:
        cheapest = sorted(snapshot.free, key=lambda s: (prices[s], s))[:2]
        pairs = [tuple(sorted(cheapest))]
    fees = snapshot.fee_per_ticket * 2 + snapshot.order_fee
    choice = min(((prices[a] + prices[b] + fees, a, b) for a, b in pairs), default=None)
    return choice if choice and integer(choice[0]) else None


def oracle(mask, prices):
    """Independent fixture truth in numeric seat order A1..A6, B1..B6."""
    edges = ((0, 2), (2, 4), (1, 3), (3, 5), (6, 8), (8, 10), (7, 9), (9, 11))
    ids = ["A1", "A2", "A3", "A4", "A5", "A6", "B1", "B2", "B3", "B4", "B5", "B6"]
    return {
        (prices[i] + prices[j] + 6000, ids[i], ids[j])
        for i, j in edges
        if mask & (1 << i)
        and mask & (1 << j)
        and prices[i] + prices[j] + 6000 <= 120000
    }


def census(prices):
    metrics = {
        name: {"valid": 0, "impossible": 0, "wrong_pair": 0, "missed": 0, "quiet": 0}
        for name in ("count", "map")
    }
    eligible = 0
    for mask in range(4096):
        free = tuple(s for i, s in enumerate(SEATS) if mask & (1 << i))
        expected = oracle(mask, prices)
        eligible += bool(expected)
        for name, counts in metrics.items():
            candidate = choose(Map(free=free, prices=prices), name == "map")
            if not candidate or candidate[0] > LIMIT:
                counts["quiet"] += 1
            elif candidate in expected:
                counts["valid"] += 1
            elif expected:
                counts["wrong_pair"] += 1
            else:
                counts["impossible"] += 1
            counts["missed"] += bool(expected and candidate not in expected)
    require(metrics["map"]["valid"] == eligible and metrics["map"]["impossible"] == 0)
    return {"maps": 4096, "eligible": eligible, "policies": metrics}


@dataclass(frozen=True)
class Arrival:
    at: int = 11
    via: str = "publisher"
    hint: int = 2
    quote: Map = Map()
    # A local change between the read and commit supplies the updated map.
    correction: Map | None = None
    sent: int = 10


def cases():
    direct = Arrival()
    peer = Arrival(via="peer")
    closed = Map(version=3, free=())
    second = Map(version=4, free=("B2", "B4"))
    later = Arrival(16, "publisher", 4, second, sent=15)
    # Expected version labels are specified independently of the runner.
    # Each tuple contains case, expected version or silence, stop time and arrivals.
    return [
        ("exact_budget", 2, None, [direct]),
        ("direct_first", 2, None, [direct, replace(peer, at=13), later]),
        ("peer_first", 2, None, [peer, replace(direct, at=13), later]),
        ("peer_only", 2, None, [peer]),
        ("untrusted_peer", None, None, [replace(peer, via="unknown")]),
        ("no_permission", None, None, [direct, peer]),
        ("withdrawn", None, 11, [peer, direct]),
        ("withdraw_during_read", None, 12, [direct, replace(peer, at=13)]),
        (
            "watch_boundary",
            None,
            None,
            [replace(direct, at=399, sent=398, quote=Map(until=900))],
        ),
        ("hint_too_old", None, None, [replace(peer, at=310, quote=Map(until=900))]),
        ("expired_quote", None, None, [replace(direct, quote=Map(until=12))]),
        (
            "wrong_show",
            None,
            None,
            [replace(direct, quote=Map(scope=("Lake", *SCOPE[1:])))],
        ),
        (
            "wrong_time",
            None,
            None,
            [
                replace(
                    direct,
                    quote=Map(scope=("Orchard", "2030-01-06T15:00:00+09:00", "Floor")),
                )
            ],
        ),
        (
            "wrong_date",
            None,
            None,
            [
                replace(
                    direct,
                    quote=Map(scope=("Orchard", "2030-01-05T19:00:00+09:00", "Floor")),
                )
            ],
        ),
        (
            "wrong_section",
            None,
            None,
            [replace(direct, quote=Map(scope=(*SCOPE[:2], "Upper")))],
        ),
        ("mixed_rows", None, None, [replace(peer, quote=Map(free=("A1", "B1")))]),
        ("across_aisle", None, None, [replace(peer, quote=Map(free=("A1", "A2")))]),
        ("duplicate_seat", None, None, [replace(direct, quote=Map(free=("A1", "A1")))]),
        ("fee_unknown", None, None, [replace(direct, quote=Map(order_fee=None))]),
        ("over_by_one", None, None, [replace(direct, quote=Map(order_fee=2001))]),
        ("wrong_currency", None, None, [replace(direct, quote=Map(currency="USD"))]),
        ("newer_sold_out", None, None, [replace(peer, quote=closed)]),
        ("sold_during_read", None, None, [replace(direct, correction=closed)]),
        ("late_reopening", 4, None, [replace(direct, correction=closed), later]),
        (
            "superseded_hint",
            4,
            None,
            [replace(peer, at=16, quote=second), replace(later, at=18)],
        ),
        (
            "replica_catches_up",
            4,
            None,
            [replace(later, at=15, quote=Map()), replace(later, at=18)],
        ),
        (
            "sold_out_then_stale_peer",
            None,
            None,
            [Arrival(15, "publisher", 3, closed, sent=14), replace(peer, at=17)],
        ),
        (
            "lag_then_stale_peer",
            None,
            None,
            [replace(later, at=15, quote=Map()), replace(peer, at=17)],
        ),
        ("no_signal", None, None, []),
    ]


class SeatAgent(Agent):
    """Persist version evidence even for a sold-out map or an unavailable quote."""

    schema = (
        Agent.schema
        + """
    CREATE TABLE IF NOT EXISTS seat_floor(sub TEXT PRIMARY KEY, version INTEGER);
    CREATE TABLE IF NOT EXISTS pairs(sub TEXT,version INTEGER,a TEXT,b TEXT,
        PRIMARY KEY(sub,version));
    """
    )

    def observe(self, sid, version):
        require(integer(version))
        with self.transaction() as db:
            db.execute(
                """INSERT INTO seat_floor VALUES(?,?)
                ON CONFLICT(sub) DO UPDATE SET version=max(version,excluded.version)""",
                (sid, version),
            )
            return db.execute(
                "SELECT version FROM seat_floor WHERE sub=?", (sid,)
            ).fetchone()[0]

    def pair(self, sid, version, proposal=None):
        with self.transaction() as db:
            if proposal:
                db.execute(
                    "INSERT OR IGNORE INTO pairs VALUES(?,?,?,?)",
                    (sid, version, *proposal),
                )
            return list(
                db.execute(
                    "SELECT a,b FROM pairs WHERE sub=? AND version=?", (sid, version)
                ).fetchone()
            )


def replay(stop, arrivals, folder, *, approved=True, allow_peer=True, remember=True):
    now = [START]

    def connect():
        return SeatAgent(folder / "personal.sqlite", lambda: now[0])

    agent = connect()
    baseline = offer(1, LIMIT, sku=SKU, stock=False, until=START + 900)
    try:
        sid = agent.propose(
            baseline,
            "offline",
            approved=approved,
            ceiling=LIMIT,
            kind="restock",
            expires=START + 400,
        )
    except ValueError as err:
        if approved is not True and str(err) == "explicit grant required":
            return {"reads": 0, "receipt": None, "decisions": ["no_permission"]}
        raise
    require(approved is True)
    agent.decide(sid, baseline, 1, "setup", activate=True)
    reads = 0
    decisions = []
    for event in arrivals:
        require(START + event.at >= now[0], "backwards clock")
        now[0] = START + event.at
        agent = connect()  # Reread persisted decisions between deliveries.
        if stop is not None and stop <= event.at:
            agent.revoke(sid)
        if event.via != "publisher" and not (allow_peer and event.via == "peer"):
            decisions.append("route")
            continue
        # The route is a host-supplied test input. Both copies name the same origin event.
        hint = {
            "eventId": f"seat_{event.hint}",
            "name": EVENT,
            "timestamp": iso(START + event.sent),
            "data": {"merchant": "demo", "sku": SKU, "version": event.hint},
        }
        try:
            change = check_event(hint, now[0])
        except ValueError:
            decisions.append("stale")
            continue
        grant = agent.watch(sid)
        if (
            grant["state"] != "active"
            or now[0] >= grant["expires"]
            or grant["version"] >= change["version"]
        ):
            decisions.append("closed_or_replayed")
            continue
        # A peer represents the same authenticated origin in this test.
        minimum = change["version"]
        if remember:
            minimum = agent.observe(sid, minimum)
        reads += 1
        quote = event.quote
        now[0] += 1
        if stop is not None and START + stop <= now[0]:
            agent.revoke(sid)
        if event.correction:
            require(event.correction.version > quote.version)
            quote = event.correction
            reads += 1
        if remember and quote.scope == SCOPE:
            minimum = agent.observe(sid, quote.version)
        if quote.version < minimum:
            decisions.append("behind")
            continue
        candidate = choose(quote)
        if not candidate:
            decisions.append("no_verifiable_pair")
            continue
        total, a, b = candidate
        current = offer(
            quote.version,
            total,
            sku=SKU,
            currency=quote.currency,
            until=START + quote.until,
        )
        require(agent.pair(sid, quote.version, [a, b]) == [a, b], "pair conflict")
        result = agent.decide(sid, current, minimum, hint["eventId"])
        decisions.append(result)
    rows = connect().receipts()
    require(len(rows) <= 1)
    result = None
    if rows:
        row = rows[0]
        result = {
            "version": row["version"],
            "pair": connect().pair(sid, row["version"]),
            "total": row["total"],
            "second": row["received"] - START,
        }
    return {"reads": reads, "receipt": result, "decisions": decisions}


def generate():
    histories = {}
    for name, expected, stop, arrivals in cases():
        with TemporaryDirectory() as tmp:
            trace = replay(stop, arrivals, Path(tmp), approved=name != "no_permission")
            if name in ("sold_out_then_stale_peer", "lag_then_stale_peer", "peer_only"):
                with TemporaryDirectory() as alternate:
                    if name == "peer_only":
                        trace["publisher_only"] = replay(
                            stop, arrivals, Path(alternate), allow_peer=False
                        )
                    else:
                        trace["without_revision_floor"] = replay(
                            stop, arrivals, Path(alternate), remember=False
                        )
        target = (
            None
            if expected is None
            else {
                "version": expected,
                "pair": ["A1", "A3"] if expected == 2 else ["B2", "B4"],
                "total": 120000,
                "second": 12
                if expected == 2
                else 19
                if name == "replica_catches_up"
                else 17,
            }
        )
        require(trace["receipt"] == target, f"Unexpected outcome for {name}")
        histories[name] = {**trace, "expected": target}
    return {
        "synthetic": True,
        "unit": "KRW",
        "ceiling": LIMIT,
        "maps": {"flat": census(FLAT), "tiered": census(TIERED)},
        "histories": histories,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--check", action="store_true")
    group.add_argument("--save", action="store_true")
    args = parser.parse_args()
    report = generate()
    text = json.dumps(report, indent=2, sort_keys=True) + "\n"
    if args.save:
        REPORT.write_text(text, encoding="utf8")
    if args.check and REPORT.read_text(encoding="utf8") != text:
        raise SystemExit("Seat experiment differs from the checked report")
    print(json.dumps(report["maps"], indent=2))
    histories = report["histories"]
    print(
        len(histories),
        "histories,",
        sum(row["receipt"] is not None for row in histories.values()),
        "receipts",
    )


if __name__ == "__main__":
    main()
