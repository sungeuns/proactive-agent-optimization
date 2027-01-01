"""Replay a public WooCommerce snapshot through the installed OpenClaw tool."""

import argparse
import copy
import gzip
import hashlib
import json
import shutil
import subprocess

from tools.woo_list import Invalid, build, combine, encode, review, split
from tools.woo_watch import shortlist

from . import lean
from .probe import ROOT

REPORT = ROOT / "results/woo-list.json"
START = 1907557260
MARKET = "lab-kr"
WIDTH = 40


def prepare():
    stores = json.loads(lean.REPORT.read_bytes())["stores"]
    sizes = {}
    source = None
    for name, site in stores.items():
        pages = site["full"]["pages"]
        old = build(pages, MARKET, START, START + 60)
        if source is not None and old != source:
            raise ValueError("Shared current prices differ")
        source = old
        private = lean.watches([r[0] for r in old["items"]])
        actual = review(old, private, MARKET, START, 60)
        for path in ("full", "lean", "array_control"):
            records = site[path]["pages"]
            if (
                build(records, MARKET, START, START + 60) != old
                or shortlist(private, records) != actual
            ):
                raise ValueError("Changed candidate decisions")
        sizes[name] = {k: len(v) for k, v in actual.items()}
    # Deliberate changes in both directions, one pair in each public shard.
    pages = copy.deepcopy(stores["48"]["full"]["pages"])
    items = [r for p in pages for r in p]
    for j in range(0, len(items), WIDTH):
        window = items[j : j + WIDTH]
        changed_ids = set()
        for below, new in ((True, "90000"), (False, "79000")):
            product = next(
                r
                for r in window
                if r["is_in_stock"]
                and not r["is_on_backorder"]
                and (int(r["prices"]["price"]) <= 80000) == below
                and r["id"] not in changed_ids
            )
            changed_ids.add(product["id"])
            product["prices"]["price"] = new
    current = build(pages, MARKET, START + 60, START + 120)
    return source, current, sizes


def variants():
    old, new, _ = prepare()
    yield "all", {"old": old, "new": new}
    for i, (left, right) in enumerate(
        zip(split(old, WIDTH), split(new, WIDTH), strict=True)
    ):
        yield str(i), {"old": left, "new": right}


def lengths(pages):
    raw = [encode(p).encode() for p in pages]
    return {
        "body_bytes": sum(map(len, raw)),
        "gzip_bytes": sum(
            len(gzip.compress(p, compresslevel=lean.LEVEL, mtime=0)) for p in raw
        ),
    }


def collect():
    cli = shutil.which("openclaw")
    if not cli:
        raise RuntimeError("Install the pinned tool for a fresh replay")
    evidence = {}
    for label, pair in variants():
        command = ["node", ROOT / "optional/fetch_list.cjs", cli]
        data = json.loads(
            subprocess.check_output(command, input=encode(pair).encode(), timeout=90)
        )
        for entries in data["lanes"].values():
            for row in entries:
                doc = row.pop("payload")
                row["hash"] = digest(doc) if doc is not None else None
        evidence[label] = data
        print(label, "captured", flush=True)
    return evidence


def digest(doc):
    return hashlib.sha256(encode(doc).encode()).hexdigest()


def score(evidence):
    old, new, counts = prepare()
    private = lean.watches([r[0] for r in old["items"]])
    expected = [review(doc, private, MARKET, doc["observed"], 60) for doc in (old, new)]
    a, b = (set(x["confirm_cart"]) for x in expected)
    outcomes = {}
    pairs = dict(variants())
    if set(evidence) != set(pairs):
        raise ValueError("Missing price pages")
    for style, parts in (("one", ["all"]), ("split", [k for k in pairs if k != "all"])):
        outcomes[style] = {}
        for mode in ("default", "off", "short"):
            observed = []
            for i, now in enumerate((START, START + 60, START + 61)):
                found = []
                stats = {
                    "requests": 0,
                    "bytes": 0,
                    "truncated": 0,
                    "expired": 0,
                    "cached": 0,
                    "largest": 0,
                }
                for k in parts:
                    entry = evidence[k]["lanes"][mode][i]
                    stored = entry["cached"]
                    intended = pairs[k]["old" if not i else "new"]
                    sent = 0 if stored else len(encode(intended).encode())
                    if entry["requests"] != int(not stored) or entry["bytes"] != sent:
                        raise ValueError("Missing transfer evidence")
                    stats["requests"] += entry["requests"]
                    stats["bytes"] += sent
                    stats["cached"] += int(stored)
                    stats["largest"] = max(stats["largest"], entry["length"])
                    if entry["truncated"]:
                        if entry["hash"] is not None:
                            raise ValueError("Partial document accepted")
                        stats["truncated"] += 1
                        continue
                    seen = pairs[k]["old"] if stored else intended
                    if digest(seen) != entry["hash"]:
                        raise ValueError("Unknown response or cache history")
                    try:
                        review(
                            {name: v for name, v in seen.items() if name != "part"},
                            private,
                            MARKET,
                            now,
                            60,
                        )
                    except Invalid:
                        stats["expired"] += 1
                        continue
                    found.append(seen)
                if len(found) == len(parts):
                    doc = combine(found)
                    confirmed = review(doc, private, MARKET, now, 60)
                    if confirmed != expected[int(i > 0)]:
                        raise ValueError("Retrieval changed the local shortlist")
                    stats["qualified_for_cart"] = len(confirmed["confirm_cart"])
                else:
                    stats["qualified_for_cart"] = None
                observed.append(stats)
            outcomes[style][mode] = observed
    return {
        "counts": counts,
        "added": sorted(b - a),
        "removed": sorted(a - b),
        "one": lengths([old]),
        "split": lengths([pairs[k]["old"] for k in pairs if k != "all"]),
        "observations": outcomes,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--save", action="store_true")
    mode.add_argument("--check", action="store_true")
    args = parser.parse_args()
    if args.save:
        evidence = collect()
        REPORT.write_text(
            json.dumps({"evidence": evidence, "scores": score(evidence)}, indent=2)
            + "\n",
            encoding="utf8",
        )
    else:
        saved = json.loads(REPORT.read_bytes())
        if saved["scores"] != score(saved["evidence"]):
            raise SystemExit("Stale public prices replay")
