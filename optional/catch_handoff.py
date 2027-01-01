"""Offline checks for eight isolated receivers, timed cart checks and pixel evidence."""

import json
from collections import Counter
from unittest.mock import patch

from tools.sale_times import unique

from . import catch_handoff_run as run
from . import catch_shop as prior
from .lantern_forecast_trial import canonical, exact
from .lantern_latch_pulse_gap_window_overlap_run_shop import publication
from .lantern_latch_pulse_http import digest, need

s, base, audit = prior.s, prior.base, prior.audit
SKU, CAP = prior.SKU, prior.CAP
ARMS = (
    "html_a",
    "json_a",
    "run_a",
    "html_ab",
    "json_ab",
    "run_ab",
    "legacy_html_ab",
    "legacy_run_ab",
)
FILE = run.FILE
PIN = "19aa7f9270cc113171386d3292b125a08f15d0e5065ea5f06b0bc42fe4d6c42b"


def read():
    raw = FILE.read_bytes()
    doc = json.loads(raw, object_pairs_hook=unique)
    need(digest(raw) == PIN and canonical(doc) == raw)
    return doc


def mode(arm):
    return arm.split("_")[-2]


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


def review(tables, last, arm):
    """Infer the freshest crossing from the actual cart readings and last receipt."""
    if last is None:
        return None
    at, board = tables[-1]
    if board[SKU] > CAP:
        return None
    start = tables[last:-1] if mode(arm) == "run" else [tables[last]]
    for over, prices in reversed(start):
        if prices[SKU] > CAP:
            return prior.study.result(
                "review", observed=at, total=board[SKU], over_at=over
            )
    return None


def schedule(name, tick):
    if tick == 2:
        if name in {"crash", "crash_hidden"}:
            return ["crash", "ok"]
        if name == "end_a":
            return ["lost", "ok"]
    if tick == 1:
        if name in {"short_both", "hidden_both", "rebound_both", "crash_hidden"}:
            return ["lost", "lost"]
        if name in {"short_a", "hidden_a", "rebound_a"}:
            return ["lost", "ok"]
    return ["ok"]


def evidence(view, name, order, tables, t, seen, methods):
    """Replay transport decisions independently from saved primary or backup replies."""
    start, bodies, end = view["public"]
    s.clock(t, start, end)
    t = end
    publication(bodies, tables)
    tick = len(tables) - 1
    expected = {"paths", "public", "readers"}
    if tick:
        expected.update(("carts", "consent", "firm", "decisions"))
        if tick == 2 and name == "shipping":
            expected.add("change")
    exact(sorted(view), sorted(expected))
    pending = {}
    reply = prior.study.result
    for path_index, (log, status) in enumerate(
        zip(view["paths"], schedule(name, tick), strict=True)
    ):
        start, body, end = log
        s.clock(t, start, end)
        t = end
        path = "b" if path_index else "a"
        replies = {}
        for arm in order:
            if path == "b" and not arm.endswith("_ab"):
                continue
            stats = methods[arm]
            if tick:
                stats["attempts"] += 1
                stats["bytes"] += len(bodies[mode(arm)].encode("utf-8"))
                stats["backups"] += path == "b"
                stats["lost"] += status == "lost"
                stats["crashes"] += status == "crash"
                stats["delivered"] += status != "lost"
                stats["receipts"] += status == "ok"
            if status == "lost":
                continue
            last = seen.get(arm)
            if last == tick:
                # A secondary copy after a lost process result cannot create a new
                # notification. The durable review must still be available.
                replies[arm] = reply("replay")
                stats["replay"] += 1
                continue
            ticket = review(tables, last, arm)
            seen[arm] = tick
            durable = not arm.startswith("legacy_")
            pending[arm] = ticket if durable or status == "ok" else None
            if status == "ok":
                if durable:
                    replies[arm] = reply("stored")
                else:
                    replies[arm] = ticket or reply("empty" if tick else "started")
        exact(body, {"path": path, "status": status, "responses": replies})
    exact(sorted(view["readers"]), sorted(ARMS))
    for arm in order:
        start, reader, end = view["readers"][arm]
        s.clock(t, start, end)
        t = end
        need(t // 1000 < tables[0][0] + 120)
        take = tick > 0 and arm in pending and not arm.startswith("legacy_")
        if take:
            methods[arm]["taken"] += 1
        exact(
            reader,
            {"ticket": pending.get(arm), "again": reply("empty") if take else None},
        )
    return t


def ledger(row, earliest, amounts, ids, methods):
    name, order = row["case"], row["order"]
    t = earliest
    tables, seen = [], {}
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
        t = evidence(view, name, order, tables, t, seen, methods)
        need(t < previous)
        if i:
            t = prior.checkout(
                view,
                name if i == 2 else None,
                order,
                edit,
                t,
                row["screens"],
                ids,
            )
            for decision in view["decisions"].values():
                if "send" in decision:
                    exact(sorted(decision), ["at", "key", "send", "status"])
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
    # The previous six-screen experiment used identical gate, display and clock rules.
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
