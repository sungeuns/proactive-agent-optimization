"""Rebuild eight local watch decisions from carts, process exits and sampled pixels."""

import json
from collections import Counter
from unittest.mock import patch

from tools.sale_times import unique

from . import catch_preview_run as run
from . import catch_shop as prior
from .lantern_forecast_trial import canonical, exact
from .lantern_latch_pulse_gap_window_overlap_run_shop import publication
from .lantern_latch_pulse_http import digest, need

s, base, audit = prior.s, prior.base, prior.audit
SKU, CAP = prior.SKU, prior.CAP
reply = prior.study.result
ARMS = (
    "early_html",
    "early_json",
    "early_table",
    "early_run",
    "late_html",
    "late_json",
    "late_table",
    "late_run",
)
FILE = run.FILE
PIN = "2db0a85cc903290dfbfd202664ac10242e411b506214ac2a293c25d173315ef8"


def read():
    raw = FILE.read_bytes()
    doc = json.loads(raw, object_pairs_hook=unique)
    need(digest(raw) == PIN and canonical(doc) == raw)
    return doc


def mode(arm):
    return "run" if arm.endswith("_table") else arm.split("_")[-1]


def settings(at):
    return {
        arm: {
            "sku": SKU,
            "series": "Coast",
            "cap": CAP,
            "stop": at + 120,
            "mode": mode(arm),
            "wait": True,
        }
        for arm in ARMS
    }


def review(tables, arm):
    """All readers skip the middle observation. Only the history contains it."""
    at, amounts = tables[-1]
    if len(tables) == 3 and amounts[SKU] <= CAP:
        previous = tables[:-1] if mode(arm) == "run" else tables[:1]
        for observed, prices in reversed(previous):
            if prices[SKU] > CAP:
                return reply(
                    "review", observed=at, total=amounts[SKU], over_at=observed
                )
    return None


def publications(bodies, tables):
    """Rebuild both current tables and both histories without calling the seller."""
    publication({k: v for k, v in bodies.items() if k != "table"}, tables)
    times = "".join(f"<th>{at}</th>" for at, _ in tables)
    lines = [
        '<!doctype html><html lang="ko"><meta charset="utf-8"><title>배송 포함 가격 이력</title>',
        "<h1>Coast</h1><p>관측 초별 배송 포함 원</p>",
        f"<table><tr><th>상품</th>{times}</tr>",
    ]
    for sku in sorted(tables[-1][1]):
        cells = "".join(f"<td>{board[sku]:,}</td>" for _, board in tables)
        lines.append(f"<tr><th>{sku}</th>{cells}</tr>")
    exact(bodies["table"], "\n".join([*lines, "</table></html>"]))
    raw = bodies["table"].encode()
    need(run.preview.read_table("Coast", raw, tables[-1][0]) == bodies["run"].encode())


def evidence(view, fault, order, tables, edit, t, methods):
    """Predict durable state on restart without executing the inbox or its reviewer."""
    start, bodies, t2 = view["public"]
    s.clock(t, start, t2)
    t = t2
    publications(bodies, tables)
    tick = len(tables) - 1
    keys = {"public", "writes", "readers"}
    writers = order if tick != 1 else ()
    readers = order if tick == 2 else ()
    exact(sorted(view["writes"]), sorted(writers))
    exact(sorted(view["readers"]), sorted(readers))
    if tick:
        keys.update(("carts", "firm", "consent", "decisions"))
    if tick == 2:
        keys.add("after")
        if fault == "shipping":
            keys.add("change")
        if fault in ("no_ack", "hidden_no_ack"):
            keys.add("retry")
    for arm in writers:
        start, response, end = view["writes"][arm]
        s.clock(t, start, end)
        t = end
        exact(response, reply("stored"))
        if tick:
            methods[arm]["bytes"] += len(bodies[arm.split("_")[-1]].encode())
    if fault in {"quote_crash", "final_crash"}:
        keys.add("prior_carts")
        amounts, t = base.carts(view["prior_carts"], edit, t, edit["until"])
        exact(amounts, tables[-1][1])
    killed = fault in {"read_crash", "hidden_crash", "quote_crash", "final_crash"}
    if killed:
        keys.add("killed")
        start, code, end = view["killed"]
        s.clock(t, start, end)
        if "prior_carts" in keys:
            # Child cannot have checked this cart before its process started.
            quote = view["prior_carts"][SKU][1]
            firm = min(edit["until"], edit["at"] + 5000)
            s.clock(start, min(firm - 3631, quote["at"] + 1599))
        t = end
        exact(code, 71)
    exact(sorted(view), sorted(keys))
    for arm in readers:
        start, response, end = view["readers"][arm]
        s.clock(t, start, end)
        t = end
        first = review(tables, arm)
        ticket = first
        if killed and (arm.startswith("early_") or fault == "final_crash"):
            ticket = None
        exact(response, {"ticket": ticket})
        stats = methods[arm]
        stats["before_crash"] += killed and first is not None
        stats["recovered"] += killed and ticket is not None
    need(t // 1000 < tables[0][0] + 120 and t < edit["until"])
    return t


def checkout(view, fault, order, edit, t, devices, ids):
    """Check the independent display record even if the recipient lost confirmation."""
    bound = prior.checkout(view, fault, order, edit, t, devices, ids)
    for arm in order:
        decision = view["decisions"][arm]
        if "send" in decision:
            exact(sorted(decision), ["at", "key", "send", "status"])
            t = decision["send"][2]
        else:
            t = decision["at"]
    if fault:
        if fault in ("no_ack", "hidden_no_ack"):
            exact(sorted(view["retry"]), sorted(ARMS))
            for arm in order:
                start, result, end = view["retry"][arm]
                s.clock(t, start, end, edit["until"] - 1)
                t = end
                exact(result, "empty")
        exact(sorted(view["after"]), sorted(ARMS))
        for arm in order:
            start, result, end = view["after"][arm]
            s.clock(t, start, end, edit["until"] - 1)
            t = end
            status = "empty"
            if fault == "withdrawn":
                status = "withdrawn"
            elif arm.startswith("late_") and fault in {"shipping", "late"}:
                status = "review"
            exact(result, status)
    return max(bound, t)


def ledger(row, earliest, amounts, ids, methods):
    order = row["order"]
    t = earliest
    tables = []
    previous = crossing = None
    for i, (step, amount) in enumerate(zip(row["steps"], amounts, strict=True)):
        exact(sorted(step), ["carts", "edit", "visit"])
        edit, t = audit.edit(step["edit"], t, (amount, 99000), 12000)
        at = edit["at"] // 1000
        if previous:
            need(edit["at"] < previous and at > tables[-1][0])
            need(step["edit"][0] >= row["steps"][0]["edit"][0] + i * 6000 - 1)
        else:
            exact(row["users"], settings(at))
        previous = edit["until"]
        board, t = base.carts(step["carts"], edit, t, previous)
        if tables and board[SKU] <= CAP < tables[-1][1][SKU]:
            need(crossing is None)
            crossing = i
        tables.append((at, board))
        view = step["visit"]
        fault = row["case"] if i == 2 else None
        t = evidence(view, fault, order, tables, edit, t, methods)
        if i:
            t = checkout(view, fault, order, edit, t, row["screens"], ids)
            need(t < previous)
    rise, t = audit.edit(row["rise"], t, (120000, 99000), 12000)
    _, stop = base.carts(row["rise_carts"], rise, t, rise["until"])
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
    for template in doc["templates"]:
        exact(sorted(template.values()), sorted([*run.old.PANELS, "blank"]))
        need(all(len(k) == 64 and bytes.fromhex(k).hex() == k for k in template))
    t = carts = 0
    methods = {arm: Counter() for arm in ARMS}
    cases = {}
    ids = set()
    with patch.object(prior, "ARMS", ARMS):
        for i, (row, (name, amounts)) in enumerate(
            zip(doc["cases"], run.CASES, strict=True)
        ):
            exact(
                sorted(row),
                ["case", "order", "rise", "rise_carts", "screens", "steps", "users"],
            )
            exact(row["case"], name)
            k = i % len(ARMS)
            exact(row["order"], ARMS[k:] + ARMS[:k])
            exact(sorted(row["screens"]), sorted(ARMS))
            for panel in row["screens"].values():
                exact(sorted(panel), ["samples", "screen"])
            crossing, stop = ledger(row, t, amounts, ids, methods)
            carts += 2 * (len(row["steps"]) + 2 + 1)
            carts += 2 * ("prior_carts" in row["steps"][-1]["visit"])
            cases[name] = {
                arm: prior.screen(row, arm, i, t, stop, crossing, methods[arm])
                for arm in ARMS
            }
            t = max(v["samples"][-1][2] for v in row["screens"].values())
    exact(sum(c["shown"] for c in methods.values()), len(ids))
    return {"methods": methods, "cases": cases, "carts": carts, "panels": len(ids)}


if __name__ == "__main__":
    result = grade(read())
    for arm, stats in result["methods"].items():
        print(arm, dict(stats))
    print(result["carts"], "guest carts,", result["panels"], "displays")
