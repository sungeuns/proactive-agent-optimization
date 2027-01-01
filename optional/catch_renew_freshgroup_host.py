"""Measure one shared public read with four independent OpenClaw device profiles."""

import argparse
import json
import subprocess
from pathlib import Path
from unittest.mock import patch

from . import catch_renew_onecheck_host as host
from . import catch_renew_queueonce_host as queue

ROOT = host.ROOT
lab = host.lab
need = lab.need
exact = lab.exact
WORKER = Path(__file__).resolve().with_suffix(".cjs")
OUT = ROOT / "results/measured/catch-renew-freshgroup-host.json"
APPS = {
    **queue.APPS,
    "freshgroup.cjs": ROOT / "tools/offerwatch_renew_freshgroup_openclaw.cjs",
}
PIN = "6bdafcfe233e97457b6bb00442a877aac10c74b403e3750b02717d42fe79282d"


def sources():
    paths = [
        WORKER,
        Path(queue.__file__),
        Path(host.__file__),
        Path(lab.__file__),
        ROOT / "optional/skill_openclaw.py",
        *APPS.values(),
    ]
    raw = Path(__file__).read_bytes()
    marker = f'PIN = "{PIN}"'.encode()
    need(raw.count(marker) == 1)
    return {
        "script": lab.digest(raw.replace(marker, b"PIN = " + bytes([34, 34]))),
        **{str(p.relative_to(ROOT)): lab.digest(p.read_bytes()) for p in paths},
    }


def sandbox():
    with patch.object(host, "WORKER", WORKER), patch.object(host, "APPS", APPS):
        return host.sandbox()


KEY = "store/north/11/base"
WIN = "won/returned"
NO = "rejected/none"
RETRY = "retry/none"
DONE = "done/none"
A = "1A=200000"
B = "3A=298000"
PAIR = ["1A", "3A"]


def arm(actual, outcomes, shown, calls, pending=(), reads=None):
    ms = actual["ms"]
    host.stamps(1, ms)
    if reads is None:
        reads = len(outcomes) + sum(code.startswith("won/") for _, code in outcomes)
    expected = {
        "ms": ms,
        "anonymous": len(calls),
        "reads": reads,
        "calls": sorted(calls),
        "outcomes": sorted(f"{buyer}/{state}" for buyer, state in outcomes),
        "shown": sorted(shown),
        "pending": list(pending),
    }
    if actual != expected:
        raise ValueError(
            {
                key: (actual.get(key), value)
                for key, value in expected.items()
                if actual.get(key) != value
            }
        )
    exact(actual, expected)


def original(doc, n=2, extra=False):
    need(
        set(doc) == ({"original", "first", "next"} if extra else {"original", "first"})
    )
    exact(doc["original"], {"reads": n, "checks": n})


def compare(data):
    shown = [
        "1A=200000",
        "1B=184000",
        "1C=196000",
        "2B=184000",
        "3A=298000",
        "3E=244000",
        "4A=102000",
        "4D=109000",
    ]
    accepted = {s[:2] for s in shown}
    ids = sorted(accepted | {"2A", "2D", "3C", "4E"})
    outcomes = [(k, WIN if k in accepted else NO) for k in ids]
    for name, count in (("direct", 12), ("shared", 1)):
        doc = data[name]
        original(doc, 12, name == "shared")
        arm(doc["first"], outcomes, shown, [KEY] * count)
        host.stamps(750, doc["first"]["ms"])
    arm(data["shared"]["next"], [(k, DONE) for k in ids], [], [])


def scenarios(cases):
    split = {
        "scope": "store2/north/11/base",
        "zone": "store/south/11/base",
        "seq": "store/north/12/base",
        "time": "store/north/11/earlier",
    }
    keys = set(split) | {
        "drift",
        "withdraw",
        "budget",
        "cancel",
        "failure",
        "timeout",
        "duplicate",
        "late",
        "wrongZone",
        "extra",
        "expired",
    }
    need(set(cases) == keys)

    def pair(left=WIN, right=WIN):
        return [("1A", left), ("3A", right)]

    for mode in sorted(keys):
        doc = dict(cases[mode])
        if mode == "timeout":
            exact(doc.pop("discarded"), 1)
        original(doc, extra=mode in ("late", "drift", "budget", "failure", "timeout"))
        first = doc["first"]
        if mode in split:
            shown = [A, B] if mode == "time" else [A]
            arm(
                first,
                pair(right=WIN if mode == "time" else NO),
                shown,
                [KEY, split[mode]],
            )
        elif mode in ("failure", "timeout", "wrongZone", "extra", "expired", "drift"):
            arm(first, pair(RETRY, RETRY), [], [] if mode == "expired" else [KEY], PAIR)
            if mode in ("failure", "timeout"):
                arm(doc["next"], pair(), [A, B], [KEY])
            if mode == "drift":
                arm(doc["next"], pair(NO, NO), [], ["store/north/12/new"])
        elif mode == "withdraw":
            arm(first, pair("stale/none"), [B], [KEY])
        elif mode == "budget":
            arm(first, pair(RETRY), [B], [KEY], ["1A"])
            arm(doc["next"], [("1A", NO)], [], [KEY])
        elif mode == "cancel":
            arm(first, pair("cancelled/none"), [B], [KEY], ["1A"])
        elif mode == "late":
            arm(first, pair("won/skipped"), [B], [KEY])
            arm(doc["next"], pair(DONE, DONE), [], [])
        elif mode == "duplicate":
            host.stamps(5, first["reads"])
            arm(first, [*pair(), ("1A", DONE)], [A, B], [KEY], reads=first["reads"])


def summary(data):
    expected = {
        **host.EXPECTED,
        "sessions": 4,
        "publicFields": ["at", "scope", "seq", "zone"],
        "size": 64,
    }
    exact(
        {k: v for k, v in data.items() if k not in ("direct", "shared", "cases")},
        expected,
    )
    compare(data)
    scenarios(data["cases"])
    direct, merged = data["direct"]["first"], data["shared"]["first"]
    return {
        "separate_requests": len(direct["calls"]),
        "merged_requests": len(merged["calls"]),
        "local_reads_each": merged["reads"],
        "shown_each": len(merged["shown"]),
        "separate_ms": direct["ms"],
        "merged_ms": merged["ms"],
        "cases": len(data["cases"]),
    }


def verify(doc):
    need(set(doc) == {"sources", "host", "summary"})
    exact(doc["sources"], sources())
    exact(doc["summary"], summary(doc["host"]))
    return doc


def measure():
    sig = sources()
    raw = subprocess.check_output(
        sandbox(), env={}, stdin=subprocess.DEVNULL, timeout=90
    )
    data = json.loads(raw, object_pairs_hook=lab.unique)
    return verify({"sources": sig, "host": data, "summary": summary(data)})


def read():
    raw = OUT.read_bytes()
    doc = json.loads(raw, object_pairs_hook=lab.unique)
    need(lab.digest(raw) == PIN and lab.canonical(doc) == raw)
    return verify(doc)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--capture", action="store_true")
    modes.add_argument("--replay", action="store_true")
    args = parser.parse_args()
    if args.capture:
        if OUT.exists():
            raise FileExistsError(OUT)
        doc = measure()
        with OUT.open("xb") as f:
            f.write(lab.canonical(doc))
    else:
        doc = read()
        if args.replay:
            print("Replay", measure()["summary"])
    print(lab.digest(OUT.read_bytes()), doc["summary"])


if __name__ == "__main__":
    main()
