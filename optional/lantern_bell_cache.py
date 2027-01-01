"""Recheck PriceBuddy's public and internal read paths without a live server."""

import argparse
import json
from pathlib import Path
from unittest.mock import patch

from . import lantern_tag_cache as original
from .lantern_tag_cache import RATES, ROOT, digest, need, pages, terms

PHP = ROOT / "optional/lantern_bell_cache.php"
PLAN = ROOT / "research/lantern-bell-cache-plan.ko.md"
FILE = ROOT / "results/measured/lantern-bell-cache.json"
ARMS = ("default", "minute", "sometimes", "always", "target")
OFFER = (0, 1, 1, 1, 1, 0, 0, 2, 2, 2, 2, 0, 0)


def script(mode):
    output = []
    for i, offer in enumerate(OFFER):
        op = "fetch"
        if i and (mode == "always" or (mode == "sometimes" and i % 2 == 1)):
            op = "force"
        elif mode == "target" and i and offer != OFFER[i - 1]:
            op = "evict"
        elif i == 1:
            op = "widget"
        output.append([10 * i, offer, op])
    return {"mode": mode, "steps": output}


def setup():
    return {
        "plan": digest(PLAN.read_bytes()),
        "php": digest(PHP.read_bytes()),
        "fixture": digest(
            terms.encode([original.PROFILE, pages(), [script(k) for k in ARMS]])
        ),
        "helper": digest(Path(original.__file__).read_bytes()),
    }


DUE = [
    (0, 0),
    (10, 2),
    (20, 2),
    (300, 2),
    (310, 2),
    (600, 0),
    (610, 0),
    (900, 1),
    (910, 1),
    (1200, 0),
    (1210, 0),
]
CADENCE = [(0, 0)] + [
    (i, 2 if i < 600 else 1 if 900 <= i < 1200 else 0) for i in range(10, 1211, 60)
]
FOLLOW = FILE.with_name("lantern-bell-cache-due.json")
PHP2 = PHP.with_name("lantern_bell_cache_due.php")
PLAN2 = PLAN.with_name("lantern-bell-cache-due-plan.ko.md")


def scenario(mode, due):
    return (
        {"mode": mode, "steps": [], "due": CADENCE if due == 2 else DUE}
        if due
        else script(mode)
    )


def collect(due):
    from . import lantern_bridge_run as lab

    signature = original.installed(lab)
    data = {"setup": setup(), "source": signature, "arms": []}
    if due:
        data["due"] = [
            digest(PHP2.read_bytes()),
            digest(
                (
                    PLAN2.with_name("lantern-bell-cache-cadence-plan.ko.md")
                    if due == 2
                    else PLAN2
                ).read_bytes()
            ),
            digest(terms.encode(CADENCE if due == 2 else DUE)),
        ]
    for mode in ARMS[:2] if due else ARMS:
        with (
            patch.object(original, "PHP", PHP2 if due else PHP),
            patch.object(original, "part", return_value=scenario(mode, due)),
        ):
            (result,) = original.run_driver(lab, "database", signature, True)
        data["arms"].append(result)
        print(mode, result["final"], flush=True)
    return data


FILES = [FILE, FOLLOW, FILE.with_name("lantern-bell-cache-cadence.json")]
PINS = [
    "f3a21d66047ec26309a2a323adbd2a951dab2d3d4206738705db15918f07304d",
    "9c8db62aeedd9c62c5aa6bcf6b8279a1aefe9825c9bffec193b87597ac1aebab",
    "76623c4b84a0f41dddedb6210f87491c8f481df1cccc1004d30350352c27fa22",
]


def load(which=0):
    raw = FILES[which].read_bytes()
    need(digest(raw) == PINS[which])
    return json.loads(raw)


def verify(doc, which):
    need(doc["setup"] == setup())
    bodies = [digest(p.encode()) for p in pages()]
    seq = DUE if which == 1 else CADENCE
    if which:
        plan = (
            PLAN2
            if which == 1
            else PLAN2.with_name("lantern-bell-cache-cadence-plan.ko.md")
        )
        need(
            doc["due"]
            == [
                digest(PHP2.read_bytes()),
                digest(plan.read_bytes()),
                digest(terms.encode(seq)),
            ]
        )
    out = {}
    for arm, mode in zip(doc["arms"], ARMS[:2] if which else ARMS, strict=True):
        ttl = 1 if mode == "minute" else 720
        need(
            (arm["mode"], arm["ttl"], arm["php"], arm["laravel"])
            == (mode, ttl, "8.5.4", "13.47.0")
        )
        history = []
        notices = []
        requests = []
        expiry = 0
        due = None
        saved = None
        matched = 0
        price = None
        for step, row in zip(
            seq if which else script(mode)["steps"], arm["rows"], strict=True
        ):
            t, index = step[:2]
            live = RATES[index]
            if which:
                need(
                    row["at"] == t
                    and row["probe"] == [bodies[index]] * 2
                    and row["preview"] == list(live)
                )
                first = t == 0
                run = first or due is None or t >= due
                need(row["all"][0] == len(history) + int(first))
                if not first and run:
                    due = row["next"] - 1800000000
                    need(300 <= due - t <= 330)
                need(row["next"] == (None if due is None else due + 1800000000))
                op = "fetch"
            else:
                op = step[2]
                run = True
                need(
                    row["time"] == t
                    and row["op"] == op
                    and row["meta"] == [live[0], False, [bodies[index]]]
                )
                need(row.get("regenerated", False) == (t == 20))
            fetch = []
            if run:
                if op == "force" or op == "evict" or t >= expiry:
                    fetch = [bodies[index]]
                    requests.append(t)
                    if op != "force":
                        saved = live
                        expiry = t + ttl * 60
                received = live if op == "force" else saved
                total = sum(received)
                alerted = total <= 100000 and price != total
                if alerted:
                    notices.append(t)
                price = total
                history.append([price, alerted])
            matched += int(received == live)
            if which:
                need(row["all"][1] == (fetch if first else []))
                need(row["due"] == [len(history), [] if first else fetch])
                need(
                    row["current"] == [*received, price]
                    and row["alerts"] == len(notices)
                    and row["detail"] == price
                )
            else:
                need(row["fetch"] == fetch and row["detail"] == [price, t])
                need(
                    row["history"]
                    == [len(history), len(notices), alerted, *received, price]
                )
        need(arm["final"] == history[::-1])
        if which:
            need(arm["mixed"] == [97000, 0, bodies[1:3]])
        out[mode] = {
            "history": len(history),
            "requests": requests,
            "alerts": notices,
            "match": matched,
        }
    return out


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--measure", type=Path)
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--due", action="store_true")
    group.add_argument("--cadence", action="store_true")
    args = parser.parse_args()
    which = 2 if args.cadence else int(args.due)
    if args.measure:
        if args.measure.exists():
            parser.error("Use a new output path")
        doc = collect(which)
        print(verify(doc, which))
        with args.measure.open("xb") as f:
            f.write(terms.encode(doc) + b"\n")
    else:
        if which:
            parser.error("Offline verification includes every trial")
        for i in range(3):
            doc = load(i)
            need(doc["source"] == load(0)["source"])
            print(FILES[i].name, verify(doc, i))


if __name__ == "__main__":
    main()
