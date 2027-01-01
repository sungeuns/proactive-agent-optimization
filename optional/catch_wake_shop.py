"""Reconstruct each visit, shared checkout and timed pixel evidence offline."""

import json
from unittest.mock import patch

from tools.sale_times import unique

from . import catch_finish_shop as finish
from . import catch_follow_shop as prior
from . import catch_wake_shop_run as run
from .lantern_forecast_trial import canonical, exact
from .lantern_latch_pulse_http import digest, need

ARMS = (
    "html_fixed",
    "table_fixed",
    "follow_fixed",
    "html_wake",
    "table_wake",
    "follow_wake",
    "follow_cross",
)
SKU, CAP = prior.SKU, prior.CAP
clock, reply = prior.prior.s.clock, prior.prior.study.result
FILE = run.FILE
PIN = "c6a3195f1780c5a63979897a022ec302e842bbc308b7c448bd93833e47d102f0"


def read():
    raw = FILE.read_bytes()
    doc = json.loads(raw, object_pairs_hook=unique)
    need(digest(raw) == PIN and canonical(doc) == raw)
    return doc


def settings(at):
    common = {"series": "Coast", "sku": SKU, "cap": CAP, "stop": at + 120}
    result = {}
    for key in ARMS:
        mode = key.split("_")[0]
        extra = (
            {}
            if mode == "follow"
            else {"mode": "run" if mode == "table" else "html", "wait": True}
        )
        result[key] = common | extra
    return result


def signal(name, visible):
    """Rebuild the public drop messages without using the publisher or selector."""
    tick = len(visible) - 1
    empty = {"wake": [], "cross": []}
    if not tick or name == "drop" or (name == "delay" and tick == 1):
        return empty
    i = 1 if name == "delay" else tick
    at, current = visible[i]
    before = visible[i - 1][1].get(SKU)
    after = current.get(SKU)
    if before is None or after is None or after >= before:
        return empty
    copies = 2 if name == "duplicate" else 1
    return {
        "wake": [json.dumps(["Coast", at], separators=(",", ":"))] * copies,
        "cross": [json.dumps(["Coast", at, SKU, before, after], separators=(",", ":"))]
        * copies,
    }


def picks(name, visible):
    tick = len(visible) - 1
    if not tick:
        return dict.fromkeys(ARMS, "open")
    chosen = {}
    for key in ARMS:
        if key.endswith("_fixed"):
            if tick == 2:
                chosen[key] = "fixed"
            continue
        # Find the first usable event from adjacent public totals, never from
        # the observed scheduling result or a future price.
        visit = 2
        reason = "fallback"
        if name not in ("drop", "delay"):
            for i in range(1, tick + 1):
                before = visible[i - 1][1].get(SKU)
                after = visible[i][1].get(SKU)
                if before is None or after is None or before <= after:
                    continue
                if key == "follow_cross" and not after <= CAP < before:
                    continue
                visit = i
                reason = "cross" if key == "follow_cross" else "wake"
                break
        if visit == tick:
            chosen[key] = reason
    return chosen


def evidence(view, name, order, tables, t, seen, methods):
    tick = len(tables) - 1
    expected = {"public", "signal", "picks", "crash", "pause", "readers"}
    if tick:
        expected.update(("authorized_at", "carts", "consent", "firm", "decisions"))
        if tick == 2 and name == "shipping":
            expected.add("change")
    exact(sorted(view), sorted(expected))
    start, bodies, end = view["public"]
    a, messages, b = view["signal"]
    clock(t, start, end, a, b)
    t = b
    visible = [(at, dict(board)) for at, board in tables]
    if tick and name == "gap_hidden":
        del visible[1][1][SKU]
    prior.publication(bodies, visible)
    exact(messages, signal(name, visible))
    chosen = picks(name, visible)
    exact(view["picks"], chosen)
    lost = name == "lost" and tick == 2
    exact(sorted(view["readers"]), [] if lost else sorted(chosen))
    if chosen and not lost:
        start, code, end = view["crash"]
        clock(t, start, end)
        exact(code, 71)
        t = end
    else:
        exact(view["crash"], None)
    if name == "slow_body" and tick == 1:
        need(type(view["pause"]) is list and len(view["pause"]) == 2)
        begin, stop = view["pause"]
        clock(start, begin, begin + 1100, stop, t)
    else:
        exact(view["pause"], None)
    for key in order:
        stats = methods[key]
        mode, policy = key.split("_")
        inbox = messages.get(policy, [])
        stats["hints"] += len(inbox)
        stats["hint_bytes"] += sum(len(text.encode()) for text in inbox)
        stats["stale_hints"] += len(inbox) if name == "delay" else 0
        if key not in chosen:
            continue
        if tick:
            stats["attempts"] += 1
            stats["first" if tick == 1 else "last"] += 1
            stats[chosen[key]] += 1
        if lost:
            stats["lost"] += 1
            continue
        start, record, end = view["readers"][key]
        clock(t, start, end)
        t = end
        need(t // 1000 < tables[0][0] + 120)
        ticket = prior.review(visible, mode, seen.get(key))
        seen[key] = tick
        exact(
            record,
            {"ticket": ticket, "replay": reply("replay"), "again": reply("empty")},
        )
        stats["opens" if not tick else "reads"] += 1
        stats["open_bytes" if not tick else "fetch_bytes"] += len(bodies[mode].encode())
        stats["reopened"] += 1
        if view["pause"] is not None:
            stats["delayed"] += 1
            stats["delay_ms"] += stop - begin
    return t


def checkout(view, name, order, edit, t, devices, ids):
    actual, t = prior.prior.study.override(view, name, edit, t)
    consent = name != "withdrawn"
    sale = edit["until"]
    firm = min(sale, edit["at"] + 5000)
    auth = view["authorized_at"]
    clock(t, auth, sale - 1)
    if name == "late":
        need(auth >= edit["at"] + 1500)
    exact(view["consent"], consent)
    exact(view["firm"], firm)
    tickets = {k: r[1]["ticket"] for k, r in view["readers"].items() if r[1]["ticket"]}
    allowed = bool(tickets) and consent and auth < firm
    exact(sorted(view["carts"]), [SKU] if allowed else [])
    q = None
    t = auth
    if allowed:
        record = view["carts"][SKU]
        finish.cart(record, SKU, actual, auth, min(sale, actual["until"]))
        q, t = record[1:]
        exact(q["total"], 101000 if name == "shipping" else sum(edit["items"][SKU][:2]))
    exact(sorted(view["decisions"]), sorted(ARMS))
    now = view["decisions"][order[0]]["at"]
    clock(t, now, sale - 1)
    t = now
    args = {
        "sku": SKU,
        "cap": CAP,
        "observed": edit["at"] // 1000,
        "sale": sale,
        "firm": firm,
        "consent": consent,
    }
    for key in order:
        decision = view["decisions"][key]
        exact(decision["at"], now)
        ticket = tickets.get(key)
        if ticket is None:
            expected = "empty"
        elif not consent:
            expected = "withdrawn"
        elif q is None or q["total"] != ticket["total"] or q["until"] != sale:
            expected = "cart"
        elif now - q["at"] >= 1600:
            expected = "stale"
        elif firm - now <= 3630:
            expected = "late"
        else:
            expected = "ready"
        exact(decision["status"], expected)
        exact(run.shop.gate.check(ticket, q, now=now, **args), expected)
        if expected != "ready":
            exact(decision, {"at": now, "status": expected})
            continue
        start, ident, end = decision["send"]
        clock(t, start, end, min(firm - 3631, q["at"] + 1599))
        exact(run.shop.gate.check(ticket, q, now=end, **args), "ready")
        pair = (devices[key]["screen"], ident)
        need(type(ident) is int and ident > 0 and pair not in ids)
        ids.add(pair)
        exact(decision["key"], f"{SKU}={q['total']}")
        t = end
    return max(t + 850, firm + 10)


def paired(cases, left, right):
    """List wins and losses on the same opportunities, including true reversals."""
    out = {"both": [], "neither": [], "left_only": [], "right_only": []}
    for name, events in cases.items():
        a, b = events[left], events[right]
        if not a["eligible"]:
            continue
        if a["timely"] == b["timely"]:
            group = "both" if a["timely"] else "neither"
        else:
            group = "left_only" if a["timely"] else "right_only"
        out[group].append(name)
    return out


def grade(doc):
    # Use the existing cart, price, observation clock and pixel rules. All
    # methods share the same final gate instant and any authorized cart receipt.
    with (
        patch.multiple(prior, run=run, ARMS=ARMS, settings=settings, evidence=evidence),
        patch.object(prior.prior, "checkout", checkout),
    ):
        result = prior.grade(doc)
    result.update(
        public_carts=0,
        restore_carts=0,
        public_cart_bytes=0,
        restore_cart_bytes=0,
        second_cart_bytes=0,
    )
    for i, row in enumerate(doc["cases"]):
        name = row["case"]
        result["restore_carts"] += len(row["rise_carts"])
        result["restore_cart_bytes"] += finish.size(row["rise_carts"])
        for step in row["steps"]:
            result["public_carts"] += len(step["carts"])
            result["public_cart_bytes"] += finish.size(step["carts"])
            result["second_cart_bytes"] += finish.size(step["visit"].get("carts", {}))
        for key, event in result["cases"][name].items():
            stats = result["methods"][key]
            choices = [
                (tick, step["visit"])
                for tick, step in enumerate(row["steps"][1:], 1)
                if key in step["visit"]["picks"]
            ]
            exact(len(choices), 1)
            tick, visit = choices[0]
            event.update(visit=tick, reason=visit["picks"][key], eligible=i < 14)
            review = visit["decisions"][key]["status"] != "empty"
            event["ticket"] = review
            event["needs_cart"] = review and bool(visit["carts"])
            stats["needs_cart"] += event["needs_cart"]
            if event["needs_cart"]:
                stats["cart_bytes_if_separate"] += finish.size(visit["carts"])
            event["decision_ms"] = (
                visit["decisions"][key]["at"] - row["steps"][tick]["edit"][1]["at"]
            )
            exact(
                event["eligible"],
                event["crossing"] is not None and name not in prior.prior.study.HOLD,
            )
            if i < 14:
                stats["eligible_ticket"] += review
                stats["eligible_late"] += visit["decisions"][key]["status"] == "late"
            if event["tick"] is not None:
                exact(event["tick"], tick)
    for stats in result["methods"].values():
        exact(stats["opens"], len(run.CASES))
        exact(stats["attempts"], len(run.CASES))
        exact(stats["attempts"], stats["reads"] + stats["lost"])
        exact(stats["eligible"], 14)
        stats["bytes"] = (
            stats["open_bytes"] + stats["fetch_bytes"] + stats["hint_bytes"]
        )
    exact(
        result["public_carts"] + result["restore_carts"] + result["second_carts"],
        result["carts"],
    )
    result["pairs"] = {
        f"{left}/{right}": paired(result["cases"], left, right)
        for left, right in (
            ("html_fixed", "table_fixed"),
            ("html_wake", "table_wake"),
            ("table_fixed", "follow_fixed"),
            ("table_wake", "follow_wake"),
            ("html_fixed", "html_wake"),
            ("table_fixed", "table_wake"),
            ("follow_fixed", "follow_wake"),
            ("follow_wake", "follow_cross"),
        )
    }
    return result


if __name__ == "__main__":
    result = grade(read())
    for arm, stats in result["methods"].items():
        print(arm, dict(stats))
    print({k: v for k, v in result.items() if k not in ("cases", "methods", "pairs")})
