"""Pair the browser's reconnects with the actual server trace, including duplicate SSEs."""

import argparse
import itertools
import json
import re
from collections import Counter
from hashlib import sha256
from statistics import median

from . import catch_renew_dropwave_reconnect_capture as capture

PIN = "9cd94716445b1d1a9ef811a77832c2c5d69c7adb81db453248450dd605650c55"
PRODUCTS = "79c98b11a2b28e6090c376437847e601aa9f40020f077e97941bb07391cfd5ce"
MODES = ("plain", "peak", "markup", "numeric", "hybrid")
CAP = 110000


def need(ok, why):
    if not ok:
        raise ValueError("DropWave reconnect: " + why)


def encode(obj, *, ordered=False):
    return json.dumps(
        obj,
        ensure_ascii=False,
        separators=(",", ":"),
        allow_nan=False,
        sort_keys=not ordered,
    ).encode()


def same(actual, expected, why):
    need(encode(actual) == encode(expected), why)


def order(*timestamps):
    need(
        all(type(t) is int and t > 0 for t in timestamps)
        and list(timestamps) == sorted(timestamps),
        "clock",
    )


def frozen():
    raw = capture.MAIN.read_bytes()
    need(sha256(raw).hexdigest() == PIN, "archive")
    return json.loads(raw)


def payload(id_text, body):
    return (
        b"id: " + id_text.encode() + b"\ndata: " + encode(body, ordered=True) + b"\n\n"
    )


def prices(record, plan):
    frames = record["frames"]
    same([f["amount"] for f in frames], plan["prices"], "price sequence")
    anchor = frames[0]["at"]
    prior = anchor
    for j, f in enumerate(frames[1:]):
        due = {("brief", 1): 480, ("closing", 1): 300}.get(
            (plan["name"], j), (40, 100, 145)[j]
        )
        order(prior, f["at"])
        need(due - 2 <= f["at"] - anchor < due + 100, "change timing")
        prior = f["at"]
    return frames


def available(frames, t):
    return sum(f["at"] <= t for f in frames)


def crossings(frames):
    """An initially cheap price is a silent baseline. Only a fresh crossing can open."""
    result = []
    live = None
    for before, now in itertools.pairwise(frames):
        if before["amount"] > CAP >= now["amount"]:
            live = [now["at"], None]
            result.append(live)
        if now["amount"] > CAP and live:
            live[1] = now["at"]
            live = None
    return result


def is_live(windows, at):
    return any(start <= at and (end is None or at < end) for start, end in windows)


def frame_body(frames, rev, catalog, prior, short):
    def html(i):
        return [i, catalog[str(frames[i - 1]["amount"])]["html"]]

    top = max(range(1, rev), key=lambda i: (frames[i - 1]["amount"], i))
    first = rev + 1 if prior is None else rev if short else int(prior) + 1
    ids = range(first, rev + 1)
    return {
        "rev": rev,
        "latest": html(rev),
        "peak": html(top),
        "markup": [html(i) for i in ids],
        "numeric": [[i, frames[i - 1]["amount"]] for i in ids],
    }


def verify_baseline(row, frames, catalog, plan):
    c = row["client"]
    r = row["requests"][0]
    id_text = "" if plan["name"] == "reset" else "1"
    initial = frames[0]["amount"]
    packet = payload(id_text, {"rev": 1, "html": catalog[str(initial)]["html"]})
    same(
        [r["header"], r["end"], r["bytes"]],
        [None, frames[0]["at"], len(packet) + len(f"retry: {plan['retry']}\n")],
        "first response",
    )
    same(c["baseline"], [1, initial], "HTML baseline")
    same(
        [c["state"], len(c["errors"]), c["errors"][0]["state"]],
        [2, 1, 0],
        "closed / reconnecting",
    )
    first = c["received"][0]
    same(
        first,
        {"rev": 1, "at": first["at"], "id": id_text},
        "first EventSource dispatch",
    )
    err = c["errors"][0]["at"]
    order(r["at"], r["end"], c["opened"][0], first["at"], err, c["end"])
    return err


def verify_delivery(row, frames, catalog, plan, err):
    c = row["client"]
    reply = row["requests"][1]
    second, copy = c["received"][1:]
    order(
        err,
        reply["at"],
        reply["end"],
        c["opened"][1],
        second["at"],
        copy["at"],
        c["end"],
    )
    elapsed = reply["at"] - frames[0]["at"]
    need(elapsed >= plan["retry"] - 2, "early reconnect")
    header = None if plan["name"] == "reset" else "1"
    same(reply["header"], header, "Last-Event-ID")
    rev = available(frames, reply["at"])
    expected = frame_body(frames, rev, catalog, header, plan["name"] == "trim")
    same(reply["batch"], expected, "server replay and peak")
    same(reply["bytes"], len(payload(str(rev), expected)) * 2, "two frames")
    for event in (second, copy):
        same(event, {"id": str(rev), "rev": rev, "at": event["at"]}, "repeated id")
    current = frames[rev - 1]["amount"]
    before = frames[: rev - 1]
    high = expected["peak"][0]
    decision = c["plan"]
    order(second["at"], decision["at"], c["end"])
    # Recompute from the truth stream. A hole forces the strict replay modes to abstain.
    endpoint = frames[0]["amount"] > CAP >= current
    evidence = current <= CAP and any(x["amount"] > CAP for x in before)
    complete = len(expected["numeric"]) == rev - 1
    strict = evidence if complete else None
    flags = dict(
        zip(MODES, (endpoint, evidence, strict, strict, evidence), strict=True)
    )
    same(
        decision,
        {
            "latest": [rev, current],
            "peak": [high, before[high - 1]["amount"]],
            "at": decision["at"],
            "candidates": flags,
        },
        "paired decisions",
    )
    return {
        "wait": elapsed,
        "rev": rev,
        "flags": flags,
        "header": header,
        "complete": complete,
    }


def verify_quote(row, frames, catalog, decision):
    c = row["client"]
    cancelled = row["plan"]["name"] == "cancel"
    if not cancelled:
        need(c["withdrawn"] is None, "consent")
    if not any(decision["flags"].values()):
        need("cart" not in row and c["quote"] is None, "unneeded quote")
        return False
    q = row["cart"]
    answer = c["quote"]
    order(c["plan"]["at"], q["begin"], q["end"], answer["at"], c["end"])
    need(q["end"] - q["begin"] >= 93, "cart delay")
    latest = available(frames, q["end"])
    amount = catalog[str(frames[latest - 1]["amount"])]["cart"]
    same(
        [q["requested"], q["rev"], q["amount"]],
        [available(frames, q["begin"]), latest, amount],
        "latest independent cart value",
    )
    same(answer, {**q, "at": answer["at"]}, "cart reply")
    if cancelled:
        order(q["begin"], c["withdrawn"], q["end"])
    return not cancelled and q["rev"] == decision["rev"]


def trial(row, plan, catalog):
    same(row["plan"], plan, "run order")
    frames = prices(row, plan)
    c = row["client"]
    windows = crossings(frames)
    err = verify_baseline(row, frames, catalog, plan)
    out = Counter(trials=1, stream_bytes=sum(r["bytes"] for r in row["requests"]))
    if plan["name"] == "withdraw":
        order(err, c["withdrawn"], err + plan["retry"], c["end"])
        same(
            [
                len(row["requests"]),
                len(c["opened"]),
                len(c["received"]),
                c["quote"],
                c["display"],
            ],
            [1, 1, 1, None, []],
            "stopped reconnect",
        )
        need("cart" not in row and "plan" not in c, "no background check")
        out["withdrawn"] = 1
        return out, None
    same(
        [len(row["requests"]), len(c["opened"]), len(c["received"])],
        [2, 2, 3],
        "reconnect shape",
    )
    decision = verify_delivery(row, frames, catalog, plan, err)
    verified = verify_quote(row, frames, catalog, decision)
    missing = not decision["complete"]
    out.update(
        reconnect=1,
        headers=int(decision["header"] == "1"),
        repeat=1,
        gaps=int(missing),
        quotes=int("cart" in row),
    )
    if plan["name"] == "cancel":
        out["cancelled"] = 1
    else:
        live = is_live(windows, c["received"][1]["at"])
        out.update(
            entries=len(windows),
            at_reconnect=int(live),
            at_check=int(verified and live),
        )
        same(decision["flags"]["peak"], live, "current eligibility")
    planned = [m for m, v in decision["flags"].items() if v and verified]
    same([o["mode"] for o in c["display"]], planned, "expected nonduplicated display")
    for o in c["display"]:
        clock = o["at"]
        order(c["quote"]["at"], clock, c["end"])
        last = available(frames, clock)
        need(is_live(windows, clock) and last == decision["rev"], "expired display")
        same(o["text"], f"{frames[last - 1]['amount']:,}원", "visible price")
        out[o["mode"]] += 1
    return out, decision["wait"]


def _audit(doc):
    same(doc["sources"], capture.sources(), "fixed inputs")
    same(doc["prior"], capture.WARM, "reference lab")
    need(
        not doc["errors"] and re.fullmatch(r"\d+(?:\.\d+){3}", doc["browser"]),
        "browser",
    )
    catalog = doc["products"]
    need(sha256(encode(catalog)).hexdigest() == PRODUCTS, "embedded Woo samples")
    if capture.PRIOR.exists():
        same(catalog, capture.products(), "reference samples")
    total = Counter()
    by_retry = {240: Counter(), 600: Counter()}
    by_case = {n: Counter() for n in capture.PRICES}
    waits = {240: [], 600: []}
    prev = 1
    for row, plan in zip(doc["trials"], capture.plans(), strict=True):
        order(prev, row["requests"][0]["at"])
        scores, wait = trial(row, plan, catalog)
        total.update(scores)
        by_retry[plan["retry"]].update(scores)
        by_case[plan["name"]].update(scores)
        if wait is not None:
            waits[plan["retry"]].append(wait)
        prev = max(row["client"]["end"], row["frames"][-1]["at"])
    return {
        "browser": doc["browser"],
        "all": total,
        "by_retry": by_retry,
        "by_case": by_case,
        "wait_ms": {ms: [min(a), median(a), max(a)] for ms, a in waits.items()},
    }


def audit(doc):
    try:
        return _audit(doc)
    except (KeyError, IndexError, TypeError, AttributeError) as error:
        raise ValueError("incomplete capture") from error


def compute():
    return audit(frozen())


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--live",
        action="store_true",
        help="fresh localhost capture without overwriting the measured record",
    )
    args = parser.parse_args()
    print(json.dumps(audit(capture.run()) if args.live else compute(), indent=2))
