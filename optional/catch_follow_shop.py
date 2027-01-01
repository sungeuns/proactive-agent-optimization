"""Offline replay against real guest totals, seller omissions and display samples."""

import json
from collections import Counter
from unittest.mock import patch

from tools.sale_times import unique

from . import catch_follow_shop_run as run
from . import catch_handoff as audit
from . import catch_shop as prior
from .lantern_forecast_trial import canonical, exact
from .lantern_latch_pulse_http import digest, need

ARMS = ("html", "json", "table", "run", "follow", "poll")
SKU, CAP = prior.SKU, prior.CAP
FILE = run.FILE
PIN = "9f67fe3d43479fc3bb1002ecb4abec27c9969d37724178745d778388e0f8b51a"


def read():
    raw = FILE.read_bytes()
    doc = json.loads(raw, object_pairs_hook=unique)
    need(digest(raw) == PIN and canonical(doc) == raw)
    return doc


def settings(at):
    common = {"sku": SKU, "series": "Coast", "cap": CAP, "stop": at + 120}
    modes = {"table": "run", "poll": "html"}
    return {
        arm: common
        if arm == "follow"
        else common | {"mode": modes.get(arm, arm), "wait": True}
        for arm in ARMS
    }


def publication(bodies, tables):
    """Rebuild all five formats from the public part of the independent cart log."""
    expected = ("html", "json", "run")
    exact(sorted(bodies), sorted((*expected, "table", "follow")))
    audit.publication({k: bodies[k] for k in expected}, tables)
    _, _, times, rows = json.loads(bodies["run"])
    header = "".join(f"<th>{n}</th>" for n in times)
    text = [
        '<!doctype html><html lang="ko"><meta charset="utf-8"><title>배송 포함 가격 이력</title>',
        "<h1>Coast</h1><p>관측 초별 배송 포함 원</p>",
        f"<table><tr><th>상품</th>{header}</tr>",
    ]
    for sku, prices in rows:
        blanks = "<td></td>" * (len(times) - len(prices))
        values = "".join(f"<td>{v:,}</td>" for v in prices)
        text.append(f"<tr><th>{sku}</th>{blanks}{values}</tr>")
    text.append("</table></html>")
    exact(bodies["table"], "\n".join(text))
    prev, old, journal = 0, {}, ""
    for at, current in tables:
        edits = [
            [sku, current.get(sku)]
            for sku in sorted(prior.study.SKUS)
            if old.get(sku) != current.get(sku)
        ]
        page = ["OfferWatch-Pages-1", "Coast", prev, at, [[at, edits]] if edits else []]
        journal += json.dumps(page, separators=(",", ":")) + "\n"
        prev, old = at, current
    exact(bodies["follow"], journal)


def review(tables, arm, last):
    """Only received rows count for latest quotes. Missing rows break continuity."""
    at, prices = tables[-1]
    if last is None or SKU not in prices or prices[SKU] > CAP:
        return None
    history = tables[last:-1] if arm in ("table", "run", "follow") else [tables[last]]
    for over, row in reversed(history):
        if SKU not in row:
            break
        if row[SKU] > CAP:
            return prior.study.result(
                "review", observed=at, total=prices[SKU], over_at=over
            )
    return None


def evidence(view, name, order, tables, t, seen, methods):
    tick = len(tables) - 1
    expected = {"public", "crash", "readers"}
    if tick:
        expected.update(("carts", "consent", "firm", "decisions"))
        if tick == 2 and name == "shipping":
            expected.add("change")
    exact(sorted(view), sorted(expected))
    start, bodies, end = view["public"]
    prior.s.clock(t, start, end)
    t = end
    visible = [(at, dict(board)) for at, board in tables]
    if name.startswith("gap_") and tick:
        del visible[1][1][SKU]
    publication(bodies, visible)
    attempts = ["poll"] if tick == 1 else order
    lost = name == "lost" and tick == 2
    delivered = [] if lost else attempts
    exact(sorted(view["readers"]), sorted(delivered))
    if lost:
        exact(view["crash"], None)
    else:
        start, code, end = view["crash"]
        prior.s.clock(t, start, end)
        exact(code, 71)
        t = end
    for arm in attempts:
        stats = methods[arm]
        stats["attempts"] += 1
        if lost:
            stats["lost"] += 1
            continue
        start, answer, end = view["readers"][arm]
        prior.s.clock(t, start, end)
        t = end
        need(t // 1000 < tables[0][0] + 120)
        ticket = review(visible, arm, seen.get(arm))
        seen[arm] = tick
        exact(
            answer,
            {
                "ticket": ticket,
                "again": prior.study.result("empty"),
                "replay": prior.study.result("replay"),
            },
        )
        stats["reopened"] += 1
        stats["bytes"] += len(bodies["html" if arm == "poll" else arm].encode())
    return t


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
        exact(sorted(template.values()), sorted([*run.trial.old.PANELS, "blank"]))
        need(all(len(k) == 64 and bytes.fromhex(k).hex() == k for k in template))
    t = carts = checks = crashes = 0
    methods = {arm: Counter() for arm in ARMS}
    cases, ids = {}, set()
    # Only the publications and delivery schedule differ from the existing
    # isolated lab. Reuse its WooCommerce, gate, sampling and timing checks.
    with (
        patch.object(prior, "ARMS", ARMS),
        patch.multiple(audit, settings=settings, evidence=evidence),
    ):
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
            crossing, stop = audit.ledger(row, t, amounts, ids, methods)
            for step in row["steps"]:
                carts += len(step["carts"])
                checks += len(step["visit"].get("carts", {}))
                crashes += step["visit"]["crash"] is not None
            carts += len(row["rise_carts"])
            gap = name.startswith("gap_")
            cases[name] = {}
            for arm in ARMS:
                exact(sorted(row["screens"][arm]), ["samples", "screen"])
                stats = methods[arm]
                out = prior.screen(
                    row, arm, i, t, stop, None if gap else crossing, stats
                )
                out["physical_crossing"] = crossing
                out["unproved"] = gap and out["tick"] is not None
                stats["unproved"] += out["unproved"]
                stats["missing_cases"] += gap
                cases[name][arm] = out
            t = max(v["samples"][-1][2] for v in row["screens"].values())
    exact(sum(c["shown"] for c in methods.values()), len(ids))
    return {
        "methods": methods,
        "cases": cases,
        "carts": carts + checks,
        "second_carts": checks,
        "panels": len(ids),
        "crashes": crashes,
        "orders": doc["after"]["orders"],
    }


if __name__ == "__main__":
    result = grade(read())
    for arm, stats in result["methods"].items():
        print(arm, dict(stats))
    print({k: v for k, v in result.items() if k not in ("methods", "cases")})
