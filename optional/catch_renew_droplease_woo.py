"""DropLease seller cost and bypass. Default checks only the frozen local evidence."""

import argparse
import json
from hashlib import sha256
from statistics import median

from . import catch_renew_droplease_woo_live as lab
from .catch_renew_dropgate_woo_check import cart, clock, concurrent, snapshot

OUT = lab.fixture.ROOT / "results/measured/catch-renew-droplease-woo.json"
PIN = "85124b99ef83393daea926c79d805a36cf661970c22c3ebbf6fb2c1fbc61f3cd"


def need(ok, label):
    if not ok:
        raise ValueError("DropLease " + label)


def frozen():
    data = OUT.read_bytes()
    need(sha256(data).hexdigest() == PIN, "archive drift")
    return json.loads(data)


def check_save(w, version, state, prior, minimum=None):
    need(set(w) == {"request", "call", "edit", "returned"}, "write fields")
    e = w["edit"]
    snapshot(e, version, state, 0)
    clock(prior, w["request"], w["call"], e["begin"], e["end"], w["returned"])
    if minimum is not None:
        clock(minimum, w["call"])


def check_row(row, v, previous):
    mode = row["mode"]
    bypass = mode == "bypass"
    extra = {"side", "side_cart", "side_oracle"} if bypass else {"probe"}
    need(
        set(row)
        == {
            "kind",
            "term",
            "mode",
            "start",
            "original",
            "until",
            "write",
            "cart",
            "oracle",
        }
        | extra,
        "row shape",
    )
    state = lab.EDITS[row["kind"]]
    start = row["start"]
    old = row["original"]
    snapshot(start, v, lab.BASE, 0)
    cart(old, v, lab.BASE)
    until = row["until"]
    clock(previous, start["begin"], start["end"], old["begin"], old["end"], until)
    need(until == old["end"] + row["term"], "deadline")
    w = row["write"]
    if bypass:
        v += 1
        side = row["side"]
        check_save(side, v, state, w["request"])
        clock(side["returned"], w["call"])
        for q in (row["side_cart"], row["side_oracle"]):
            cart(q, v, state)
        a, b = row["side_cart"], row["side_oracle"]
        clock(side["returned"], a["begin"], a["end"], b["begin"], b["end"])
    else:
        p = row["probe"]
        clock(old["end"], until - 50, p["begin"], p["end"], row["oracle"]["begin"])
        concurrent(p, w["edit"], lab.BASE, state)
    v += 1
    check_save(w, v, state, old["end"], None if mode == "direct" else until)
    a, b = row["cart"], row["oracle"]
    cart(a, v, state)
    cart(b, v, state)
    clock(w["returned"], a["begin"], a["end"], b["begin"], b["end"])
    return v, b["end"]


def spread(values):
    values = list(values)
    return [min(values), median(values), max(values)]


def span(row, phase):
    w = row["write"]
    return w["edit"][phase] - w["request"]


def breakdown(pairs):
    report = {"pairs": len(pairs)}
    for i, mode in enumerate(("direct", "guard")):
        rows = [pair[i] for pair in pairs]
        report[mode] = {
            "request_to_call": spread(
                r["write"]["call"] - r["write"]["request"] for r in rows
            ),
            "request_to_begin": spread(span(r, "begin") for r in rows),
            "request_to_end": spread(span(r, "end") for r in rows),
            "call_to_begin": spread(
                r["write"]["edit"]["begin"] - r["write"]["call"] for r in rows
            ),
            "begin_minus_deadline": spread(
                r["write"]["edit"]["begin"] - r["until"] for r in rows
            ),
            "begin_early": sum(r["write"]["edit"]["begin"] < r["until"] for r in rows),
            "end_early": sum(r["write"]["edit"]["end"] < r["until"] for r in rows),
            "changed_cart_early": sum(r["cart"]["end"] < r["until"] for r in rows),
            "changed_oracle_early": sum(r["oracle"]["end"] < r["until"] for r in rows),
            "probe_late": sum(r["probe"]["end"] >= r["until"] for r in rows),
            "probe_unstable": sum(r["probe"]["version"] is None for r in rows),
            "probe_changed_early": sum(
                r["probe"]["end"] < r["until"]
                and r["probe"]["version"] == r["write"]["edit"]["version"]
                for r in rows
            ),
            "probe_old_early": sum(
                r["probe"]["end"] < r["until"]
                and r["probe"]["version"] == r["start"]["version"]
                for r in rows
            ),
        }
    for phase in ("begin", "end"):
        report["paired_extra_" + phase] = spread(
            span(g, phase) - span(d, phase) for d, g in pairs
        )
    return report


def audit(data):
    need(
        set(data) == {"sources", "runs"} and data["sources"] == lab.sources(),
        "capture drift",
    )
    need(len(data["runs"]) == 2, "two shops")
    pairs = []
    bypass = []
    previous = 1
    for shop, rows in enumerate(data["runs"], 1):
        version = 0
        pending = {}
        for row, spec in zip(rows, lab.design(shop), strict=True):
            need((row["kind"], row["term"], row["mode"]) == spec, "trial design")
            version, previous = check_row(row, version + 1, previous)
            if row["mode"] == "bypass":
                bypass.append(row)
            else:
                pending[row["mode"]] = row
                if len(pending) == 2:
                    pairs.append((pending["direct"], pending["guard"]))
                    pending = {}
        need(not pending and version == 81, "incomplete series")
    return {
        "edits": 162,
        "guest_carts": {
            "warm": 6 * len(pairs) + 3 * len(bypass),
            "independent": 2 * len(pairs) + 2 * len(bypass),
        },
        "by_term": {
            str(t): breakdown([(d, g) for d, g in pairs if d["term"] == t])
            for t in lab.TERMS
        },
        "bypass": {
            "count": len(bypass),
            "side_called_during_wait": sum(
                r["side"]["call"] < r["until"] for r in bypass
            ),
            "side_write_complete_early": sum(
                r["side"]["edit"]["end"] < r["until"] for r in bypass
            ),
            "changed_cart_early": sum(
                r["side_cart"]["end"] < r["until"] for r in bypass
            ),
            "changed_oracle_early": sum(
                r["side_oracle"]["end"] < r["until"] for r in bypass
            ),
            "oracle_ms_left": spread(
                r["until"] - r["side_oracle"]["end"] for r in bypass
            ),
        },
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--live", action="store_true", help="run two disposable isolated shops"
    )
    args = parser.parse_args()
    print(json.dumps(audit(lab.capture() if args.live else frozen()), indent=2))
