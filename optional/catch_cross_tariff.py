"""Agile Octopus archive replay. Public retail prices only, no customer data."""

import hashlib
import json
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from itertools import pairwise, product
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PLAN = ROOT / "research/catch-cross-tariff-plan.ko.md"
FILE = ROOT / "results/measured/catch-cross-tariff.json"
RAW = ROOT / "artifacts/cross-tariff"
PLAN_SHA = "37abf0be3339f3a2da5c567e8ac79729b8c96828b89d31799cdb5fb0bfca8e5a"
PIN = "70f8361509ab264247894ea24085e2543ac61cc92a95b93805fe40d109220615"
BASE = (
    "https://api.octopus.energy/v1/products/AGILE-24-10-01/electricity-tariffs/"
    "E-1R-AGILE-24-10-01-A/standard-unit-rates/?"
)
FIRST = (
    BASE
    + "period_from=2025-01-01T00:00:00Z&period_to=2026-01-01T00:00:00Z&page_size=20000"
)
PAGES = (
    "1443f28dc444534030d4c21ad4af653d6c689cb6263314deb6ecf3457aabb73e",
    "5f9a64fb9262dae4082415110665267ef90049ad235be76ddb302fff585fbe01",
    "2c45e6bb8a600420a9e70e8138d3ed843c860e92770e8dc68604ba8abb371e6f",
    "ddfe9c39a9ac75a8b612436c1145eb7265fc456e9099ab30f9e57f7c5a083512",
    "5df3b068af32da5e5015cbf02c5db4f60d920c745f0d0faae8f40ce76a7dfa92",
    "2c984a487cea0d0ffe2f9554de71711b712f0f7b2e6d4aa70fad8c514cb34a3c",
    "757581decdc600d74fb5445ae7d498649927982b3c4fb556c0870e40c306a7ab",
    "8d3ccbf6dff78cb74cb3dde07cfbdc3195c088eee82c91c31afc2a5014edddf1",
    "a39b8f187fe0c866f098c82c81606a576d14ac17ee7a49884c3ad1469da9d8f9",
    "10661840189b40b7fab21876c71938b46aab3ea397553d24c20f21e0a97bd84c",
    "00ee9babe3e038e9f9e798fb8f1c346ec66f53ed8e90c1795c2ecb364e25be39",
    "2864f9832a570a905d2e30eb64bdb622ad850ef5d80dafe60c1fa9fe1f0e3b39",
)
UNIT = 10000  # 0.0001 pence/kWh
CAPS = (0, 10, 15, 20)
HALF = timedelta(minutes=30)
START = datetime(2025, 1, 1, tzinfo=timezone.utc)
SLOTS = 365 * 48
EVERY_THREE_HOURS = tuple(range(6, 43, 6))
DAILY = tuple(range(1, 43))
ARMS = ("seen", "changed", "previous", "peak", "bands", "full", "advance")
HORIZONS = (1, 2, 6, 12, 43)


def need(ok):
    if not ok:
        raise ValueError("Invalid tariff evidence")


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def encoded(obj):
    return (json.dumps(obj, sort_keys=True, separators=(",", ":")) + "\n").encode()


def link(n):
    page = f"page={n}&" if n > 1 else ""
    return (
        BASE
        + page
        + "page_size=20000&period_from=2025-01-01T00%3A00%3A00Z&period_to=2026-01-01T00%3A00%3A00Z"
    )


def read_pages(fetch=False):
    if fetch:
        RAW.mkdir(exist_ok=True, parents=True)
    url = FIRST
    for n, pin in enumerate(PAGES, 1):
        path = RAW / f"2025-{n}.json"
        need(url == (FIRST if n == 1 else link(n)))
        if fetch and not path.exists():
            body = subprocess.check_output(
                [
                    "curl",
                    "--disable",
                    "--proto",
                    "=https",
                    "--retry",
                    "2",
                    "--max-time",
                    "30",
                    "-fsS",
                    url,
                ]
            )
            need(sha(body) == pin)
            with path.open("xb") as f:
                f.write(body)
        body = path.read_bytes()
        need(sha(body) == pin)
        doc = json.loads(body, parse_float=Decimal)
        need(
            doc["count"] == SLOTS
            and len(doc["results"]) == min(1500, SLOTS - 1500 * (n - 1))
        )
        need(doc["previous"] == (link(n - 1) if n > 1 else None))
        url = doc["next"]
        yield from doc["results"]
    need(url is None)


def rates(rows):
    """API returns the exact periods in reverse chronological order."""
    end = START + SLOTS * HALF
    values = []
    for row in rows:
        need(row["valid_to"] == end.strftime("%Y-%m-%dT%H:%M:%SZ"))
        end -= HALF
        need(row["valid_from"] == end.strftime("%Y-%m-%dT%H:%M:%SZ"))
        need(row["payment_method"] is None)
        gross, net = row["value_inc_vat"], row["value_exc_vat"]
        need(all(type(v) in (int, Decimal) for v in (gross, net)))
        need(gross * 100 == net * 105 and gross * UNIT == int(gross * UNIT))
        values.append(int(gross * UNIT))
    need(end == START)
    return values[::-1]


def truth(day, cap, now):
    """Reference scan starts with enrollment, never a pre-existing entry."""
    start = None
    for index in range(1, now // 30 + 1):
        if day[index] > cap:
            start = None
        elif day[index - 1] > cap:
            start = 30 * index
    return start if start is not None and now - start < 180 else None


def packet(prefix):
    """Apply public encoding before a private cap is known. No future input."""
    right = 30 * (len(prefix) - 1)
    rows = [(0, prefix[0])]
    for j, price in enumerate(prefix):
        if price != rows[-1][1]:
            rows.append((j * 30, price))
    bands = []
    high = prefix[-1]
    for (at, _), (_, prior) in pairwise(reversed(rows)):
        if right - at >= 180:
            break
        if prior > high:
            high = prior
            bands.append((at, high))
    return {
        "seen": [(0, prefix[0]), (right, prefix[-1])],
        "changed": [rows[0], rows[-1]],
        "previous": [rows[0], *rows[-2:]],
        "peak": bands[-1:],
        "bands": bands,
        "full": rows,
    }


def observed(rows, cap, now):
    if rows[-1][1] > cap:
        return None
    for i in range(len(rows) - 2, -1, -1):
        if rows[i][1] > cap:
            at = rows[i + 1][0]
            return at if now - at < 180 else None
    return None


def scheduled(day, cap, now):
    i = now // 30
    if day[i] > cap:
        return None
    while i and day[i - 1] <= cap:
        i -= 1
    return 30 * i if i and now - 30 * i < 180 else None


def assess(msg, day, cap, index, delay):
    now = index * 30 + delay
    guesses = {"advance": scheduled(day, cap, now)}
    for arm, records in msg.items():
        if delay >= 30:
            guesses[arm] = None  # no planned refresh past valid_to
        elif arm in ("peak", "bands"):
            guesses[arm] = next(
                (at for at, high in records if day[index] <= cap < high), None
            )
        else:
            guesses[arm] = observed(records, cap, now)
    return truth(day, cap, now), guesses


def add_counts(bucket, expected, guess):
    if expected is None:
        bucket["tn" if guess is None else "fp"] += 1
    elif guess is None:
        bucket["fn"] += 1
    else:
        bucket["tp"] += 1
        bucket["exact"] += int(guess == expected)


def appointments(day, cap):
    """Plan UTC minutes privately on a validated, continuous 00:00–22:00 day.

    Return (first, last) pairs, both inclusive on an integer-minute clock.
    No account, network, alarm, persistence or notification side effects.
    """
    need(type(cap) is int and len(day) == 44 and all(type(n) is int for n in day))
    pairs = []
    j = 1
    while j < len(day):
        if day[j - 1] <= cap or day[j] > cap:
            j += 1
            continue
        start = j * 30
        while j < len(day) and day[j] <= cap:
            j += 1
        last = min(j * 30 - 60, start + 179)
        if last >= start:
            pairs.append((start, last))
    return tuple(pairs)


def due(day, cap, start, minute, *, active, handled):
    """Recheck against current same-day data and consent. This never sends."""
    need(type(start) is int and type(minute) is int and type(handled) is bool)
    return (
        active is True
        and not handled
        and any(
            begin == start and begin <= minute <= end
            for begin, end in appointments(day, cap)
        )
    )


def opportunities(day, cap):
    """Each result refers to the index of the original entry, not the poll."""
    starts = {i for i in DAILY if day[i - 1] > cap >= day[i]}
    suitable = {i for i in starts if day[i + 1] <= cap}
    scheduled_all = set()
    scheduled_sparse = set()
    rolling = set()
    coarse = set()
    mistaken = set()
    short = set()
    for i in DAILY:
        at = scheduled(day, cap, i * 30)
        if at == i * 30 and day[i + 1] <= cap:
            scheduled_all.add(i)
        prior, current, following = day[i - 1 : i + 2]
        if prior > cap and max(current, following) <= cap:
            rolling.add(i)
        if i in EVERY_THREE_HOURS:
            if at is not None and day[i + 1] <= cap:
                scheduled_sparse.add(at // 30)
            entry = observed(packet(day[: i + 1])["full"], cap, i * 30)
            if entry is None:
                continue
            s = entry // 30
            need(s in starts and s not in coarse | mistaken)
            if day[i + 1] <= cap:
                coarse.add(s)
            else:
                mistaken.add(s)
                if s not in suitable:
                    short.add(s)
    need(rolling == scheduled_all == suitable)
    need(coarse == scheduled_sparse and coarse <= suitable)
    jobs = appointments(day, cap)
    need(len(jobs) == len(suitable) and {a // 30 for a, _ in jobs} == suitable)
    late = sum(
        int(due(day, cap, start, start + 5, active=True, handled=False))
        for start, _ in jobs
    )
    late_proof = {i for i in suitable if i + 2 < len(day) and day[i + 2] <= cap}
    need(late == len(late_proof))
    return {
        "starts": len(starts),
        "eligible_hour": len(suitable),
        "initially_short": len(starts - suitable),
        "no_sparse_review": len(suitable - coarse - mistaken),
        "late_sparse_review": len(suitable & mistaken),
        "premature_short": len(short),
        "sparse_overclaim": len(mistaken),
        "sparse_next": len(coarse),
        "advance_sparse": len(scheduled_sparse),
        "advance_dense": len(scheduled_all),
        "rolling_dense": len(rolling),
        "scheduled_checks": len(jobs),
        "five_minutes_late": late,
        "uncovered_if_late": int(42 in suitable),
    }


def rolling_cache(day, cap, ahead):
    """At a cache miss, read the current rate and at most ahead more rates."""
    need(ahead in HORIZONS and len(day) == 44)
    cache = []
    starts = set()
    reads = cells = 0
    for i in range(43):
        if len(cache) <= i + 1:
            fresh = day[i : i + ahead + 1]
            reads += 1
            cells += len(fresh)
            cache[i:] = fresh
        if i and cache[i - 1] > cap >= max(cache[i], cache[i + 1]):
            starts.add(i)
    need(
        starts == {i for i in DAILY if day[i - 1] > cap >= day[i] and day[i + 1] <= cap}
    )
    return {"reads": reads, "cells": cells, "hour": len(starts)}


def accumulate(total, counts):
    for k, v in counts.items():
        total[k] = total.get(k, 0) + v


def panel(days, cap):
    decisions = {
        d: {a: dict.fromkeys(("tp", "tn", "fp", "fn", "exact"), 0) for a in ARMS}
        for d in ("0", "45")
    }
    trials = {}
    cache = {str(h): {} for h in HORIZONS}
    rolling = {
        a: dict.fromkeys(("tp", "tn", "fp", "fn", "exact"), 0)
        for a in ("seen", "previous")
    }
    reentries = 0
    multiple = 0
    for day in days:
        history = {a: {} for a in rolling}
        for i in EVERY_THREE_HOURS:
            msg = packet(day[: i + 1])
            multiple += int(len(msg["bands"]) > 1)
            entry = truth(day, cap, i * 30)
            reentries += int(entry is not None and day[0] <= cap)
            for arm, bucket in rolling.items():
                history[arm].update(msg[arm])
                guess = observed(sorted(history[arm].items()), cap, i * 30)
                add_counts(bucket, entry, guess)
            for delay, methods in decisions.items():
                actual, est = assess(msg, day, cap, i, int(delay))
                for arm, res in methods.items():
                    add_counts(res, actual, est[arm])
        accumulate(trials, opportunities(day, cap))
        for h in HORIZONS:
            accumulate(cache[str(h)], rolling_cache(day, cap, h))
    return {
        "decisions": decisions,
        "events": trials,
        "multiple": multiple,
        "posthoc": {"reentries": reentries, "remember": rolling, "cache": cache},
    }


def synthetic():
    n = 0
    for day in product((-1, 0, 1), repeat=7):
        msg = packet(day)
        for cap in (-1, 0, 1):
            expected, actual = assess(msg, day, cap, 6, 0)
            need(expected == actual["advance"] == actual["bands"] == actual["full"])
            need((expected is None) == (actual["peak"] is None))
            n += 1
    return n


def sources():
    source = Path(__file__).read_bytes()
    line = f'PIN = "{PIN}"'.encode()
    need(sha(PLAN.read_bytes()) == PLAN_SHA and source.count(line) == 1)
    return {
        "plan": PLAN_SHA,
        "code": sha(source.replace(line, b'PIN = ""')),
        "first": FIRST,
        "pages": list(PAGES),
    }


def measure(values):
    need(len(values) == SLOTS)
    days = [values[i : i + 44] for i in range(0, len(values), 48)]
    return {
        "sources": sources(),
        "synthetic": synthetic(),
        "input": {
            "periods": len(values),
            "negative": sum(v < 0 for v in values),
            "zero": values.count(0),
            "used": sum(map(len, days)),
        },
        "caps": {str(c): panel(days, c * UNIT) for c in CAPS},
    }


def check(doc):
    need(doc["sources"] == sources() and doc["synthetic"] == synthetic())
    count = doc["input"]
    need(count["periods"] == SLOTS and count["used"] == 365 * 44)
    need(count["negative"] > 0 and 0 <= count["zero"] <= SLOTS - count["negative"])
    need(set(doc["caps"]) == set(map(str, CAPS)))
    for panel_data in doc["caps"].values():
        for delay in ("0", "45"):
            scores = panel_data["decisions"][delay]
            valid = scores["advance"]["tp"]
            for arm in ARMS:
                s = scores[arm]
                need(all(type(v) is int and v >= 0 for v in s.values()))
                need(s["tp"] + s["fn"] == valid and s["tn"] + s["fp"] == 2555 - valid)
                need(s["exact"] <= s["tp"])
                if arm == "advance" or (
                    delay == "0" and arm in ("peak", "bands", "full")
                ):
                    need(not s["fp"] + s["fn"])
                    if arm != "peak":
                        need(s["exact"] == valid)
                elif delay == "45":
                    need(not s["tp"] + s["fp"])
        t = panel_data["events"]
        need(all(type(v) is int and v >= 0 for v in t.values()))
        need(t["starts"] == t["eligible_hour"] + t["initially_short"])
        need(t["eligible_hour"] == t["rolling_dense"] == t["advance_dense"])
        need(
            t["scheduled_checks"]
            == t["eligible_hour"]
            >= t["five_minutes_late"] + t["uncovered_if_late"]
        )
        need(
            t["eligible_hour"]
            == t["no_sparse_review"] + t["late_sparse_review"] + t["sparse_next"]
        )
        need(t["sparse_overclaim"] == t["premature_short"] + t["late_sparse_review"])
        need(t["sparse_next"] == t["advance_sparse"])
        need(
            t["sparse_next"] + t["sparse_overclaim"]
            == panel_data["decisions"]["0"]["full"]["tp"]
        )
        extra = panel_data["posthoc"]
        now = panel_data["decisions"]["0"]
        need(extra["reentries"] == now["seen"]["fn"])
        for s in extra["remember"].values():
            need(
                s["tp"] + s["fn"] == now["full"]["tp"]
                and s["tn"] + s["fp"] == now["full"]["tn"]
            )
        for h in HORIZONS:
            rates = extra["cache"][str(h)]
            need(rates["reads"] == 365 * (1 + 42 // h))
            need(rates["cells"] == 365 * 43 + rates["reads"])
            need(rates["hour"] == t["eligible_hour"])
    return doc


def read():
    raw = FILE.read_bytes()
    doc = json.loads(raw)
    need(raw == encoded(doc) and sha(raw) == PIN)
    return check(doc)


if __name__ == "__main__":
    args = sys.argv[1:]
    need(args in ([], ["--replay"], ["--fetch"]))
    saved = read()
    if args:
        candidate = measure(rates(read_pages(fetch=args == ["--fetch"])))
        need(encoded(check(candidate)) == encoded(saved))
    print("Tariff evidence verified", saved["input"], sha(encoded(saved)))
