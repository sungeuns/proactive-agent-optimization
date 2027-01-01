"""Reconstruct every message, eligibility decision, and actual screen interval offline."""

import base64
import gzip
import json
import zlib

from . import catch_field_run as run

app, cases, need = run.app, run.cases, run.need


def wire(info, raw):
    need(set(info) == {"start", "received", "bytes", "gzip", "sha256"})
    need(info["start"] <= info["received"])
    need(info["bytes"] == len(raw) and info["sha256"] == run.digest(raw))
    need(info["gzip"] == len(gzip.compress(raw, compresslevel=6, mtime=0)))


def replay(name, t, lane, log, frame):
    inputs = cases.fixture(name, t)
    old, truth, receipt, interest = inputs
    raw = cases.body(inputs, lane)
    wire(log["read"], raw)
    current = cases.resolve(raw, old, lane)
    need(current == app.columns(truth, lane in ("html_id", "jsonld_id", "delta")))
    queries = iter(log["quotes"])
    now = log["asof"]
    need(
        t * 1000 + 100
        <= log["read"]["start"]
        <= log["read"]["received"]
        <= now
        < t * 1000 + 5000
    )
    previous = now

    def checkout(sku):
        nonlocal previous
        info, response = next(queries)
        q = response["quote"]
        need(
            previous
            <= info["start"]
            <= q["checked_ms"]
            <= info["received"]
            <= response["now"]
        )
        need(response["consent"] is (name != "cancel"))
        need(q == cases.quote(name, truth, receipt, sku, q["checked_ms"]))
        wire(info, run.agent.encode(q))
        previous = response["now"]
        return response

    result = app.trial(
        old, current, interest, 10 if lane == "all" else 1, now, checkout
    )
    need(next(queries, None) is None)
    need(run.agent.encode(result) == run.agent.encode(log["result"]))
    stop = truth["offers"][0]["end"] * 1000
    grade = run.screen.grade(frame, t * 1000, max(t * 1000 + 1, stop))
    need(grade["covered"] and not grade["wrong"])
    card = result["card"]
    if card is not None:
        need(card["sku"] == cases.SKU and card["total"] == 99000)
        need(len(frame["sends"]) == 1)
        start, number, end = frame["sends"][0]
        need(
            card["issued_ms"] <= start < card["start_before_ms"] and number == log["id"]
        )
        need(card["remove_by_ms"] == stop and start <= end)
    else:
        need("id" not in log and not frame["sends"] and not grade["shown"])
    target = name in cases.TARGET
    return {
        "hit": int(target and grade["timely"]),
        "unknown": grade["unknown"],
        "strict": int(target and grade["timely"] and not grade["unknown"]),
        "wrong": int(not target and grade["shown"]),
        "target": int(target),
        "ms": grade["ms"],
        "first": grade["first_ms"],
        "checks": len(log["quotes"]),
        "body": log["read"]["gzip"],
        "quotes": sum(m["gzip"] for m, _ in log["quotes"]),
        "gap": grade["gap_ms"],
    }


def verify(doc):
    need(doc["sources"] == run.sources())
    need(sorted(doc["templates"].values()) == ["blank", "exact", "wrong"])
    out = {}
    for wave, name in zip(doc["waves"], cases.CASES, strict=True):
        need(wave["name"] == name)
        frames = run.agent.read(
            zlib.decompress(base64.b64decode(wave["frames"], validate=True))
        )
        need(frames.keys() == wave["logs"].keys() == set(cases.MODES))
        out[name] = {
            lane: replay(name, wave["t"], lane, wave["logs"][lane], frames[lane])
            for lane in cases.MODES
        }
    return out


def summarize(records, names):
    return {
        lane: {
            k: sum(records[name][lane][k] for name in names)
            for k in ("target", "hit", "wrong", "checks", "body", "quotes")
        }
        for lane in cases.MODES
    }


if __name__ == "__main__":
    outcomes = verify(json.loads(run.FILE.read_bytes()))
    for tag, names in (
        ("main", cases.MAIN),
        ("first", cases.FIRST),
        ("controls", cases.NEW + cases.BLOCK),
        ("errors", cases.FAULT),
    ):
        print(
            tag,
            {
                k: (r["hit"], r["target"], r["wrong"], r["checks"])
                for k, r in summarize(outcomes, names).items()
            },
        )
