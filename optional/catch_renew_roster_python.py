"""Strict offline checks for two Python SDK trials. No SDK or live host required."""

import hashlib
import json
from pathlib import Path

from . import catch_renew_roster_app as builder

ROOT = Path(__file__).resolve().parents[1]
ROUNDS = ("2025-11-25", "2026-07-28")
STEPS = (
    ("start", ""),
    ("gap", "B"),
    ("backfill", "AB"),
    ("unwatched", "AB"),
    ("absent", "B"),
    ("restored", "AB"),
    ("broken", None),
    ("recovered", "AB"),
    ("fee", "A"),
    ("revoke", ""),
    ("restart", "C"),
    ("expiry", ""),
)
OUT = ROOT / "results/measured/catch-renew-roster-python.json"
PIN = "96e078013467064bc2b940b38db5b97522ab0fe6b349b3515bddfebafdc2305c"


def need(ok):
    if not ok:
        raise ValueError("unexpected Python MCP observation")


def sha(data):
    return hashlib.sha256(data).hexdigest()


def unique(pairs):
    doc = dict(pairs)
    need(len(pairs) == len(doc))
    return doc


def read(path, pin):
    raw = path.read_bytes()
    need(sha(raw) == pin)
    return json.loads(raw, object_pairs_hook=unique)


def exact(a, b):
    need(
        json.dumps(a, sort_keys=True, allow_nan=False)
        == json.dumps(b, sort_keys=True, allow_nan=False)
    )


def provenance(data, *, pulse=False, package=builder.package):
    stem = "catch-renew-roster-python" + ("-pulse" if pulse else "")
    extra = {"base"} if pulse else set()
    need(set(data) == {"app", "client", "sdk", "plan", "python", "trials"} | extra)
    need(data["app"] == sha(package()))
    need(data["plan"] == sha((ROOT / "research" / f"{stem}-plan.ko.md").read_bytes()))
    source = ROOT / "optional" / (stem.replace("-", "_") + "_live.py")
    need(data["client"] == sha(source.read_bytes()))
    if pulse:
        need(
            data["base"]
            == sha((source.parent / "catch_renew_roster_python_live.py").read_bytes())
        )
    need(data["python"] == "3.12.13" and data["sdk"] == "2.4.1")
    need(tuple(t["protocol"] for t in data["trials"]) == ROUNDS)


def analyze(trial):
    need(set(trial) == {"steps", "base", "third", "protocol"})
    base, third = trial["base"], trial["third"]
    steps = trial["steps"]
    need(len(steps) == len(STEPS))
    need(type(base) is type(third) is int and 0 < base <= third < base + 14999)
    deadline = steps[-2]["since"] + 2750
    cutoff = deadline - 1000
    prices = {"A": 100000, "B": 99000, "C": 102000}
    last = base
    notices = 0
    for row, (stage, products) in zip(steps, STEPS, strict=True):
        need(set(row) == {"name", "since", "events", "read", "done", "body"})
        need(row["name"] == stage)
        start, events, read_at, done = (
            row[k] for k in ("since", "events", "read", "done")
        )
        need(all(type(x) is int for x in [start, read_at, done, *events]))
        need(last <= start <= read_at <= done)
        if stage == "gap":
            need(last <= third <= start)
        if stage == "unwatched":
            need(read_at - start >= 420)
        if stage == "restart":
            need(done < cutoff)
        if stage == "expiry":
            need(start == last and read_at >= deadline)
        signal = stage not in ("start", "unwatched", "restart")
        need(len(events) == int(signal))
        if signal:
            need(start <= events[0] <= read_at)
            notices += 1
            if stage == "expiry":
                need(cutoff <= events[0] < deadline)
        if products is None:
            exact(row["body"], {"error": -32603})
        else:
            items = [
                {
                    "sku": sku,
                    "revision": 3,
                    "total": prices[sku],
                    "until": deadline if sku == "C" else third + 30001,
                }
                for sku in products
            ]
            need(all(done + 1000 < x["until"] for x in items))
            exact(
                row["body"],
                {"status": "check" if products else "empty", "items": items},
            )
        last = done
    return {
        "reads": len(steps),
        "notices": notices,
        "expiry_delay_ms": events[0] - cutoff,
    }


def verified():
    data = read(OUT, PIN)
    provenance(data)
    return {t["protocol"]: analyze(t) for t in data["trials"]}


def verified_guard():
    from .catch_renew_roster_kit import guarded

    data = read(
        OUT.with_name("catch-renew-roster-python-guard.json"),
        "2bb6a0b65e68b7a9f80193f8eaf321fe8eb844129062b8aef2f99d7513424ef6",
    )
    provenance(data, package=guarded)
    return {t["protocol"]: analyze(t) for t in data["trials"]}


if __name__ == "__main__":
    print(verified())
    print(verified_guard())
