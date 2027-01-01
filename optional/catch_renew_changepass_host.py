"""Trace seller evidence through the isolated OpenClaw QueueOnce display path."""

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
OUT = ROOT / "results/measured/catch-renew-changepass-host.json"
APPS = {
    **queue.APPS,
    "change.py": ROOT / "tools/offerwatch_renew_changepass.py",
    "changepass.cjs": ROOT / "tools/offerwatch_renew_changepass_openclaw.cjs",
}
PIN = "982bd900cb94aff28d4da984f9ec0d4f5c5b0dbd38692372ce78c3ea9b24b6b8"
WATCH = [f"OW-{i:02d}" for i in (*range(1, 32), 64)]
CHANGED = ["OW-03", "OW-64"]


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


def cases(age):
    host.stamps(3000, age)
    matched = ["matched", 1]
    changed = ["matched", 0]
    fallback = ["fallback", 0]
    rejected = ["live", ["reject"], "rejected", "none", 0, 1, 0]
    return {
        **{
            k: {"plan": fallback, "first": rejected}
            for k in ("gap", "scope", "missing")
        },
        **{k: {"plan": matched, "first": rejected} for k in ("drift", "private")},
        "delay": {"age": age, "plan": matched, "first": rejected},
        "noReceipt": {
            "plan": matched,
            "first": ["live", ["accept"], "won", "returned", 1, 2, 0],
        },
        "revoke": {
            "plan": changed,
            "first": ["live", ["accept"], "stale", "none", 0, 1, 0],
        },
        "during": {
            "plan": changed,
            "first": ["live", ["accept"], "retry", "none", 0, 1, 1],
            "next": rejected,
        },
        "late": {
            "plan": matched,
            "first": ["reuse", [], "won", "skipped", 0, 2, 0],
            "next": ["none", [], "done", "none", 0, 1, 0],
        },
        "dishonest": {"untrustedReuse": ["OW-01"], "plan": fallback, "first": rejected},
    }


def arm(elapsed, selective):
    host.stamps(1, elapsed)
    return {
        "reads": 63,
        "live": CHANGED if selective else WATCH,
        "reused": [k for k in WATCH if k not in CHANGED] if selective else [],
        "shown": [k for k in WATCH if k != "OW-03"],
        "rejected": ["OW-03"],
        "snapshots": 65 if selective else 0,
        "elapsed": elapsed,
    }


def summary(data):
    comparison = data["comparison"]
    direct = comparison["direct"]
    filtered = comparison["filtered"]
    age = data["cases"]["delay"]["age"]
    exact(
        data,
        {
            **host.EXPECTED,
            "sessions": 3,
            "initial": {"checks": 64, "reads": 64},
            "comparison": {
                "positions": 64,
                "history": [[0, 3], [0, 2], [1, 3], [1, 3]],
                "endpoint": ["OW-03"],
                "mask": "8000000000000004",
                "planned": 30,
                "filtered": arm(filtered["elapsed"], True),
                "direct": arm(direct["elapsed"], False),
            },
            "cases": cases(age),
        },
    )
    return {
        "direct_live": len(direct["live"]),
        "filtered_live": len(filtered["live"]),
        "displayed_each": len(filtered["shown"]),
        "direct_ms": direct["elapsed"],
        "filtered_ms": filtered["elapsed"],
        "delayed_ms": age,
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
