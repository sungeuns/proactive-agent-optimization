"""One isolated OpenClaw extraction, eight local cart policies and real screens."""

import argparse
import json
import shutil
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from pathlib import Path

from optional.announcement_panel import STYLES, document, read
from optional.native_trials import publish
from tools.public_time import documents
from tools.sale_times import parse_time

from .fresh_buyer import KEYS
from .fresh_origin import process, rpc
from .prices import require
from .probe import ROOT, seed
from .reader import SKU
from .screen import Session
from .start_trial import stamp, trial

REPORT = ROOT / "results/woo-excerpt.json"
LANES = ("plain", "markup", "time", "language", "utc", "stamp", "short", "negotiated")
INDEX = (0, 2, 1, 0, 3, 4, 5, 6)
CASES = tuple(
    ("aligned", layout, n, n)
    for layout, offsets in (
        ("simple", (2, 11)),
        ("paired", (5, 8)),
        ("boxed", (5, 11)),
        ("front", (11, 2)),
        ("buried", (5, 8)),
    )
    for n in offsets
) + tuple(
    (case, "simple", ad, actual)
    for case, ad, actual in (
        ("late", 5, 9),
        ("early", 9, 5),
        ("shipping", 5, 5),
        ("revoked", 5, 5),
    )
)


def sources(layout, when):
    items = [(SKU, stamp(when))]
    if layout != "simple":
        items.insert(0, ("S", stamp(when + 3600)))
    pair = documents({"sku": SKU, "validFrom": stamp(when)})
    return [document(items, style, layout) for style in STYLES] + [
        pair["notice.html"],
        pair,
    ]


def plan(samples, origin):
    schedule = {}
    for k, i in zip(KEYS, INDEX, strict=True):
        data = samples[i]["results"]["text"]
        when = (
            None
            if data["truncated"] is not False
            else read(data["text"], broad=k == "d", sku=SKU)
        )
        delta = int(parse_time(when).timestamp()) - origin if when else -1
        schedule[k] = (
            [2550, 8550] if delta < 0 else [delta * 1000 + t for t in (550, 2550)]
        )
    return schedule


def persist(root):
    payload = json.load(sys.stdin)
    origin = payload["origin"]
    schedule = plan(payload["samples"], origin)
    for k, times in schedule.items():
        (root / k / "lookups.json").write_text(
            json.dumps({"origin": origin, "times": times})
        )
    print(json.dumps(schedule))


def prepare(worker, tmp, spec, origin):
    _, layout, ad, _ = spec
    data = rpc(worker, sources(layout, origin + ad))
    require(data["samples"][-1]["media"] == "text/markdown", "Negotiation drift")
    schedule = json.loads(
        subprocess.check_output(
            [sys.executable, "-B", "-m", "optional.woo.excerpt_trial", tmp, "--plan"],
            input=json.dumps({"samples": data["samples"], "origin": origin}).encode(),
            cwd=ROOT,
            timeout=10,
        )
    )
    return data, schedule


def run(save):
    from .runtime import store

    with (
        store(bytecode=True) as ask,
        ExitStack() as stack,
        ThreadPoolExecutor(10) as pool,
    ):
        product = seed(ask)
        screens = Session(stack)
        worker = stack.enter_context(
            process(
                [
                    "node",
                    "optional/fetch_announcements.cjs",
                    shutil.which("openclaw"),
                    "--stream",
                ]
            )
        )
        rpc(worker, sources("buried", 2051222400))
        data = {"lanes": LANES, "versions": ask("versions"), "trials": []}
        for spec in CASES:
            row = trial(
                ask,
                product,
                screens,
                pool,
                spec,
                reader=lambda tmp, public, origin: prepare(worker, tmp, public, origin),
            )
            data["trials"].append(row)
            print(
                spec,
                " ".join(
                    k + ":" + r["score"]["outcome"] for k, r in row["screens"].items()
                ),
                flush=True,
            )
            screens.screens.append(screens.screens.pop(0))
            if save:
                publish(
                    ROOT / "artifacts/excerpt-progress.json", json.dumps(data).encode()
                )
        data["orders"] = ask("orders")["count"]
        require(data["orders"] == 0, "Unexpected order")
        if save:
            publish(
                REPORT,
                (
                    json.dumps(
                        data, ensure_ascii=False, sort_keys=True, separators=(",", ":")
                    )
                    + "\n"
                ).encode(),
            )
        return data


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", nargs="?", type=Path)
    parser.add_argument("--save", action="store_true")
    parser.add_argument("--plan", action="store_true")
    args = parser.parse_args()
    if args.plan:
        persist(args.root)
    else:
        run(args.save)
