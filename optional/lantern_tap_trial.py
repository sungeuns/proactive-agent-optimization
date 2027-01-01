"""Validate the independently observed manager, wake-up, fresh cart and display timelines."""

import argparse
import json
from pathlib import Path

from . import lantern_tap_run as run
from .lantern_forecast_trial import exact
from .lantern_peak_trial import outcome, timed
from .lantern_tap_run import MODES, ROOT, base, canonical, need, tap

FILE = ROOT / "results/measured/lantern-tap.json"
PIPE_SHA = "794cf0deca5f899f694d47bdc93d8a6268890b8a8a48192ee3fbf9056647c40c"
PIN = "ac03dc1c5f39b0f63030571d9e647e017deb3cadd58a480aca03526bf9b9dcc5"


def load(path=None):
    raw = (path or FILE).read_bytes()
    if path is None:
        exact(base.digest(raw), PIN)
    data = json.loads(raw)
    exact(canonical(data) == raw, True)
    return data


def cart(record, lo, hi, unit, fee, free=False):
    result = timed(record, lo, hi)
    after = result["after"]
    price = tap.peak.core.cart.receipt(after)
    exact(
        [after["id"], price["unit"], price["shipping"], price["sku"]],
        [10, unit, fee, "LOC01"],
    )
    exact(
        after["packages"][0]["rates"][0]["method_id"],
        "free_shipping" if free else "flat_rate",
    )
    exact([s[0] for s in result["sizes"]], ["", "/update-customer", "/add-item"])
    need(all(0 < n < m < 100000 for _, m, n in result["sizes"]))
    return result


def notice(event, seq, prev):
    msg = event["notice"]
    snap = event["read"]
    expected = {k: snap[k] for k in ("series", "sku", "id", "unit", "fee", "rev")}
    valid = msg["expires"]
    cutoff = min(snap["until"], snap["due"] - 1 if snap["due"] else snap["until"])
    lo = event["start"] // 1000
    hi = event["end"] // 1000
    need(
        type(valid) is int
        and hi < valid
        and min(lo + 15, cutoff) <= valid <= min(hi + 15, cutoff)
    )
    exact(msg, expected | {"seq": seq, "prev": prev, "expires": valid})
    return len(tap.encode(msg)) + 1


def recovery(d, lo, prior, seq):
    exact(d["other"]["item"], 11)
    need(lo <= d["other"]["done"] <= d["during"]["done"])
    exact(d["unchanged"], prior | {"status": "idle"})
    begin = d["before_crash"]
    need(d["during"]["done"] <= begin["start"] <= begin["end"])
    exact(
        begin["read"],
        prior
        | {"rev": prior["rev"] + 1, "status": "change", "unit": 95000, "fee": 4000},
    )
    notice(begin, seq, 114000)
    hi = begin["notice"]["expires"] * 1000
    for key in ("resume", "after"):
        event = d[key]
        exact(event["notice"], begin["notice"])
        exact(event["read"], begin["read"] | {"status": "idle"})
        exact(event["cause"], "start")
        need(begin["end"] <= event["start"] <= event["end"] < hi)
    exact(
        timed(d["deliver"], d["resume"]["end"], hi),
        {"seq": seq, "decision": "entered", "check": True},
    )
    cart(d["cart"], d["deliver"][2], hi, 95000, 4000)
    exact(timed(d["confirm"], d["cart"][2], hi), {"matched_krw": 99000, "sku": "LOC01"})
    need(d["confirm"][2] <= d["after"]["start"])
    exact(
        timed(d["repeated"], d["after"]["end"], hi),
        {"seq": seq, "decision": "duplicate", "check": False},
    )
    a, b = d["unread"]
    need(d["repeated"][2] <= a["done"] < b["done"] and a["edits"] and b["edits"])
    exact(d["gap"], {"status": "hold"})


def verify(data):
    exact(data["sources"], run.sources())
    exact(data["package"], base.digest(run.shop.plugin.package()))
    exact(data["activation"], {"enabled": True, "theme": "ipsum"})
    exact(data["orders"], {"count": 0})
    exact(
        data["store"],
        {
            "database": "11.8.6",
            "db_schema": "11.4.1",
            "php": "8.5.4",
            "timezone": "Asia/Seoul",
            "woocommerce": "11.4.1",
            "wordpress": "7.2",
        },
    )
    for k in MODES:
        exact(data["templates"][k], data["templates"]["pair"])
        exact(
            sorted(data["templates"][k].values()), sorted([*run.prev.PANELS, "blank"])
        )
    rev = seq = lo = due = 0
    trace = []
    until = data["rows"][0]["event"]["read"]["until"]
    last = None
    prev_total = None
    latest = None
    for i, (edit, row) in enumerate(zip(run.PLAN, data["rows"], strict=True)):
        at = row["at"]
        hi = row["close"]
        event = row["event"]
        snap = event["read"]
        cause = event["cause"]
        need(lo <= at <= event["start"] <= event["end"] < hi < until * 1000)
        exact(cause, "start" if not i else "signal" if edit else "timer")
        if edit:
            exact(hi, at + 5000)
            u, rate, threshold, kind = edit
            saved = timed(row["edit"], at, hi)
            need(
                at <= saved["done"] <= row["edit"][2]
                and saved["done"] <= event["start"] + 1
            )
            exact(saved["item"], 10)
            exact(saved["edits"], int(not i or u != last[0] or kind != "auto"))
            due = saved["end"] + 1 if kind == "expires" else 0
            need((due and hi < (due - 1) * 1000) or (not due and saved["end"] == 0))
        else:
            need(due > 0 and event["start"] >= due * 1000 and "edit" not in row)
            exact(hi, event["start"] + 5000)
            u, rate, threshold, due = 111000, 3000, 200000, 0
        fee = 0 if u >= threshold else rate
        total = u + fee
        changed = last != (u, fee)
        rev += int(changed)
        status = "first" if not i else "change" if changed else "same"
        exact(
            snap,
            {
                "status": status,
                "id": 10,
                "sku": "LOC01",
                "series": "ShopTrial",
                "rev": rev,
                "unit": u,
                "fee": fee,
                "until": until,
                "due": due,
            },
        )
        drop = bool(i and prev_total > total)
        live = bool(i and total <= 100000 < prev_total)
        incoming = not i or drop
        lo = event["end"]
        if incoming:
            seq += 1
            amount = notice(event, seq, prev_total)
            exact(
                timed(event["agent"], lo, hi),
                {
                    "seq": seq,
                    "check": live,
                    "decision": "start"
                    if not i
                    else "entered"
                    if live
                    else "inside"
                    if total <= 100000
                    else "outside",
                },
            )
            lo = event["agent"][2]
        else:
            need(event["notice"] is None and "agent" not in event)
        truth = cart(row["truth"], lo, hi, u, fee, u >= threshold)
        lo = row["truth"][2]
        if changed:
            raw = timed(row["page"], lo, hi).encode()
            exact(
                tap.peak.core.cart.read_card(raw, "LOC01"),
                {"sku": "LOC01", "unit": u, "shipping": fee, "total": total},
            )
            lo = row["page"][2]
        else:
            need("page" not in row)
        lanes = {}
        for k in MODES[i % 5 :] + MODES[: i % 5]:
            reads = changed if k == "all" else incoming
            exact(k in row["actions"], reads)
            hit = (
                live
                if k in ("pair", "all")
                else bool(
                    drop
                    and total <= 100000
                    and (
                        latest > 100000
                        or k == "every"
                        or (k == "boundary" and total == 100000)
                    )
                )
            )
            lane = lanes[k] = {
                "read": int(reads),
                "bytes": (amount if k == "pair" else len(raw)) if reads else 0,
                "cart": int(hit),
                "shown": 0,
                "duplicate": 0,
                "first": None,
                "visible": None,
            }
            if not reads:
                continue
            item = row["actions"][k]
            exact(item["hit"], hit)
            if not hit:
                exact(list(item), ["hit"])
                continue
            exact(cart(item["cart"], lo, hi, u, fee, u >= threshold), truth)
            lo = item["cart"][2]
            if k == "pair":
                exact(
                    timed(item["claim"], lo, hi), {"sku": "LOC01", "matched_krw": total}
                )
                lo = item["claim"][2]
                need(lo < event["notice"]["expires"] * 1000)
            need(lo + 950 < hi)
            screen = outcome(item["screen"], total, lo, at, hi)
            lane.update(
                first=screen["first"],
                visible=screen["visible"],
                shown=screen["ok"] * int(live),
                duplicate=screen["ok"] * int(not live),
            )
        need(lo <= row["finish"] < hi)
        trace.append(
            {
                "unit": u,
                "fee": fee,
                "total": total,
                "rev": rev,
                "cause": cause,
                "status": status,
                "live": live,
                "drop": drop,
                "lanes": lanes,
            }
        )
        if incoming:
            latest = total
        last = (u, fee)
        prev_total = total
        lo = hi
    recovery(data["resumption"], lo, snap, seq + 1)
    return trace


def report(trace):
    return {
        k: {
            field: sum(r["lanes"][k][field] for r in trace)
            for field in ("read", "bytes", "cart", "shown", "duplicate")
        }
        for k in MODES
    }


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--fresh", type=Path)
    args = p.parse_args()
    print(report(verify(load(args.fresh))))
