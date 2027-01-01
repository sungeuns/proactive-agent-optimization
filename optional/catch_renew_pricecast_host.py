"""Verify the isolated account-level price stream comparison and interruption trace."""

import argparse
import json
import subprocess
from pathlib import Path
from unittest.mock import patch

from . import catch_renew_onecheck_host as host
from . import catch_renew_pricecast_host_seller as seller
from . import catch_renew_queueonce_host as queue

ROOT = host.ROOT
lab = host.lab
need = lab.need
exact = lab.exact
WORKER = Path(__file__).resolve().with_suffix(".cjs")
OUT = ROOT / "results/measured/catch-renew-pricecast-host.json"
APPS = {
    **queue.APPS,
    "group.py": ROOT / "tools/offerwatch_renew_freshgroup.py",
    "freshgroup.cjs": ROOT / "tools/offerwatch_renew_freshgroup_openclaw.cjs",
    "cast.py": ROOT / "tools/offerwatch_renew_pricecast.py",
    "pricecast.cjs": ROOT / "tools/offerwatch_renew_pricecast_openclaw.cjs",
    "seller.py": Path(seller.__file__).resolve(),
}
PIN = "15122a60f4dc161cb57cb693464177c8f8726930d173c7331d68801db6d0310a"
PRICES = (
    (120000, 100000),
    (100000, 100000),
    (99999, 100000),
    (96000, 90000),
    (102000, 90000),
    (95000, 91000),
    (94000, 91000),
    (130000, 91000),
    (94000, 90000),
    (None, 100000),
    (90000, 89000),
    (125000, 89000),
    (94000, 101000),
    (120000, 91000),
    (100000, 90000),
    (99500, 90000),
)
WINS = {1: {2, 6, 9, 13, 15}, 2: {3, 6, 9, 13, 16}, 3: {9, 13}, 4: {4, 9, 11, 15}}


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


def events():
    states = []
    shown = []
    for r, prices in enumerate(PRICES, 1):
        row = []
        for account, wins in WINS.items():
            if r in wins:
                row.append("won")
                shown.append([r, account, prices[int(account == 4)]])
            elif r == 1 or (account == 3 and r == 7):
                row.append("baseline")
            elif account == 3 and r in (5, 6):
                row.append("inactive")
            else:
                row.append("quiet")
        states.append(row)
    return states, shown


def check_displays(actual, expected):
    exact([row[:3] for row in actual], expected)
    for row in actual:
        need(len(row) == 4)
        host.stamps(0, row[3], 2999)


def compare(data, until):
    need(set(data) == {"frames", "direct", "stream"})
    previous = None
    for revision, (entry, prices) in enumerate(
        zip(data["frames"], PRICES, strict=True), 1
    ):
        at, whole, compact = entry
        current = (revision, at, *prices)
        start, event = seller.issue(until, previous, current)
        exact([whole, compact], [len(start), len(event)])
        previous = current
    states, shown = events()
    full = sum(row[1] for row in data["frames"])
    diff = sum(row[2] for row in data["frames"])
    for name, requests, frames, size in (
        ("direct", 64, 64, 4 * full),
        ("stream", 1, 16, diff),
    ):
        actual = data[name]
        check_displays(actual["shown"], shown)
        exact(
            actual,
            {
                "requests": requests,
                "frames": frames,
                "bytes": size,
                "reads": 3 * len(shown),
                "shown": actual["shown"],
                "states": states,
            },
        )
    return full


def faults(data):
    check_displays(data["shown"], [[107, 1, 97000], [113, 1, 99000]])
    host.stamps(3000, data["silence"])
    exact(
        data,
        {
            "events": [
                ["partial", "waiting", "waiting", "none"],
                ["closed", "hold", "hold", "none"],
                ["entry", "ready", "baseline", "none"],
                ["over", "ready", "quiet", "none"],
                ["gap", "hold", "hold", "none"],
                ["blocked", "hold", "hold", "none"],
                ["restart", "ready", "baseline", "none"],
                ["rise", "ready", "quiet", "none"],
                ["recovery", "ready", "won", "returned"],
                ["duplicate", "hold", "hold", "none"],
                ["rollback", "hold", "hold", "none"],
                ["wrongZone", "hold", "hold", "none"],
                ["sameAnchor", "ready", "baseline", "none"],
                ["beforeSilence", "ready", "quiet", "none"],
                ["keepDoesNotRenew", "hold", "hold", "none"],
                ["afterSilence", "ready", "baseline", "none"],
                ["renewed", "ready", "quiet", "none"],
                ["withdrawBeforeDisplay", "ready", "won", "skipped"],
                ["rejoin", "ready", "baseline", "none"],
                ["newDiscount", "ready", "won", "returned"],
                ["broken", "hold", "hold", "none"],
            ],
            "reads": 9,
            "shown": data["shown"],
            "silence": data["silence"],
            "repeat": "seen",
        },
    )


def summary(data):
    expected = {**host.EXPECTED, "sessions": 4}
    exact(
        {k: v for k, v in data.items() if k not in ("comparison", "faults", "until")},
        expected,
    )
    comp = data["comparison"]
    full = compare(comp, data["until"])
    faults(data["faults"])
    return {
        "direct_requests": comp["direct"]["requests"],
        "stream_requests": comp["stream"]["requests"],
        "direct_bytes": comp["direct"]["bytes"],
        "one_full_per_revision_bytes": full,
        "stream_bytes": comp["stream"]["bytes"],
        "displays_each": len(comp["stream"]["shown"]),
        "mcp_reads_each": comp["stream"]["reads"],
        "fault_steps": len(data["faults"]["events"]),
        "max_local_lag_ms": max(r[3] for r in comp["stream"]["shown"]),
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
