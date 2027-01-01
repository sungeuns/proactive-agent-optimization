"""Race two scheduled publishers at one synthetic merchant and check one shared coupon."""

import sys
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict
from unittest.mock import patch

from tools import lantern_board as board

from . import lantern_board_shop as shop
from . import lantern_window_run as prior
from .lantern_board_shop import command, fetch, lab, millis, require
from .lantern_window_run import Subscription, run, sha

PLAN = "research/lantern-board-plan.ko.md"
LANES = ("page-plain", "page-marked", "item-plain", "item-marked")
WRITERS = ("woo", "post")


def sources():
    return prior.sources() | {
        f: sha(f)
        for f in (
            PLAN,
            shop.PHP,
            "optional/lantern_board_shop.py",
            "optional/lantern_board_run.py",
            "tools/lantern_board.py",
        )
    }


def cases(writer):
    require(writer in WRITERS, "Unexpected writer")
    cases = [(n, rank, 4, "sale") for rank in range(3) for n in (1, 10, 100, 442)]
    cases.extend((442, rank, 12, "sale") for rank in range(3))
    if writer == "woo":
        cases.extend(
            (10, 1, 4, kind) for kind in ("omit", "denied", "shipping", "revoked")
        )
    for j, (n, rank, life, kind) in enumerate(cases):
        yield {
            "writer": writer,
            "n": n,
            "position": ("first", "middle", "last")[rank],
            "pos": (0, n // 2, n - 1)[rank],
            "kind": kind,
            "life": life,
            "first": "page" if (j + WRITERS.index(writer) + rank) % 2 else "item",
            "marked": bool((j + WRITERS.index(writer)) % 2),
            "delay": 500 if life == 4 else 5000,
        }


def watch_for(item, start, case):
    country = "JP" if case["kind"] == "shipping" else "KR"
    address = lab.h.lab.address(country)
    return Subscription(
        "local",
        item["id"],
        item["sku"],
        country,
        address["state"],
        address["postcode"],
        lab.TARGET,
        start,
        start + 60000,
    )


def forms(html):
    bare = html.replace(' data-ow-code=""', "").replace(" data-ow-code", "")
    return {False: bare, True: bare.replace("<strong>", "<strong data-ow-code>")}


def content(key, source, initial, log):
    if key == "page":
        return source.body("local", log["path"], True, log["data"])
    product = log["data"]
    html = product["short_description"]
    require(product == {**initial, "short_description": html}, "Product drift")
    return html


def lookup(client, case, watch, source, initial):
    reads = {}
    lanes = {}
    allowed = case["kind"] != "revoked"
    order = ("page", "item") if case["first"] == "page" else ("item", "page")
    for key in order:
        if allowed:
            reads[key] = fetch(client, source, key)
            html = content(key, source, initial, reads[key])
        else:
            html = ""
        for marked, copy in forms(html).items():
            at = millis()
            choice = board.find(watch, copy, at, marked=marked, permitted=allowed)
            name = key + ("-marked" if marked else "-plain")
            lanes[name] = {"at": at, "choice": choice, "send": None}
    return reads, lanes


def trial(ask, client, case, displays, pool):
    source = shop.clear(ask, client)
    initial = {key: fetch(client, source, key) for key in ("item", "page")}
    item = initial["item"]["data"]
    require(
        item["id"] == client.pid
        and item["sku"] == lab.SKU
        and not item["short_description"]
        and not initial["page"]["data"]["content"]["rendered"],
        "Registration",
    )
    watch = watch_for(item, initial["item"]["start"], case)
    grant = {"start": watch.start, "until": watch.until, "zone": watch.country}
    kind = case["kind"]
    issue = command(
        ask, client, "issue", n=case["n"], life=case["life"], denied=kind == "denied"
    )
    truth = lab.quote(client, issue["code"], grant, issue["end"])
    require(
        truth["total"] == {"shipping": 109200, "denied": None}.get(kind, lab.TARGET),
        "Reference total",
    )
    when = millis() + 500
    params = {k: case[k] for k in ("writer", "pos", "marked")}
    tasks = {
        key: pool.submit(
            command, ask, client, key, when=when, omit=kind == "omit", **params
        )
        for key in ("items", "page")
    }
    time.sleep(max(0, (when + case["delay"] - millis()) / 1000))
    logs, lanes = lookup(client, case, watch, source, item)
    quote, trace = prior.display(*displays, lanes, client, grant)
    if any(trace.values()):
        gold = run.calibrate(*displays, issue["code"])
    for k, lane in lanes.items():
        samples = trace[k]
        if samples:
            lane["first"], lane["ms"] = run.longest(
                samples, gold[k], issue["end"] * 1000
            )
            lane["different"] = any(
                px not in (gold[k], displays[1][k]) for _, px in samples
            )
        else:
            lane.update(first=None, ms=0, different=False)
    edits = {k: v.result() for k, v in tasks.items()}
    after = {key: fetch(client, source, key) for key in ("item", "page")}
    alt = command(ask, client, "alternate", when=0, omit=kind == "omit", **params)
    opposite = fetch(client, source, "page")
    return {
        "case": case,
        "source": asdict(source),
        "initial": initial,
        "issue": issue,
        "truth": truth,
        "when": when,
        "edits": edits,
        "reads": logs,
        "lanes": lanes,
        "quote": quote,
        "after": after,
        "alternate": alt,
        "opposite": opposite,
    }


def measure(writer):
    hashes = sources()
    rows = []
    with (
        shop.shop() as (ask, versions, client, setup),
        patch.object(run, "MODES", LANES),
        run.desktops() as displays,
        ThreadPoolExecutor(2) as pool,
    ):
        print(writer, "ready", flush=True)
        for case in cases(writer):
            row = trial(ask, client, case, displays, pool)
            rows.append(row)
            print(
                writer,
                case["kind"],
                case["n"],
                case["pos"],
                case["delay"],
                [v["us"] for v in row["edits"].values()],
                [k for k, v in row["lanes"].items() if v["ms"] >= 500],
                flush=True,
            )
        require(hashes == sources(), "Source drift")
        return {
            "writer": writer,
            "setup": setup,
            "versions": versions,
            "sources": hashes,
            "requests": client.count,
            "orders": ask("orders")["count"],
            "rows": rows,
        }


if __name__ == "__main__":
    for name in sys.argv[1:]:
        prior.res.exp.clock.keep(measure(name))
