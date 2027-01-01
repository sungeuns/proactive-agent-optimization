"""Offline audit of live public notices, independent timers, cart receipts and pixels."""

import json
from collections import Counter
from statistics import median
from unittest.mock import patch

from tools.sale_times import unique

from . import catch_finish_shop as finish
from . import catch_follow_shop as history
from . import catch_scout_shop_run as run
from . import catch_shop as prior
from .lantern_forecast_trial import canonical, exact
from .lantern_latch_pulse_http import digest, need

ARMS = (
    "html_event",
    "table_event",
    "follow_event",
    "html_fast",
    "table_fast",
    "follow_fast",
    "follow_slow",
    "follow_poll",
)
CHANNELS = {
    "event": ("event",),
    "fast": ("event", "fast"),
    "slow": ("event", "slow"),
    "poll": ("fast",),
}
SKU, CAP, clock, reply = prior.SKU, prior.CAP, prior.s.clock, prior.study.result
FILE = run.FILE
PIN = "9a283825b027ec7193c891667af55ad16f6a94bd75741ea91d48d81dda4f894b"


def read():
    raw = FILE.read_bytes()
    doc = json.loads(raw, object_pairs_hook=unique)
    need(digest(raw) == PIN and canonical(doc) == raw)
    return doc


def traffic(records=None):
    """Count actual compact JSON-RPC lines. Initialization and subscription count too."""
    out = {
        "sent_bytes": 0,
        "received_bytes": 0,
        "signals": 0,
        "metadata": 0,
        "journals": 0,
    }
    uri = "offerwatch://local/latest"

    def rpc(i, method, params, result):
        out["sent_bytes"] += len(
            canonical({"jsonrpc": "2.0", "id": i, "method": method, "params": params})
        )
        out["received_bytes"] += len(
            canonical({"jsonrpc": "2.0", "id": i, "result": result})
        )

    rpc(
        1,
        "initialize",
        {
            "protocolVersion": "2025-11-25",
            "clientInfo": {"name": "offerwatch-device", "version": "1"},
            "capabilities": {},
        },
        {
            "protocolVersion": "2025-11-25",
            "capabilities": {"resources": {"subscribe": True}},
            "serverInfo": {"name": "offerwatch-pages", "version": "0.1.0"},
        },
    )
    out["sent_bytes"] += len(
        canonical({"jsonrpc": "2.0", "method": "notifications/initialized"})
    )
    if records is None:
        rpc(2, "resources/subscribe", {"uri": uri}, {})
        out["signals"] = 2
        out["received_bytes"] += 2 * len(
            canonical(
                {
                    "jsonrpc": "2.0",
                    "method": "notifications/resources/updated",
                    "params": {"uri": uri},
                }
            )
        )
    else:
        for i, (_, text, _) in enumerate(records, 2):
            rpc(
                i,
                "resources/read",
                {"uri": uri},
                {
                    "contents": [
                        {"uri": uri, "mimeType": "application/json", "text": text}
                    ]
                },
            )
            out["metadata"] += 1
    return out


def audit_polls(row):
    anchor = row["anchor"]
    clocks = []
    cards = []
    for i, step in enumerate(row["steps"]):
        start, bodies, end = step["visit"]["public"]
        raw = bodies["follow"].encode("ascii")
        clocks.append((start, end))
        cards.append(
            canonical(
                {
                    "series": "Coast",
                    "end": step["edit"][1]["at"] // 1000,
                    "lines": i + 1,
                    "bytes": len(raw),
                    "sha256": digest(raw),
                }
            )[:-1].decode()
        )
    cues = [{}, {}, {}]
    exact(sorted(row["polls"]), ["fast", "slow"])
    exact(sorted(row["traffic"]), ["event", "fast", "slow"])
    exact(row["traffic"]["event"], traffic())
    for key, period in (("fast", 300), ("slow", 5000)):
        records = row["polls"][key]
        exact(row["traffic"][key], traffic(records))
        current = 0
        prior_time = clocks[0][1]
        for j, (start, body, end) in enumerate(records):
            clock(prior_time, start, end, row["stopped"])
            if j:
                clock(anchor + period * j, start)
            else:
                clock(end, anchor)
                exact(body, cards[0])
            i = cards.index(body)
            need(current <= i <= current + 1)
            need(end >= clocks[i][0])
            if i < 2:
                need(start <= clocks[i + 1][1])
            if i != current:
                cues[i][key] = end
            current = i
            prior_time = end
        exact(current, 2)
        need(anchor + period * len(records) >= row["stopped"] - 100)
    return cues


def receipt(record, key, t, visible, seen, stats):
    start, result, end = record
    clock(t, start, end)
    tick = len(visible) - 1
    mode = key.split("_")[0]
    body = visible[-1][2][mode].encode()
    ticket = history.review([(a, b) for a, b, _ in visible], mode, seen.get(key))
    seen[key] = tick
    exact(
        result,
        {
            "ticket": ticket,
            "replay": reply("replay"),
            "again": reply("empty"),
            "bytes": len(body),
            "sha256": digest(body),
        },
    )
    stats["opens" if not tick else "reads"] += 1
    stats["body_bytes"] += len(body)
    stats["fetch_bytes" if tick else "open_bytes"] += len(body)
    return end, ticket


def expected_cues(name, tick, arrival, meta):
    blackout = tick == 1 and name in ("outage", "hidden")
    drop = (
        tick == 1 and name in ("drop_short", "drop_aligned", "drop_lasting", "back")
    ) or (tick == 2 and name == "drop_last")
    delayed = (tick == 1 and name == "delay_short") or (
        tick == 2 and name == "delay_last"
    )
    events = [] if drop or blackout else [arrival + (1500 if delayed else 0)]
    if name == "burst" and tick == 1:
        events = [arrival + i * 8 for i in range(12)]
    return blackout, sorted(
        [(d, "event") for d in events] + [(d, k) for k, d in meta.items()]
    )


def decisions(row, view, edit, receipt_by_key, now_min, quote, ids):
    """Check the original gate and actual send time; unrelated batches may overlap."""
    firm = view["firm"]
    consent = view["consent"]
    now = None
    end = now_min
    args = {
        "sku": SKU,
        "cap": CAP,
        "observed": edit["at"] // 1000,
        "sale": edit["until"],
        "firm": firm,
        "consent": consent,
    }
    for key, ticket in receipt_by_key.items():
        dec = view["decisions"][key]
        if now is None:
            now = dec["at"]
            clock(now_min, now, edit["until"] - 1)
            end = now
        exact(dec["at"], now)
        if ticket is None:
            status = "empty"
        elif not consent:
            status = "withdrawn"
        elif (
            not quote
            or ticket["total"] != quote["total"]
            or quote["until"] != edit["until"]
        ):
            status = "cart"
        elif now - quote["at"] >= 1600:
            status = "stale"
        elif firm - now <= 3630:
            status = "late"
        else:
            status = "ready"
        exact(dec["status"], status)
        exact(run.shop.gate.check(ticket, quote, now=now, **args), status)
        if status != "ready":
            exact(dec, {"at": now, "status": status})
            continue
        exact(sorted(dec), ["at", "key", "send", "status"])
        a, ident, b = dec["send"]
        clock(end, a, b, min(firm - 3631, quote["at"] + 1599))
        exact(run.shop.gate.check(ticket, quote, now=b, **args), "ready")
        token = (row["screens"][key]["screen"], ident)
        need(type(ident) is int and ident > 0 and token not in ids)
        ids.add(token)
        exact(dec["key"], f"{SKU}={quote['total']}")
        end = b
    return end


def dispatch(row, tick, t, visible, seen, methods, triggers, cues, ids, counts):
    step = row["steps"][tick]
    edit, view = step["edit"][1], step["visit"]
    name = row["case"]
    fault = name if tick == 2 else None
    fields = {"public", "notice", "batches", "decisions", "consent", "firm"}
    if fault == "shipping":
        fields.add("change")
    exact(sorted(view), sorted(fields))
    exact(sorted(view["decisions"]), sorted(ARMS))
    start, notice, arrived = view["notice"]
    clock(t, start, arrived)
    exact(notice, True)
    exact(view["consent"], fault != "withdrawn")
    exact(view["firm"], min(edit["at"] + 5000, edit["until"]))
    actual, t = prior.study.override(view, fault, edit, arrived)
    blackout, schedule = expected_cues(name, tick, arrived, cues)
    exact(sorted((b["due"], b["kind"]) for b in view["batches"]), schedule)
    counts["notices"] += 1
    counts["delivered_events"] += sum(kind == "event" for _, kind in schedule)
    counts["blocked_updates"] += blackout
    remaining = set(ARMS)
    finished = t
    for batch in view["batches"]:
        kind = batch["kind"]
        clock(t, batch["at"])
        clock(batch["due"], batch["at"])
        t = batch["at"]
        keys = [
            k
            for k in row["order"]
            if k in remaining and kind in CHANNELS[k.split("_")[1]] and not blackout
        ]
        remaining.difference_update(keys)
        exact(sorted(batch["readers"]), sorted(keys))
        required = {"kind", "due", "at", "readers"}
        if not keys:
            exact(sorted(batch), sorted(required))
            continue
        required.add("auth")
        reviews = {}
        for key in keys:
            stats = methods[key]
            # First received eligible cue wins, with no credit for duplicates.
            allowed = CHANNELS[key.split("_")[1]]
            exact(batch["due"], min(d for d, k in schedule if k in allowed))
            r = batch["readers"][key]
            t, reviews[key] = receipt(r, key, t, visible, seen, stats)
            stats["via_" + kind] += 1
            triggers[key].append(
                {
                    "tick": tick,
                    "kind": kind,
                    "cue_ms": batch["due"] - edit["at"],
                    "dispatch_ms": batch["at"] - edit["at"],
                    "notice_ms": arrived - edit["at"],
                    "notice_after_public_ms": arrived - view["public"][2],
                    "read_ms": r[2] - edit["at"],
                    "decision_ms": view["decisions"][key]["at"] - edit["at"],
                }
            )
        auth = batch["auth"]
        clock(t, auth)
        t = auth
        quote = None
        ready = auth
        if any(reviews.values()) and view["consent"] and auth < view["firm"]:
            required.add("cart")
            record = batch["cart"]
            finish.cart(record, SKU, actual, auth, min(actual["until"], edit["until"]))
            quote, ready = record[1:]
            exact(
                quote["total"], 101000 if fault == "shipping" else visible[-1][1][SKU]
            )
            counts["second_carts"] += 1
            counts["second_cart_bytes"] += finish.size({SKU: record})
            for key, ticket in reviews.items():
                methods[key]["needs_cart"] += ticket is not None
                if ticket:
                    methods[key]["cart_bytes_if_separate"] += finish.size({SKU: record})
        exact(sorted(batch), sorted(required))
        finished = max(finished, decisions(row, view, edit, reviews, ready, quote, ids))
    expected_idle = {
        k
        for k in ARMS
        if blackout
        or not any(kind in CHANNELS[k.split("_")[1]] for _, kind in schedule)
    }
    exact(sorted(remaining), sorted(expected_idle))
    for key in remaining:
        dec = view["decisions"][key]
        exact(dec, {"at": dec["at"], "status": "empty"})
        clock(t, dec["at"])
        finished = max(finished, dec["at"])
    return max(view["firm"] + 10, max(t, finished) + 850)


def ledger(row, t, amounts, methods, ids, counts, triggers):
    cues = audit_polls(row)
    visible, seen = [], {}
    crossing = None
    for tick, (step, price) in enumerate(zip(row["steps"], amounts, strict=True)):
        exact(sorted(step), ["carts", "edit", "visit"])
        if tick:
            offset = 3850 if row["case"] == "drop_aligned" else 5300
            clock(row["anchor"] + offset + 6000 * (tick - 1), step["edit"][0])
        edit, t = prior.audit.edit(step["edit"], t, (price, 99000), 12000)
        board, t = prior.base.carts(step["carts"], edit, t, edit["until"])
        counts["public_carts"] += len(step["carts"])
        counts["public_cart_bytes"] += finish.size(step["carts"])
        if visible and board[SKU] <= CAP < visible[-1][1][SKU]:
            need(crossing is None)
            crossing = tick
        view = step["visit"]
        start, bodies, end = view["public"]
        clock(t, start, end, edit["until"] - 1)
        visible.append((edit["at"] // 1000, board, bodies))
        history.publication(bodies, [(a, b) for a, b, _ in visible])
        if tick:
            t = dispatch(
                row,
                tick,
                end,
                visible,
                seen,
                methods,
                triggers,
                cues[tick],
                ids,
                counts,
            )
        else:
            exact(sorted(view), ["public", "readers"])
            exact(sorted(view["readers"]), sorted(ARMS))
            exact(sorted(row["users"]), sorted(ARMS))
            t = end
            for key in row["order"]:
                user = {
                    "sku": SKU,
                    "series": "Coast",
                    "cap": CAP,
                    "stop": edit["at"] // 1000 + 120,
                }
                mode = key.split("_")[0]
                if mode != "follow":
                    user.update(mode="run" if mode == "table" else "html", wait=True)
                exact(row["users"][key], user)
                t, _ = receipt(
                    view["readers"][key], key, t, visible, seen, methods[key]
                )
            clock(t, row["polls"]["fast"][0][0], row["anchor"])
            clock(t, row["polls"]["slow"][0][0], row["anchor"])
            t = row["anchor"]
    clock(t, row["stopped"])
    rise, t = prior.audit.edit(row["rise"], row["stopped"], (120000, 99000), 12000)
    _, stop = prior.base.carts(row["rise_carts"], rise, t, rise["until"])
    counts["restore_carts"] += len(row["rise_carts"])
    counts["restore_cart_bytes"] += finish.size(row["rise_carts"])
    return crossing, stop


def grade(doc):
    exact(run.ARMS, ARMS)
    exact(sorted(doc), ["after", "before", "cases", "sources", "templates"])
    exact(doc["sources"], run.sources())
    exact(doc["before"], doc["after"])
    exact(sorted(doc["before"]), ["orders", "sessions"])
    exact(doc["before"]["orders"], 0)
    need(type(doc["before"]["sessions"]) is int and doc["before"]["sessions"] >= 0)
    exact(len(doc["templates"]), len(ARMS))
    for item in doc["templates"]:
        exact(sorted(item.values()), sorted([*run.old.PANELS, "blank"]))
        need(all(len(k) == 64 and bytes.fromhex(k).hex() == k for k in item))
    t = 0
    methods = {k: Counter() for k in ARMS}
    costs = {k: Counter() for k in ("event", "fast", "slow")}
    counts = Counter()
    ids = set()
    cases = {}
    with patch.object(prior, "ARMS", ARMS):
        for index, (row, (name, amounts)) in enumerate(
            zip(doc["cases"], run.CASES, strict=True)
        ):
            exact(
                sorted(row),
                [
                    "anchor",
                    "case",
                    "order",
                    "polls",
                    "rise",
                    "rise_carts",
                    "screens",
                    "steps",
                    "stopped",
                    "traffic",
                    "users",
                ],
            )
            exact(row["case"], name)
            offset = index % len(ARMS)
            exact(row["order"], ARMS[offset:] + ARMS[:offset])
            exact(sorted(row["screens"]), sorted(ARMS))
            triggers = {k: [] for k in ARMS}
            crossing, stop = ledger(row, t, amounts, methods, ids, counts, triggers)
            cases[name] = {}
            for k in ARMS:
                exact(sorted(row["screens"][k]), ["samples", "screen"])
                event = prior.screen(row, k, index, t, stop, crossing, methods[k])
                event["triggers"] = triggers[k]
                event["eligible"] = index < 12
                exact(
                    event["eligible"],
                    crossing is not None and name not in prior.study.HOLD,
                )
                if event["eligible"]:
                    methods[k]["eligible_ticket"] += any(
                        s != "empty" for s in event["status"]
                    )
                    methods[k]["eligible_late"] += "late" in event["status"]
                cases[name][k] = event
            for key, nums in row["traffic"].items():
                costs[key].update(nums)
            t = max(v["samples"][-1][2] for v in row["screens"].values())
    for k, stats in methods.items():
        for channel in CHANNELS[k.split("_")[1]]:
            stats.update(costs[channel])
        stats["wire_bytes"] = stats["sent_bytes"] + stats["received_bytes"]
        stats["bytes"] = stats["wire_bytes"] + stats["body_bytes"]
        # Each polling session has exactly one base card and two changed cards.
        stats["unchanged"] = (
            stats["metadata"] - 3 * len(cases) if stats["metadata"] else 0
        )
        stats["median_from_entry_ms"] = median(
            row[k]["from_entry_ms"] for row in cases.values() if row[k]["timely"]
        )
        exact(stats["opens"], len(cases))
        exact(stats["eligible"], 12)
    counts["wire_bytes"] = sum(
        c["sent_bytes"] + c["received_bytes"] for c in costs.values()
    )
    counts["body_bytes"] = sum(s["body_bytes"] for s in methods.values())
    exact(sum(s["shown"] for s in methods.values()), len(ids))
    counts["carts"] = (
        counts["public_carts"] + counts["restore_carts"] + counts["second_carts"]
    )
    return {
        "methods": methods,
        "cases": cases,
        "traffic": costs,
        "orders": doc["after"]["orders"],
        "panels": len(ids),
        **counts,
    }


if __name__ == "__main__":
    result = grade(read())
    for arm, stats in result["methods"].items():
        print(arm, dict(stats))
    print({k: v for k, v in result.items() if k not in ("cases", "methods")})
