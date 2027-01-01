"""Offline reconstruction of seller publications, lost packets, carts and six desktops."""

import json
from collections import Counter

from tools.sale_times import unique

from . import catch_shop_run as run
from . import lantern_latch_pulse_gap_window_overlap_shop as study
from .lantern_forecast_trial import canonical, exact
from .lantern_latch_pulse_http import digest, need

s, base, audit = study.s, study.base, study.audit
SKU, PEER = study.SKUS
ARMS = ("html", "history", "frequent", "on_drop", "pair", "repeat")
FILE = run.FILE
PIN = "457ffab54a079dc7841c80619aeeda9724cb605ef0b55a4b253c60a968ffdb8b"
CAP = 100000


def read():
    raw = FILE.read_bytes()
    doc = json.loads(raw, object_pairs_hook=unique)
    need(digest(raw) == PIN and canonical(doc) == raw)
    return doc


def publication(tables):
    """Reconstruct public bytes without either publisher. Both items must be present."""
    tick = len(tables) - 1
    now, current = tables[-1]
    rows = sorted(current.items())
    text = [
        '<!doctype html><html lang="ko"><meta charset="utf-8"><title>배송 포함 가격</title>',
        f"<h1>Coast</h1><p>관측 초 {now}</p>",
        "<table><tr><th>상품</th><th>배송 포함 원</th></tr>",
        *(f"<tr><td>{k}</td><td>{v:,}</td></tr>" for k, v in rows),
        "</table></html>",
    ]
    result = {"html": "\n".join(text)}
    if tick in (0, 2):
        history = [
            "OfferWatch-Run-1",
            "Coast",
            [t for t, _ in tables],
            [[k, [prices[k] for _, prices in tables]] for k, _ in rows],
        ]
        result["history"] = json.dumps(history, separators=(",", ":"))
    if tick > 0:
        for arm in ("pair", "repeat"):
            drops = []
            for sku, _ in rows:
                values = [prices[sku] for _, prices in tables]
                if arm == "repeat" and tick == 2 and values[0] > max(values[1:]):
                    drops.append([sku, values])
                elif values[-2] > values[-1]:
                    drops.append([sku, values[-2:]])
            result[arm] = (
                json.dumps(
                    ["OfferWatch-Catch-1", "Coast", tick, drops], separators=(",", ":")
                )
                if drops
                else ""
            )
    return result


def targets(name, tick, values):
    """Derive contacts from the saved prices and the pre-set failure schedule."""
    if not tick:
        return set(ARMS[:4])
    devices = {"html", "history"} if tick == 2 else set()
    if tick == 1 and name in {"offline_short", "reconnect"}:
        return devices
    devices.add("frequent")
    if name == "double_loss" or (tick == 1 and name in {"rebound", "further"}):
        return devices
    if values[-1] < values[-2]:
        devices.update(("on_drop", "pair", "repeat"))
    elif tick == 2 and values[0] > max(values[1:]):
        devices.add("repeat")
    return devices


def evidence(visit, name, order, tables, t, seen, methods):
    start, body, end = visit["public"]
    s.clock(t, start, end)
    t = end
    exact(body, publication(tables))
    times = [h for h, _ in tables]
    values = [prices[SKU] for _, prices in tables]
    tick = len(tables) - 1
    recipients = targets(name, tick, values)
    exact(sorted(visit["readers"]), sorted(recipients))
    for arm in order:
        if arm not in recipients:
            continue
        start, reply, end = visit["readers"][arm]
        s.clock(t, start, end)
        t = end
        need(t // 1000 < times[0] + 120)
        methods[arm]["reads"] += 1
        if tick:
            methods[arm]["updates"] += 1
        prior = seen.get(arm, -1)
        ticket = None
        if arm in {"pair", "repeat"}:
            # Read all adjacent pairs. The later price may diverge, but must stay eligible.
            earliest = tick if arm == "pair" else 1
            for i in range(earliest, tick + 1):
                if (
                    i > prior
                    and values[i - 1] > CAP
                    and all(p <= CAP for p in values[i:])
                ):
                    ticket = study.result(
                        "review",
                        observed=times[tick],
                        over_at=times[i - 1],
                        total=values[tick],
                    )
                    prior = i
            seen[arm] = prior
            exact(reply, {"seen": prior, "ticket": ticket, "repeat": None})
        else:
            if tick and values[tick] <= CAP:
                previous = (
                    range(tick - 1, prior - 1, -1) if arm == "history" else [prior]
                )
                over = next((i for i in previous if values[i] > CAP), None)
                if over is not None:
                    ticket = study.result(
                        "review",
                        observed=times[tick],
                        over_at=times[over],
                        total=values[tick],
                    )
            first = ticket or study.result("empty" if tick else "started")
            exact(
                reply,
                {"first": first, "ticket": ticket, "repeat": study.result("replay")},
            )
            seen[arm] = tick
    return t


def checkout(view, fault, order, edit, t, devices, ids):
    current, t = study.override(view, fault, edit, t)
    if fault == "late":
        t = max(t, edit["at"] + 1500)
    sale = edit["until"]
    board, t = base.carts(view["carts"], current, t, min(current["until"], sale))
    quote = view["carts"][SKU][1]
    exact(board[SKU], 101000 if fault == "shipping" else sum(edit["items"][SKU][:2]))
    if fault != "shipping":
        exact(quote["until"], sale)
    firm = view["firm"]
    exact(firm, min(edit["at"] + 5000, sale))
    exact(view["consent"], fault != "withdrawn")
    exact(sorted(view["decisions"]), sorted(ARMS))
    inputs = {
        "sku": SKU,
        "cap": CAP,
        "observed": edit["at"] // 1000,
        "sale": sale,
        "firm": firm,
        "consent": view["consent"],
    }
    for arm in order:
        ticket = view["readers"][arm][1]["ticket"] if arm in view["readers"] else None
        decision = view["decisions"][arm]
        now = decision["at"]
        s.clock(t, now, sale - 1)
        t = now
        status = "empty"
        if ticket:
            if fault in {"shipping", "withdrawn"}:
                status = study.HOLD[fault]
            elif now - quote["at"] >= 1600:
                status = "stale"
            elif firm - now <= 3630:
                status = "late"
            else:
                status = "ready"
        exact(decision["status"], status)
        exact(run.shop.gate.check(ticket, quote, now=now, **inputs), status)
        if status != "ready":
            exact(decision, {"at": now, "status": status})
            continue
        start, ident, t = decision["send"]
        key = (devices[arm]["screen"], ident)
        need(type(ident) is int and ident > 0 and key not in ids)
        ids.add(key)
        exact(decision["key"], f"{SKU}={board[SKU]}")
        s.clock(now, start, t, min(firm - 3631, quote["at"] + 1599))
        exact(run.shop.gate.check(ticket, quote, now=t, **inputs), "ready")
    return max(t + 850, firm + 10)


def ledger(row, prior, amounts, ids, methods):
    name = row["case"]
    t = prior
    tables = []
    seen = {}
    last = None
    crossing = None
    for i, (step, amount) in enumerate(zip(row["steps"], amounts, strict=True)):
        edit, t = audit.edit(step["edit"], t, (amount, 99000), 12000)
        at = edit["at"] // 1000
        if last:
            need(edit["at"] < last["until"] and at > tables[-1][0])
            # The time between registrations is scheduled. The actual PHP save
            # and the time available for display are measured independently.
            need(step["edit"][0] >= row["steps"][0]["edit"][0] + i * 6000 - 1)
        last = edit
        board, t = base.carts(step["carts"], edit, t, edit["until"])
        if tables and board[SKU] <= CAP < tables[-1][1][SKU]:
            need(crossing is None)
            crossing = i
        tables.append((at, board))
        view = step["visit"]
        t = evidence(view, name, row["order"], tables, t, seen, methods)
        need(t < edit["until"])
        if i == 0:
            exact(
                row["users"],
                {
                    arm: {
                        "sku": SKU,
                        "series": "Coast",
                        "cap": CAP,
                        "stop": at + 120,
                        "mode": "run" if arm == "history" else "html",
                        "wait": True,
                    }
                    for arm in ARMS[:4]
                },
            )
            exact(sorted(view), ["public", "readers"])
        else:
            t = checkout(
                view,
                name if i == 2 else None,
                row["order"],
                edit,
                t,
                row["screens"],
                ids,
            )
    rise, t = audit.edit(row["rise"], t, (120000, 99000), 12000)
    _, stop = base.carts(row["rise_carts"], rise, t, rise["until"])
    return crossing, stop


def screen(row, arm, index, prior, stop, crossing, stats):
    name = row["case"]
    panel = row["screens"][arm]
    exact(panel["screen"], (index + ARMS.index(arm)) % len(ARMS))
    samples = panel["samples"]
    steps = row["steps"]
    s.clock(prior, samples[0][0], samples[0][2], steps[0]["edit"][0])
    s.clock(stop, samples[-1][0], samples[-1][2])
    attempts = [step["visit"]["decisions"][arm] for step in steps[1:]]
    sends = [i for i, d in enumerate(attempts, 1) if "send" in d]
    need(len(sends) <= 1)
    tick = sends[0] if sends else None
    total = steps[tick]["carts"][SKU][1]["total"] if tick else None
    spans, gap, unknown = s.periods(
        samples, attempts[0]["at"], attempts[1]["at"], {SKU: total, PEER: 99000}
    )
    exact(spans[PEER], [])
    exact(len(spans[SKU]), len(sends))
    stats["frames"] += len(samples)
    stats["gap_ms"] = max(stats["gap_ms"], gap)
    stats["unknown"] += unknown
    eligible = crossing is not None and name not in study.HOLD
    stats["crossings"] += crossing is not None
    stats["eligible"] += eligible
    for decision in attempts:
        stats["ticket"] += decision["status"] != "empty"
        stats["gate_" + decision["status"]] += 1
    output = {
        "status": [a["status"] for a in attempts],
        "tick": tick,
        "crossing": crossing,
        "total": total,
        "ms": 0,
        "margin_ms": None,
        "from_edit_ms": None,
        "from_entry_ms": None,
        "cleared_from_entry_ms": None,
    }
    if sends:
        step = steps[tick]
        view = step["visit"]
        event = spans[SKU][0]
        need(not event["wrong"] and not event["shared"])
        s.clock(
            attempts[tick - 1]["send"][0],
            event["first"],
            event["cleared"],
            view["firm"] - 1,
            step["edit"][1]["until"] - 1,
        )
        need(total <= CAP)
        if crossing is not None:
            need(
                crossing <= tick
                and all(
                    d["carts"][SKU][1]["total"] <= CAP
                    for d in steps[crossing : tick + 1]
                )
            )
            output["from_entry_ms"] = event["first"] - steps[crossing]["edit"][1]["at"]
            output["cleared_from_entry_ms"] = (
                event["cleared"] - steps[crossing]["edit"][1]["at"]
            )
        output["ms"] = event["ms"]
        output["margin_ms"] = view["firm"] - event["cleared"]
        output["from_edit_ms"] = event["first"] - step["edit"][1]["at"]
        stats["shown"] += 1
        stats["unwanted"] += not eligible
    timely = eligible and output["ms"] >= 3000
    output["timely"] = timely
    stats["timely"] += timely
    stats["first_tick"] += timely and tick == crossing
    stats["entry_5s"] += timely and output["cleared_from_entry_ms"] < 5000
    return output


def grade(doc):
    exact(doc["sources"], run.sources())
    exact(doc["before"], doc["after"])
    exact(sorted(doc["before"]), ["orders", "sessions"])
    exact(doc["before"]["orders"], 0)
    exact(len(doc["templates"]), len(ARMS))
    for template in doc["templates"]:
        exact(sorted(template.values()), sorted([*run.old.PANELS, "blank"]))
        need(all(len(k) == 64 and bytes.fromhex(k).hex() == k for k in template))
    prior = carts = 0
    methods = {arm: Counter() for arm in ARMS}
    cases = {}
    ids = set()
    for i, (row, (name, amounts)) in enumerate(
        zip(doc["cases"], run.CASES, strict=True)
    ):
        exact(row["case"], name)
        k = i % len(ARMS)
        exact(row["order"], ARMS[k:] + ARMS[:k])
        exact(sorted(row["screens"]), sorted(ARMS))
        crossing, stop = ledger(row, prior, amounts, ids, methods)
        carts += 2 * (len(row["steps"]) + 2 + 1)
        cases[name] = {
            arm: screen(row, arm, i, prior, stop, crossing, methods[arm])
            for arm in ARMS
        }
        prior = max(v["samples"][-1][2] for v in row["screens"].values())
    exact(sum(c["shown"] for c in methods.values()), len(ids))
    return {"methods": methods, "cases": cases, "carts": carts, "panels": len(ids)}


if __name__ == "__main__":
    result = grade(read())
    for arm, stats in result["methods"].items():
        print(arm, dict(stats))
    print(result["carts"], "guest carts,", result["panels"], "displays")
