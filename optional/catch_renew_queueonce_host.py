"""A real local OpenClaw checker exits before two independent presenters recover its work."""

import argparse
import json
import subprocess
from pathlib import Path
from unittest.mock import patch

from . import catch_renew_onecheck_host as host

ROOT = host.ROOT
lab = host.lab
need = lab.need
exact = lab.exact
WORKER = Path(__file__).resolve().with_suffix(".cjs")
OUT = ROOT / "results/measured/catch-renew-queueonce-host.json"
APPS = {
    **{key: path for key, path in host.APPS.items() if key != "shared.cjs"},
    "dispatch.py": ROOT / "tools/offerwatch_renew_queueonce.py",
    "queueonce.cjs": ROOT / "tools/offerwatch_renew_queueonce_openclaw.cjs",
}
PIN = "b26e63531d1c0ff8b311be40546a0f580941a362e85331ddae3dd00856992381"
ACCEPT = [292000, True, "accept"]
QUEUED = {"checks": [ACCEPT], "outcome": ["queued", 1, 0, 1, "none"]}
DONE = {"checks": [], "outcome": ["done", 1, 0, 0, "none"]}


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


def item(letter):
    return [{"sku": "OW-" + letter, "event": "shop-" + letter}]


def check_interruption(data):
    need(set(data) == {"reads", "checks", "outcome", "finished", "code", "displayed"})
    exact({k: data[k] for k in QUEUED}, QUEUED)
    exact(data["displayed"], False)
    exact(data["code"], 75)
    need(len(data["reads"]) == 2)
    host.stamps(host.inspect_calls(data["reads"], 700), data["finished"])


def race(data):
    need(set(data) == {"snapshots", "runs", "after"})
    exact(data["snapshots"], [item("A"), item("A")])
    exact(data["after"], [])
    need(len(data["runs"]) == 2)
    winner, loser = sorted(data["runs"], key=lambda r: len(r["sinks"]), reverse=True)
    for run in (winner, loser):
        need(
            set(run)
            == {"reads", "checks", "sinks", "verification", "outcome", "finished"}
        )
        host.stamps(host.inspect_calls(run["reads"]), run["finished"])
    exact(winner["outcome"], ["won", 1, 0, 1, "returned"])
    exact(winner["checks"], [ACCEPT])
    (check,) = winner["verification"]
    start, end, until = check
    first, second = winner["reads"]
    (display,) = winner["sinks"]
    host.stamps(first[1], start, end, second[0], second[1], display, winner["finished"])
    host.stamps(display + 1, until)
    need(end - start >= 295 and 0 < until - start <= 2600)
    waits = loser["outcome"][2]
    need(type(waits) is int and waits >= 1)
    exact(loser["outcome"], ["done", waits + 1, waits, 0, "none"])
    need(len(loser["reads"]) == waits + 1 and loser["reads"][0][1] <= end)
    for key in ("verification", "checks", "sinks"):
        exact(loser[key], [])
    return display


def finish(letter, state, check=ACCEPT, display="none"):
    return {
        "reads": 2 if state == "won" else 1,
        "checks": [check] if check else [],
        "sinks": ["OW-" + letter] if display in ("returned", "unconfirmed") else [],
        "outcome": [state, 1, 0, int(check is not None), display],
    }


def case(letter, final, *, replay=False, replace=False):
    result = {"initial": QUEUED, "before": item(letter), "final": final, "after": []}
    if replay:
        result["replay"] = finish(letter, "done", None)
    if replace:
        result.update(
            newer=QUEUED,
            newerDisplay=finish(letter, "won", display="returned"),
            newerAfter=[],
        )
    return result


def expiry(data):
    (read,) = data["reads"]
    live, requested, completed = data["live"], data["requested"], data["completed"]
    host.stamps(1, live, *read, requested, 1799, 1800, completed)
    need(live + 25 < 1800)
    exact(
        data,
        {
            "initial": QUEUED,
            "before": item("G"),
            "live": live,
            "requested": requested,
            "aborted": True,
            "completed": completed,
            "reads": [read],
            "outcome": ["timeout", 1, 0, 1, "none"],
            "after": [],
        },
    )


def summary(data):
    check_interruption(data["interrupted"])
    shown = race(data["race"])
    expiry(data["expiry"])
    expected = {
        **host.EXPECTED,
        "sessions": 3,
        "spent": DONE,
        "withdraw": case("B", finish("B", "stale")),
        "fee": case(
            "C",
            finish("C", "rejected", [292001, True, "reject"]),
            replay=True,
            replace=True,
        ),
        "changedCost": case("D", finish("D", "stale")),
        "afterCommit": case("E", finish("E", "won", display="skipped"), replay=True),
        "promo": case("F", finish("F", "rejected", [292000, False, "reject"])),
        "failedDisplay": case(
            "H", finish("H", "won", display="unconfirmed"), replay=True
        ),
        "displays": ["OW-A", "OW-C"],
    }
    exact(
        {k: v for k, v in data.items() if k not in ("race", "interrupted", "expiry")},
        expected,
    )
    runs = data["race"]["runs"]
    return {
        "queue_after_due_ms": data["interrupted"]["finished"] - 700,
        "race_listed": sum(map(len, data["race"]["snapshots"])),
        "race_verifications": sum(len(r["checks"]) for r in runs),
        "race_grants": sum(r["outcome"][0] == "won" for r in runs),
        "race_callbacks": sum(len(r["sinks"]) for r in runs),
        "race_waits": sum(r["outcome"][2] for r in runs),
        "race_callback_ms": shown,
        "expired_check_ms": data["expiry"]["requested"],
        "expired_list_ms": data["expiry"]["completed"],
    }


def verify(doc):
    need(set(doc) == {"sources", "host", "summary"})
    exact(doc["sources"], sources())
    exact(doc["summary"], summary(doc["host"]))
    return doc


def measure():
    sig = sources()
    raw = subprocess.check_output(
        sandbox(), env={}, stdin=subprocess.DEVNULL, timeout=45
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
