"""Audit the on-screen lifetime of a price after the merchant updates it."""

import json
from collections import Counter
from hashlib import sha256
from itertools import pairwise
from pathlib import Path
from statistics import median

from . import catch_renew_correct_live as live
from .catch_renew_sift import CATALOG
from .catch_renew_watchlist import pixels

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "results/catch-renew-correct.json"
PUBLIC = ROOT / "docs/renew-correct-records.js"
PINS = {
    "retry": "07343fb4153cac625202ec7640473f44737b3a77d6bd75f28afceea12f8f8dd8",
    "first": "fefeff47147afdda9dfca2d19f524f47dbcad25fe8c6da34d19b323edc8d7294",
    "repeat": "8c6ed8dcfcce5ee00643d39eba43a147e9c2c153af571b2dfb88d7ff35e84702",
}
IMMEDIATE = {"reprice", "cancel", "sold"}
RETAIN = {"other", "same"}


def need(condition):
    if not condition:
        raise ValueError("Correction evidence mismatch")


def raw(group):
    b = (OUT.parent / "measured" / f"{OUT.stem}-{group}.json").read_bytes()
    need(sha256(b).hexdigest() == PINS[group])
    return json.loads(b)


def truth(group, row):
    """Rebuild both save records without using any agent decision."""
    base = row["base"]
    state = {}
    previous = 0
    for (when, ordered), (sent, done, terms), (cost, page) in zip(
        live.schedule(group, row["case"], base),
        row["changes"],
        row["saves"],
        strict=True,
    ):
        need(terms == ordered and previous < sent < done and sent >= int(when * 1000))
        need(
            sent <= cost[0] <= done
            and min(cost[1:]) > 0
            and sent // 1000 <= page["at"] <= cost[0] // 1000
        )
        state.setdefault(terms["id"], {}).update(terms)
        items = []
        for pid, item in sorted(state.items()):
            if item["sale"] is not None and item["start"] <= page["at"] < item["end"]:
                items.append(
                    [
                        pid,
                        CATALOG[pid - 10][1],
                        120000,
                        item["sale"],
                        5000,
                        item["stock"] > 0,
                        item["sale"],
                        item["start"],
                        item["end"],
                    ]
                )
        need(
            page
            == {"v": 1, "at": page["at"], "items": items, "next": None, "more": False}
        )
        previous = done
    ((first, _), (second, _)) = row["saves"]
    need(first[0] < row["changes"][1][0] < second[0] < (base + 4) * 1000)
    return second[0]


def check_events(row, k, publish):
    log = row["logs"][k]
    delay = {"tick80": 80, "full80": 80, "retry80": 80, "retry500": 500}.get(k, 0)
    k = {
        "lost": "fixed",
        "tick80": "any",
        "full80": "full",
        "retry80": "delta",
        "retry500": "delta",
    }.get(k, k)
    (sent, got, n, catalog), (begin, done, size, later) = log["reads"]
    (start, initial), (_, update) = row["saves"]
    events = log["events"]
    need(len(events) == (1 if k == "fixed" else 2))
    need(
        sent
        < got
        <= log["registered"]
        < log["open"]
        < start[0]
        <= events[0][0]
        <= begin
        < done
    )
    need(n > 0 and size > 0)
    for a, b, p in ((sent, got, catalog), (begin, done, later)):
        live.api.wire.fresh(a / 1000, p["at"], b / 1000)
        need(p["v"] == 1 and not p["more"] and p["next"] is None)
    need(catalog["items"] == CATALOG and later["items"] == initial["items"])
    need(events[0][1] == 'id: 1\ndata: [[10,"CL-01",100000]]\n\n')
    at, ticket, duration, pid, sku, total = log["shown"]
    end = (row["base"] + 5) * 1000
    need(done <= at < row["changes"][1][0] and ticket > 0)
    need(end - at - 180 <= duration <= end - done - 180 and duration >= 350)
    need([pid, sku, total] == [10, "CL-01", 100000])
    need(log["eof"] >= at)
    if k == "fixed":
        need("closed" not in log and "plan" not in log)
        return 0
    observed, packet = events[1]
    need(publish + delay <= observed <= log["plan"][0] <= log["eof"])
    need(packet.encode("ascii") == live.frame(k, 2, initial, update))
    # Determine the expected command separately from the client parser.
    case = row["case"]
    target = None
    if k == "any" or case in ("cancel", "sold") or (case == "reprice" and k != "sku"):
        target = 0
    elif case == "cut" and k in ("delta", "full"):
        target = row["base"] + 4
    need(log["plan"][1] == target)
    if target is None:
        need("closed" not in log)
    else:
        a, b, closed = log["closed"]
        need(ticket == closed and log["plan"][0] <= a <= b <= log["eof"])
        need(a >= target * 1000 - 180)
    return len(packet)


def bounds(row, index, k, publish):
    """Use both ends of each scan. A blank must follow the last exact pixel."""
    frames = row["frames"]
    states = "".join(v[index] for _, _, v in frames)
    need(
        set(states) <= {".", "?", "A"}
        and states.startswith(".")
        and states.endswith(".")
    )
    first = states.index("A")
    last = states.rindex("A")
    blank = states.index(".", last + 1)
    first_ms = frames[first][1]
    last_ms = frames[last][0]
    blank_ms = frames[blank][1]
    need(row["logs"][k]["reads"][1][1] <= first_ms <= last_ms < blank_ms)
    # Never bridge a missing or uncertain sample for the initial 300ms.
    began = None
    prev = None
    best = 0
    for (a, b, _), s in zip(frames, states, strict=True):
        if b >= publish:
            break
        if s != "A":
            began = None
            continue
        if began is None or b - prev > 100:
            began = b
        prev = a
        best = max(best, a - began)
    return {
        "first": first_ms - publish,
        "last": last_ms - publish,
        "blank": blank_ms - publish,
        "initial_ms": best,
        "unknown": states.count("?"),
        "reappeared": "." in states[first:last],
    }


def audit(group, data):
    pixels(data)
    need(
        data["versions"]["wordpress"] == "7.2"
        and data["versions"]["woocommerce"] == "11.4.1"
    )
    need(data["reader"] == sha256(Path(live.reader.__file__).read_bytes()).hexdigest())
    paths = Counter()
    for method, path, size, headers in data["audit"]:
        need(
            method == "GET"
            and size == 0
            and headers == ["accept-encoding", "cache-control", "connection", "host"]
        )
        paths[path] += 1
    lanes = (
        live.RETRY
        if group == "retry"
        else live.LANES
        if group == "first"
        else live.LANES[::-1]
    )
    cases = live.CASES if group == "retry" else live.GROUPS[group]
    n = len(lanes) * len(cases)
    need(paths == {live.api.CATALOG: n, live.api.BULLETIN: n})
    out = []
    for case, row in zip(cases, data["rows"], strict=True):
        need(row["case"] == case and list(row["logs"]) == list(lanes))
        publish = truth(group, row)
        end = (row["base"] + 5) * 1000 - publish
        valid = 0 if case in IMMEDIATE else end - 1000 if case == "cut" else end
        frames = row["frames"]
        need(frames[0][0] < row["base"] * 1000 and frames[-1][1] > publish + end + 200)
        need(all(a <= b and len(s) == len(lanes) for a, b, s in frames))
        need(all(a[1] < b[0] for a, b in pairwise(frames)))
        results = {}
        for i, k in enumerate(lanes):
            size = check_events(row, k, publish)
            result = bounds(row, i, k, publish)
            result["bytes"] = size
            result["stale_lower_ms"] = max(0, result["last"] - valid)
            result["stale_upper_ms"] = max(0, result["blank"] - valid)
            results[k] = result
        out.append(
            {
                "run": group,
                "case": case,
                "end": end,
                "valid": valid,
                "publish_ms": publish - row["changes"][1][0],
                "max_gap_ms": max(b[1] - a[0] for a, b in pairwise(frames)),
                "lanes": results,
            }
        )
        if group == "retry":
            for t, (sent, _, _), (cost, _) in zip(
                row["save_calls"], row["changes"], row["saves"], strict=True
            ):
                need(sent < t < cost[0])
            out[-1]["command_to_save_ms"] = row["save_calls"][1] - row["changes"][1][0]
            out[-1]["save_to_publish_ms"] = publish - row["save_calls"][1]
    return out


def summary(rows, k):
    immediate = [r for r in rows if r["case"] in IMMEDIATE]
    shorten = [r for r in rows if r["case"] == "cut"]
    retain = [r for r in rows if r["case"] in RETAIN]
    obs = [r["lanes"][k] for r in rows]
    return {
        "timely_and_retained": sum(
            v["initial_ms"] >= 300
            and not v["reappeared"]
            and (
                v["blank"] <= 150
                if r["case"] in IMMEDIATE
                else r["valid"] - 300 <= v["last"] < v["blank"] <= r["valid"]
            )
            for r, v in zip(rows, obs, strict=True)
        ),
        "initial_300ms": sum(v["initial_ms"] >= 300 for v in obs),
        "blank_150ms": sum(r["lanes"][k]["blank"] <= 150 for r in immediate),
        "median_last_price_ms": median(r["lanes"][k]["last"] for r in immediate),
        "median_first_blank_ms": median(r["lanes"][k]["blank"] for r in immediate),
        "median_from_request_ms": median(
            r["lanes"][k]["blank"] + r["publish_ms"] for r in immediate
        ),
        "cut_on_time": sum(r["lanes"][k]["blank"] <= r["valid"] for r in shorten),
        "cut_kept_until_last_300ms": sum(
            r["lanes"][k]["last"] >= r["valid"] - 300 for r in shorten
        ),
        "unaffected_kept_until_last_300ms": sum(
            r["lanes"][k]["last"] >= r["valid"] - 300 for r in retain
        ),
        "stale_upper_ms": sum(v["stale_upper_ms"] for v in obs),
        "stale_lower_ms": sum(v["stale_lower_ms"] for v in obs),
        "unknown": sum(v["unknown"] for v in obs),
        "reappeared": sum(v["reappeared"] for v in obs),
        "bytes": sum(v["bytes"] for v in obs),
    }


def digest():
    rows = [row for group in live.GROUPS for row in audit(group, raw(group))]
    retry = audit("retry", raw("retry"))
    plans = {}
    for k in live.RETRY:
        totals = summary(retry, k)
        totals["median_from_save_ms"] = median(
            r["save_to_publish_ms"] + r["lanes"][k]["blank"]
            for r in retry
            if r["case"] in IMMEDIATE
        )
        totals["expected_first_bytes"] = sum(
            r["lanes"]["delta"]["bytes"] for r in retry
        )
        totals["extra_bytes"] = totals["bytes"] if k in live.DELAY else 0
        plans[k] = totals
    return {
        "totals": {k: summary(rows, k) for k in live.LANES},
        "rows": rows,
        "retry": {"totals": plans, "rows": retry},
    }


def export(doc):
    cases = []
    for row in doc["rows"]:
        view = {k: row[k] for k in ("case", "run", "end", "valid", "publish_ms")}
        view["lanes"] = {
            k: {key: v[key] for key in ("first", "last", "blank", "bytes")}
            for k, v in row["lanes"].items()
        }
        cases.append(view)
    return "window.CLEAR_RECORDS = " + json.dumps(cases, separators=(",", ":")) + ";\n"


if __name__ == "__main__":
    measured = digest()
    need(json.loads(OUT.read_bytes()) == measured)
    need(PUBLIC.read_text() == export(measured))
    print(
        "Woo corrections verified",
        {k: v["median_first_blank_ms"] for k, v in measured["totals"].items()},
    )
