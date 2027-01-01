"""Measure gzip bodies and estimate HTTP/1.1 framing on real seller/date cohorts."""

import argparse
import gzip
import hashlib
import json
import zlib
from itertools import groupby

from tools import lantern_latch_pulse as p
from tools import lantern_latch_pulse_wire as wire

from . import lantern_latch_pulse_field as field
from . import lantern_tag_panel as daily
from . import patrol_history as raw

OUT = field.OUT.with_name("lantern-latch-pulse-size.json")
PLAN = field.PLAN.with_name("lantern-latch-pulse-size-plan.ko.md")
PLAN_SHA = "30e0a60de49d7da3367ad6d4f500e1f45b96e02aeaaf68726ac387934bdec609"
PIN = "6f870cce513e998271ddd3791977bf755053b9dad6070714cb0209bcb17b035a"
SERIES = "Market"
DAY = 86400000
FIRST = 1704067200000
MODES = (
    "current",
    "original",
    "compact",
    "original_204",
    "compact_204",
    "compact_floor",
)
BLOCKS = ("init", "updates", "total")
SUMMARY = ("groups", "watches", "changes", "empty", "v1", "sparse", "dense")
MEASURES = (
    "requests",
    "cached",
    "no_content",
    "request_bytes",
    "response_headers",
    "gzip_bytes",
    "total_bytes",
)
STATUS = {200: "OK", 204: "No Content", 304: "Not Modified"}


def need(condition):
    if not condition:
        raise ValueError("Inconsistent grouped gzip observation")


def sizes():
    return dict.fromkeys(MEASURES, 0)


def empty():
    return dict.fromkeys(SUMMARY, 0) | {
        "modes": {mode: {block: sizes() for block in BLOCKS} for mode in MODES}
    }


def merge(dst, src):
    for k in MEASURES:
        dst[k] += src[k]


def combined(parts):
    summary = empty()
    for part in parts:
        for k in SUMMARY:
            summary[k] += part[k]
        for mode, blocks in part["modes"].items():
            for part_key, row in blocks.items():
                merge(summary["modes"][mode][part_key], row)
    return summary


def request(path, old):
    header = [f"GET {path} HTTP/1.1", "Host: 127.0.0.1:12345", "Accept-Encoding: gzip"]
    if old is not None:
        header.append("If-None-Match: " + old)
    return ("\r\n".join(header) + "\r\n\r\n").encode("ascii")


def response(n, status, body_length, tag=None, head=None):
    header = [f"HTTP/1.1 {status} {STATUS[status]}", f"X-Revision: {n}"]
    if tag:
        header.append("ETag: " + tag)
    if status == 200:
        need(body_length > 0)
        header += [
            "Content-Type: application/json",
            "Content-Encoding: gzip",
            f"Content-Length: {body_length}",
        ]
    else:
        need(body_length == 0)
    if head is not None:
        need(status == 204 and head[0] == n)
        header += [f"X-Observed-At: {head[1]}", f"X-Head: {head[2]}"]
    return ("\r\n".join(header) + "\r\n\r\n").encode("ascii")


def measure(row, n, length, *, old=None, tag=None, head=None):
    path = "/current" if tag else f"/changes?after={n - 1}"
    status = 200 if length else 304 if tag else 204
    need(not tag or ((old == tag) == (status == 304)))
    req = len(request(path, old))
    resp = len(response(n, status, length, tag, head))
    row["requests"] += 1
    row["cached"] += status == 304
    row["no_content"] += status == 204
    row["request_bytes"] += req
    row["response_headers"] += resp
    row["gzip_bytes"] += length
    row["total_bytes"] += req + resp + length


def compressed(doc):
    return len(gzip.compress(p.encode(doc), compresslevel=6, mtime=0))


def record(stats, tracks):
    """Each group has its own local aliases and current ETag sequence."""
    need(tracks and all(len(t) == 22 for t in tracks))
    names = [f"SKU{i:04d}" for i in range(len(tracks))]
    stats["groups"] += 1
    stats["watches"] += len(tracks)
    prior = {}
    tag = anchor = None
    for n in range(1, 23):
        prices = {sku: sum(row[n - 1]) for sku, row in zip(names, tracks, strict=True)}
        stamp = FIRST + (n - 1) * DAY
        head = p.checkpoint(SERIES, n, stamp, prices)
        block = "init" if n == 1 else "updates"
        rows = {m: states[block] for m, states in stats["modes"].items()}
        old = tag
        if prior != prices:
            tag = f'"{n}"'
        measure(
            rows["current"],
            n,
            compressed(prices) if old != tag else 0,
            old=old,
            tag=tag,
        )
        if n == 1:
            p.totals(prices)
            body = compressed(
                {"v": 1, "series": SERIES, "head": head, "prices": prices}
            )
            for mode in MODES[1:]:
                measure(rows[mode], n, body)
        else:
            changed = [[k, prior[k], prices[k]] for k in names if prices[k] != prior[k]]
            doc = {
                "v": 1,
                "series": SERIES,
                "base": anchor,
                "steps": [[n, stamp, changed, head[2]]],
            }
            packed = wire.pack(doc, prices)
            if packed["v"] == 2:
                need(wire.expand(packed, prior) == doc)
                stats[("sparse", "dense")[packed["steps"][0][2]]] += 1
            else:
                need(packed == doc)
                stats["v1"] += 1
            stats["changes"] += len(changed)
            stats["empty"] += not changed
            original = compressed(doc)
            compact = compressed(packed) if packed["v"] == 2 else original
            need(compact <= original)
            measure(rows["original"], n, original)
            measure(rows["compact"], n, compact)
            if changed:
                measure(rows["original_204"], n, original)
                measure(rows["compact_204"], n, compact)
                measure(rows["compact_floor"], n, compact)
            else:
                # 204 without a body is a model only. Validate against the observer.
                need(
                    head == p.checkpoint(SERIES, n, stamp, prior) and anchor[0] + 1 == n
                )
                measure(rows["original_204"], n, 0, head=head)
                measure(rows["compact_204"], n, 0, head=head)
                measure(rows["compact_floor"], n, 0)
        prior, anchor = prices, head


def finalize(stats):
    for blocks in stats["modes"].values():
        total = sizes()
        merge(total, blocks["init"])
        merge(total, blocks["updates"])
        blocks["total"] = total


def panel(rows, run):
    start, end = map(daily.day_number, raw.WINDOWS[int(run)])
    buckets = {k: empty() for k in field.SIZES}
    for tracks in field.enroll(daily.products(rows), start, end):
        size = next(k for k, v in field.SIZES.items() if field.fits(len(tracks), v))
        record(buckets[size], tracks)
    for stats in buckets.values():
        finalize(stats)
    return {"buckets": buckets, "total": combined(buckets.values())}


def report():
    need(raw.digest(PLAN) == PLAN_SHA)
    source = field.read()
    with gzip.open(raw.CACHE, "rb") as f:
        need(hashlib.file_digest(f, "sha256").hexdigest() == source["daily_sha256"])
    runs = {}
    with gzip.open(raw.CACHE, "rb") as f:
        lines = (s.rstrip(b"\n").split(b"\t") for s in f)
        for k, rows in groupby(lines, key=lambda r: r[0]):
            if k == b"#":
                continue
            run = k.decode()
            need(run in ("1", "2") and run not in runs)
            runs[run] = panel(rows, run)
    doc = {
        "plan_sha256": PLAN_SHA,
        "field_sha256": field.PIN,
        "daily_sha256": source["daily_sha256"],
        "credit": raw.CREDIT,
        "zlib": zlib.ZLIB_RUNTIME_VERSION,
        "scope": "Actual grouped daily totals (USD cents) with synthetic aliases and timestamps. Measured gzip and modeled HTTP framing. No network requests, offers or identities exported.",
        "runs": runs,
    }
    check(doc)
    return doc


def validate(stats, ref):
    need(set(stats) == {*SUMMARY, "modes"})
    need(all(type(stats[k]) is int and stats[k] >= 0 for k in SUMMARY))
    need(all(stats[k] == ref[k] for k in ("groups", "watches", "changes")))
    g, e = stats["groups"], stats["empty"]
    need(e == ref["scenarios"]["perfect"]["pulse"]["push_empty"])
    need(stats["v1"] + stats["sparse"] + stats["dense"] == 21 * g)
    modes = stats["modes"]
    need(set(modes) == set(MODES))
    for name, blocks in modes.items():
        need(set(blocks) == set(BLOCKS))
        for b, row in blocks.items():
            need(set(row) == set(MEASURES))
            need(all(type(v) is int and v >= 0 for v in row.values()))
            need(row["requests"] == g * {"init": 1, "updates": 21, "total": 22}[b])
            blank = 0 if b == "init" else e
            need(row["cached"] == (blank if name == "current" else 0))
            need(
                row["no_content"] == (blank if name.endswith(("_204", "_floor")) else 0)
            )
            need(
                row["request_bytes"] >= row["requests"] * 50
                and row["response_headers"] >= row["requests"] * 30
            )
            need(
                row["total_bytes"]
                == row["request_bytes"] + row["response_headers"] + row["gzip_bytes"]
            )
        for k in MEASURES:
            need(blocks["total"][k] == blocks["init"][k] + blocks["updates"][k])
        if name != "current":
            need(blocks["init"] == modes["original"]["init"])
            need(
                blocks["updates"]["request_bytes"]
                == modes["original"]["updates"]["request_bytes"]
            )
    parts = {k: v["updates"] for k, v in modes.items()}
    for k in ("original", "compact"):
        need(parts[k + "_204"]["gzip_bytes"] <= parts[k]["gzip_bytes"])
    for suffix in ("", "_204"):
        need(
            parts["compact" + suffix]["total_bytes"]
            <= parts["original" + suffix]["total_bytes"]
        )
    a, b = parts["compact_204"], parts["compact_floor"]
    need(a["gzip_bytes"] == b["gzip_bytes"])
    extra = len(response(2, 204, 0, head=[2, FIRST + DAY, "0" * 64])) - len(
        response(2, 204, 0)
    )
    need(a["total_bytes"] - b["total_bytes"] == e * extra)


def check(doc):
    source = field.read()
    need(doc["plan_sha256"] == raw.digest(PLAN) == PLAN_SHA)
    need(doc["daily_sha256"] == source["daily_sha256"])
    need(doc["field_sha256"] == field.PIN and doc["credit"] == raw.CREDIT)
    need(set(doc["runs"]) == {"1", "2"})
    for run, entry in doc["runs"].items():
        ref = source["runs"][run]
        need(set(entry["buckets"]) == set(field.SIZES))
        for k, group in entry["buckets"].items():
            validate(group, ref["buckets"][k])
        validate(entry["total"], ref["total"])
        need(entry["total"] == combined(entry["buckets"].values()))


def read():
    body = OUT.read_bytes()
    need(hashlib.sha256(body).hexdigest() == PIN)
    doc = json.loads(body)
    need(body == daily.canonical(doc))
    check(doc)
    return doc


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--replay", action="store_true")
    args = parser.parse_args()
    saved = read()
    if args.replay:
        need(saved == report())
    for k, panel_data in saved["runs"].items():
        stats = panel_data["total"]
        print(
            k,
            stats["groups"],
            stats["watches"],
            {m: t["total"]["total_bytes"] for m, t in stats["modes"].items()},
        )
