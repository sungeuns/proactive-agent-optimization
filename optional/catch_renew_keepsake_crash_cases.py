"""Frozen shop inputs and an independent cart-based continuous-witness oracle."""

from collections import Counter
from hashlib import sha256
from pathlib import Path

from . import catch_renew_tracegap as trace
from .catch_renew_tracegap import check, feed, same

ROOT = Path(__file__).resolve().parents[1]
STEM = "catch-renew-keepsake-crash"
OUT = ROOT / "results/measured" / (STEM + ".json")
STORES = ("first", "repeat")
REVS = range(1, 7)
STAGES = ("before", "written", "committed")
JOURNALS = ("delete", "wal")
FILES = [
    "optional/catch_renew_keepsake_crash_worker.py",
    "optional/catch_renew_keepsake_crash_live.py",
    "optional/catch_renew_keepsake_crash_cases.py",
    "research/catch-renew-keepsake-crash-plan.ko.md",
    "tools/offerwatch_renew_keepsake.py",
    "tools/offerwatch_renew_resume.py",
    "tools/offerwatch_renew_gather_updates.py",
    "optional/catch_renew_tracegap.py",
    "optional/catch_renew_resume.py",
]


def digest(raw):
    return sha256(raw).hexdigest()


def sources():
    return {p: digest((ROOT / p).read_bytes()) for p in FILES}


def store(mode):
    check(mode in STORES, "store")
    data = trace.load(mode)
    stats = iter(data["metrics"])
    trace.wave.probe(data["warm"], ("cart", ["OW-A"]), "warm", stats, Counter())
    history, _, proof = trace.s.bench(data["bench"], mode == "repeat", stats)
    same(
        [proof["guest"]["requests"], proof["public"]["requests"]], [384, 6], "requests"
    )
    inputs = []
    for rev, case in zip(REVS, data["bench"], strict=True):
        board = case["board"]["result"]
        raw = feed.u.render((mode, board["zone"], rev, board["rows"]))
        inputs.append((raw, board["at"], (case["page"]["base"] + 30) * 1000))
    return inputs, history


def witness(prices, joined, cap):
    if prices[-1] is None or prices[-1] > cap:
        return None
    for i in range(len(prices) - 2, joined - 2, -1):
        if prices[i] is None:
            return None
        if prices[i] > cap:
            return i + 1
    return None


def verify_packet(packet, inputs, history, revision):
    raw, issued, until = inputs[revision - 1]
    name, zone, rev, items = feed.u.catalog(raw)
    p = feed.decode(packet)
    same(
        [
            p[k]
            for k in ("shop", "zone", "first", "revision", "issued", "until", "items")
        ],
        [name, zone, 1, rev, issued, until, items],
        "restored board",
    )
    result = Counter(items=len(items), checks=0, eligible=0)
    for sku in items:
        prices = [h[sku] for h in history[:rev]]
        thresholds = {
            price + i for price in prices if price is not None for i in (-1, 0, 1)
        }
        for joined in range(1, rev + 1):
            for cap in thresholds:
                observed = feed.witness(p, sku, joined, cap, "continuous")
                same(observed, witness(prices, joined, cap), "cart witness")
                result["checks"] += 1
        if sku != "OW-G":
            result["eligible"] += int(witness(prices, 1, prices[0]) is not None)
    return result
