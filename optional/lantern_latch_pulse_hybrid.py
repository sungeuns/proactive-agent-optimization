"""Replay conditional snapshots, complete changes, and switches after publication gaps."""

import argparse
import gzip
import hashlib
import json
import zlib
from itertools import groupby

from tools import lantern_latch_pulse as p
from tools import lantern_latch_pulse_wire as wire

from . import lantern_latch_pulse_field as field
from . import lantern_latch_pulse_size as cost
from . import lantern_tag_panel as daily
from . import patrol_history as raw

OUT = field.OUT.with_name("lantern-latch-pulse-hybrid.json")
PLAN = field.PLAN.with_name("lantern-latch-pulse-hybrid-plan.ko.md")
PLAN_SHA = "8b55888140759da4cf0e374f48282f511789bacc1465775e63bb36f897d6d744"
PIN = "f56c9a2605fd1cd579f39edee13a85fbf6651b8387ba24cde4dd4993041e1b1c"
MODES = ("current", "compact", "hybrid")
DAYS = {
    "daily": tuple(range(22)),
    "gap": tuple(d for d in range(22) if d not in field.LOST),
    "weekly": (0, 7, 14, 21),
}
SCORES = (
    "episodes",
    "expired",
    "reachable",
    "discovered",
    "first",
    "delayed",
    "missed",
    "missed_reachable",
    "exact",
    "lag_days",
)
SERIES = cost.SERIES


def need(condition):
    if not condition:
        raise ValueError("Inconsistent observation of a switch after a gap")


def empty():
    return {
        "groups": 0,
        "watches": 0,
        "scenarios": {
            name: {
                mode: {block: cost.sizes() for block in cost.BLOCKS}
                | {"scores": dict.fromkeys(SCORES, 0)}
                for mode in MODES
            }
            for name in DAYS
        },
    }


def combined(parts):
    out = empty()
    for stats in parts:
        out["groups"] += stats["groups"]
        out["watches"] += stats["watches"]
        for case, modes in stats["scenarios"].items():
            for mode, blocks in modes.items():
                for block, row in blocks.items():
                    dst = out["scenarios"][case][mode][block]
                    for k, v in row.items():
                        dst[k] += v
    return out


def charge(row, n, previous, length):
    """A history GET names the actual base sequence, including multi-day gaps."""
    need(0 <= previous < n and length > 0)
    req = len(cost.request(f"/changes?after={previous}", None))
    resp = len(cost.response(n, 200, length))
    row["requests"] += 1
    row["request_bytes"] += req
    row["response_headers"] += resp
    row["gzip_bytes"] += length
    row["total_bytes"] += req + resp + length


def catalog(tracks):
    need(tracks and all(len(t) == 22 for t in tracks))
    names = [f"SKU{i:04d}" for i in range(len(tracks))]
    prices = [
        {k: sum(t[d]) for k, t in zip(names, tracks, strict=True)} for d in range(22)
    ]
    p.totals(prices[0])
    caps = {k: v * 95 // 100 for k, v in prices[0].items()}
    p.totals(caps)
    tags = []
    heads = []
    steps = []
    truth = []
    live = {}
    for d, board in enumerate(prices):
        head = p.checkpoint(SERIES, d + 1, cost.FIRST + d * cost.DAY, board)
        heads.append(head)
        if d:
            last = prices[d - 1]
            changes = [[k, last[k], board[k]] for k in names if board[k] != last[k]]
            steps.append([*head[:2], changes, head[2]])
        tags.append(f'"{d + 1}"' if not d or board != prices[d - 1] else tags[-1])
        for k, v in board.items():
            if v <= caps[k]:
                live.setdefault(k, d + 1)
            else:
                live.pop(k, None)
        truth.append(live.copy())
    return prices, caps, tags, heads, steps, truth


def score(quality, episodes, reachable, found):
    quality["episodes"] += len(episodes)
    quality["expired"] += len(episodes - reachable)
    quality["reachable"] += len(reachable)
    quality["discovered"] += len(found)
    quality["missed"] += len(episodes) - len(found)
    quality["missed_reachable"] += len(reachable) - len(found)


def record(stats, tracks):
    prices, caps, tags, heads, steps, truth = catalog(tracks)
    stats["groups"] += 1
    stats["watches"] += len(tracks)
    episodes = {(k, start) for row in truth for k, start in row.items()}
    documents = {}
    bodies = {}

    def update(previous, day):
        key = (previous, day)
        if key not in documents:
            original = {
                "v": 1,
                "series": SERIES,
                "base": heads[previous],
                "steps": steps[previous:day],
            }
            packed = wire.pack(original, prices[day])
            doc = wire.expand(packed, prices[previous]) if packed["v"] == 2 else packed
            need(doc == original)
            documents[key] = doc, cost.compressed(packed)
        return documents[key]

    init = cost.compressed(
        {"v": 1, "series": SERIES, "head": heads[0], "prices": prices[0]}
    )
    for case, days in DAYS.items():
        reachable = {(k, start) for day in days for k, start in truth[day].items()}
        for mode, row in stats["scenarios"][case].items():
            quality = row["scores"]
            found = set()
            last = -1
            old = None
            state = {"series": SERIES, "caps": caps, "pending": {}}
            for d in days:
                n = d + 1
                board = prices[d]
                block = row["updates" if d else "init"]
                use_changes = mode == "compact" or (mode == "hybrid" and d - last > 1)
                if not use_changes:
                    if old != tags[d] and d not in bodies:
                        bodies[d] = cost.compressed(board)
                    cost.measure(
                        block,
                        n,
                        bodies[d] if old != tags[d] else 0,
                        old=old,
                        tag=tags[d],
                    )
                    if old == tags[d]:
                        need(state["prices"] == board)
                    old = tags[d]
                    if d:
                        state["pending"] = {
                            k: {"origin": n}
                            for k, v in board.items()
                            if state["prices"][k] > caps[k] >= v
                        }
                    state["prices"] = board.copy()
                    state["head"] = p.checkpoint(
                        SERIES, n, cost.FIRST + d * cost.DAY, state["prices"]
                    )
                elif not d:
                    charge(block, n, 0, init)
                    state.update(prices=board.copy(), head=heads[d])
                else:
                    doc, length = update(last, d)
                    charge(block, n, last + 1, length)
                    old = None
                    need(doc["base"] == state["head"])
                    for step in doc["steps"]:
                        p.changes(state, step)
                need(state["head"] == heads[d] and state["prices"] == board)
                for sku, card in state["pending"].items():
                    actual = truth[d].get(sku)
                    need(actual is not None and (sku, actual) not in found)
                    found.add((sku, actual))
                    quality["exact"] += card["origin"] == actual
                    quality["first" if actual == n else "delayed"] += 1
                    quality["lag_days"] += n - actual
                state["pending"] = {}
                last = d
            score(quality, episodes, reachable, found)


def panel(rows, run):
    start, end = map(daily.day_number, raw.WINDOWS[int(run)])
    buckets = {k: empty() for k in field.SIZES}
    for tracks in field.enroll(daily.products(rows), start, end):
        size = next(k for k, v in field.SIZES.items() if field.fits(len(tracks), v))
        record(buckets[size], tracks)
    for stats in buckets.values():
        for modes in stats["scenarios"].values():
            cost.finalize({"modes": modes})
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
        "size_sha256": cost.PIN,
        "daily_sha256": source["daily_sha256"],
        "credit": raw.CREDIT,
        "zlib": zlib.ZLIB_RUNTIME_VERSION,
        "scope": "Seller and enrollment-date cohorts. USD cents, synthetic timestamps and aliases. Measured gzip, modeled HTTP and candidate detection. No push or display.",
        "runs": runs,
    }
    check(doc)
    return doc


def validate(stats, prior, daily_bytes):
    need(stats["groups"] == prior["groups"] and stats["watches"] == prior["watches"])
    need(set(stats["scenarios"]) == set(DAYS))
    for case, modes in stats["scenarios"].items():
        need(set(modes) == set(MODES))
        base = prior["scenarios"]["both_8_14" if case == "gap" else "perfect"]
        for name, row in modes.items():
            need(set(row) == {*cost.BLOCKS, "scores"})
            u = row["scores"]
            need(
                set(u) == set(SCORES)
                and all(type(v) is int and v >= 0 for v in u.values())
            )
            need(
                u["episodes"]
                == prior["episodes"]
                == u["first"] + u["delayed"] + u["missed"]
            )
            need(
                u["episodes"]
                == u["reachable"] + u["expired"]
                == u["discovered"] + u["missed"]
            )
            need(u["discovered"] + u["missed_reachable"] == u["reachable"])
            need(
                u["expired"]
                == base["weekly_delta" if case == "weekly" else "delta"]["missed"]
            )
            expected = base[
                ("weekly_" if case == "weekly" else "")
                + ("snapshot" if name == "current" else "delta")
            ]
            need(
                all(
                    u[k] == expected[k]
                    for k in ("first", "delayed", "missed", "lag_days")
                )
            )
            need(u["exact"] == (u["first"] if name == "current" else u["discovered"]))
            for block in cost.BLOCKS:
                a = row[block]
                need(
                    set(a) == set(cost.MEASURES)
                    and all(type(v) is int and v >= 0 for v in a.values())
                )
                need(
                    a["total_bytes"]
                    == a["request_bytes"] + a["response_headers"] + a["gzip_bytes"]
                )
                need(a["no_content"] == 0 and a["cached"] <= a["requests"])
                if name == "compact":
                    need(a["cached"] == 0)
                if case == "daily":
                    need(
                        a
                        == daily_bytes["modes"][
                            "compact" if name == "compact" else "current"
                        ][block]
                    )
            need(row["total"]["requests"] == len(DAYS[case]) * stats["groups"])
            need(row["init"]["requests"] == stats["groups"])
            need(
                all(
                    row["total"][k] == row["init"][k] + row["updates"][k]
                    for k in cost.MEASURES
                )
            )
        need(modes["hybrid"]["scores"] == modes["compact"]["scores"])
        need(modes["hybrid"]["init"] == modes["current"]["init"])
        if case == "weekly":
            need(modes["hybrid"]["updates"] == modes["compact"]["updates"])


def check(doc):
    source = field.read()
    prior = cost.read()
    need(doc["plan_sha256"] == raw.digest(PLAN) == PLAN_SHA)
    need(doc["daily_sha256"] == source["daily_sha256"])
    need(
        doc["field_sha256"] == field.PIN
        and doc["size_sha256"] == cost.PIN
        and doc["credit"] == raw.CREDIT
    )
    need(set(doc["runs"]) == {"1", "2"})
    for run, entry in doc["runs"].items():
        ref = source["runs"][run]
        daily_bytes = prior["runs"][run]
        need(set(entry["buckets"]) == set(field.SIZES))
        for k, group in entry["buckets"].items():
            validate(group, ref["buckets"][k], daily_bytes["buckets"][k])
        validate(entry["total"], ref["total"], daily_bytes["total"])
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
            {
                m: (
                    r["total"]["total_bytes"],
                    r["scores"]["exact"],
                    r["scores"]["missed"],
                )
                for m, r in stats["scenarios"]["gap"].items()
            },
        )
