"""Replay actual fixed-ID Store API groups and a merchant .txt list through OpenClaw.

Each group is a separate WordPress REST dispatch. Catalog state is held fixed
within each pass. The second pass uses the same IDs after price and stock edits.
"""

import argparse
import hashlib
import json
import shutil
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor

from tools import woo_list, woo_watch
from tools.pack_woo import price_package

from .batch import panel
from .lean import body, sizes, watches
from .prices import ROOT, price, publish, require, stop

REPORT = ROOT / "results/woo-price-pages.json"
GROUPS = (1, 6, 7, 8, 25, 100)
CAP = 4096


def parts(rows, size):
    return [rows[j : j + size] for j in range(0, len(rows), size)]


def replay(pair):
    raw = subprocess.check_output(
        ["node", "optional/fetch_pages.cjs", shutil.which("openclaw")],
        input=json.dumps(pair).encode(),
        cwd=ROOT,
        timeout=90,
    )
    return json.loads(raw)


def summarize(pages, queries, reads):
    """Only a fully recovered sweep authorizes a whole-cohort comparison."""
    costs = sizes(pages)
    require(len(queries) == len(pages) == len(reads), "Page accounting mismatch")
    rows = [p if isinstance(p, list) else p["items"] for p in pages]
    counts = list(map(len, rows))
    ids = [
        item["id"] if isinstance(item, dict) else item[0]
        for group in rows
        for item in group
    ]
    require(
        len(ids) == 100 and ids == sorted(set(ids)) and all(counts), "Invalid cohort"
    )
    valid = []
    for i, result in enumerate(reads):
        require(
            result["sha256"] == costs["page_hashes"][i]
            and type(result["truncated"]) is bool
            and result["requests"] == 1
            and 0 < result["length"] <= CAP
            and queries[i] > 0,
            "Reader and store evidence disagree",
        )
        if not result["truncated"]:
            valid.append(i)
    return {
        "requests": len(pages),
        "queries": sum(queries),
        "bytes": costs["body_bytes"],
        "gzip": costs["gzip_bytes"],
        "complete_pages": len(valid),
        "items_on_complete_pages": sum(counts[i] for i in valid),
        "whole_cohort": len(valid) == len(pages),
    }


def collect(ask, ids, pool):
    # Keep all individual request work. Do not charge one 100-row GET then
    # pretend its SQL count scales linearly with the number of server calls.
    cohorts = {}
    sql = {}
    full = None
    for size in reversed(GROUPS):
        groups = parts(ids, size)
        replies = list(pool.map(lambda group: price(ask, "native", ids=group), groups))
        pages = [r["data"] for r in replies]
        for group, reply in zip(groups, replies, strict=True):
            require(
                reply["status"] == 200
                and reply["batches"] == 1
                and len(body(reply["data"])) == reply["bytes"]
                and [x["id"] for x in reply["data"]] == group,
                "Wrong native group",
            )
        if size == 100:
            (full,) = pages
        require(
            [body(p) for p in pages] == [body(p) for p in parts(full, size)],
            "Native grouped bytes changed",
        )
        sql[str(size)] = [r["queries"] for r in replies]
        cohorts[str(size)] = pages
        print("native", size, len(groups), sum(sql[str(size)]), flush=True)
    compact = price(ask, "read", plain=True)
    doc = compact["data"]
    require(
        compact["status"] == 200
        and compact["batches"] == 1
        and compact["media"] == "text/plain; charset=utf-8"
        and len(body(doc)) == compact["bytes"]
        and woo_list.build([full], "lab-kr", doc["observed"], doc["until"]) == doc,
        "Unpaired snapshot",
    )
    cohorts["text"] = [doc]
    sql["text"] = [compact["queries"]]
    pair = {"native": full, "prices": doc}
    agent = replay(pair)
    # The reader checks exact object equality on every untruncated page.
    # Rebuilding here therefore preserves each successfully returned value.
    require(
        agent["max_chars"] == CAP and set(agent["pages"]) == set(cohorts),
        "Missing reader group",
    )
    decisions = woo_watch.shortlist(watches(ids), [full])
    require(
        not decisions["unknown"]
        and decisions
        == woo_list.review(doc, watches(ids), "lab-kr", int(time.time()), 30),
        "Unexpected shortlist",
    )
    costs = {
        k: summarize(pages, sql[k], agent["pages"][k]) for k, pages in cohorts.items()
    }
    return {
        "pair": pair,
        "sql": sql,
        "reader": agent,
        "costs": costs,
        "decisions": decisions,
    }


def run():
    from .runtime import store

    release = price_package()
    with store(prices=True) as ask, ThreadPoolExecutor(max_workers=5) as pool:
        versions = ask("versions")
        ask("batch", seed=panel(48)[0])
        price(ask, "activate")
        ids = ask("watch", op="ids")[:100]
        require(len(set(ids)) == 100 and ids == sorted(ids), "Unexpected IDs")
        token = publish(ask, [w["sku"] for w in watches(ids)])
        before = collect(ask, ids, pool)
        require(price(ask, "mutate") == {"changed": 100}, "Missing edits")
        after = collect(ask, ids, pool)
        stop(ask, token)
        require(
            ask("orders")["count"] == 0 and release == price_package(), "Trial changed"
        )
    return {
        "plugin_sha256": hashlib.sha256(release).hexdigest(),
        "versions": versions,
        "before": before,
        "after": after,
        "orders": 0,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--save", action="store_true")
    args = parser.parse_args()
    report = run()
    if args.save:
        REPORT.write_text(
            json.dumps(report, separators=(",", ":")) + "\n", encoding="utf-8"
        )
    for phase in ("before", "after"):
        print(phase, report[phase]["costs"])
