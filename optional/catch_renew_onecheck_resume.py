"""Verify a real read-only OpenClaw inbox after interruption between commit and display."""

import argparse
import json
import subprocess
from pathlib import Path
from unittest.mock import patch

from . import catch_renew_onecheck_host as host

ROOT = host.ROOT
lab = host.lab
need = lab.need
WORKER = Path(__file__).resolve().with_suffix(".cjs")
OUT = ROOT / "results/measured/catch-renew-onecheck-resume.json"
APPS = {**host.APPS, "inbox.py": ROOT / "tools/offerwatch_renew_onecheck_inbox.py"}
PIN = "ad523101542ec78c7073e650d43b4692904c7773a446462da497fddd0493e036"
# The new session must re-observe the same approvals exactly once per response.
PHASES = (
    (2, "recover", "ABC"),
    (2, "repeat", "ABC"),
    (3, "restart", "ABC"),
    (3, "revoked", "BC"),
    (3, "checked", "C"),
    (3, "replaced", ""),
    (3, "done", ""),
    (3, "damaged", ""),
    (3, "repaired", ""),
    (3, "live", "D"),
    (3, "expired", ""),
)


def sources():
    paths = [
        WORKER,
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


def verify(doc):
    need(set(doc) == {"sources", "host"})
    lab.exact(doc["sources"], sources())
    recorded = doc["host"]
    timing = recorded["expiry"]
    active, expired = timing["liveEnd"], timing["expiredStart"]
    host.stamps(1, active, 1800 - 25 - 1, 1800, expired)
    events = dict(zip("ABCD", ("H7", "H8", "H9", "H10"), strict=True))
    expected = [
        {
            "session": session,
            "phase": phase,
            "state": "hold" if phase == "damaged" else "ready",
            "items": [{"sku": "OW-" + k, "event": events[k]} for k in keys],
        }
        for session, phase, keys in PHASES
    ]
    lab.exact(
        recorded,
        {
            **host.EXPECTED,
            "sessions": 3,
            "uri": "offerwatch://local/inbox",
            "interrupted": {
                "code": 74,
                "checks": [
                    ["B", "won", 1],
                    ["C", "won", 1],
                    ["F", "rejected", 1],
                    ["A", "won", 1],
                ],
                "delivered": False,
            },
            "short": ["D", "won", 1],
            "delivered": ["D", "won", 1],
            "sameEvent": ["C", "done", 0],
            "expiry": {"liveEnd": active, "deadline": 1800, "expiredStart": expired},
            "reads": expected,
        },
    )
    return doc


def measure():
    sig = sources()
    raw = subprocess.check_output(
        sandbox(), env={}, stdin=subprocess.DEVNULL, timeout=45
    )
    data = json.loads(raw, object_pairs_hook=lab.unique)
    return verify({"sources": sig, "host": data})


def read():
    raw = OUT.read_bytes()
    doc = json.loads(raw, object_pairs_hook=lab.unique)
    need(lab.digest(raw) == PIN and lab.canonical(doc) == raw)
    return verify(doc)


def report(doc):
    return {"reads": len(doc["host"]["reads"]), **doc["host"]["expiry"]}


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
            print("Replay", report(measure()))
    print(lab.digest(OUT.read_bytes()), report(doc))


if __name__ == "__main__":
    main()
