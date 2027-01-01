"""Independently reconcile merchant content, trial arms, gate outcomes and pixel logs."""

import json
from collections import Counter

from tools.sale_times import unique

from . import lantern_latch_pulse_gap_window_overlap_run_shop_run as run
from . import lantern_latch_pulse_gap_window_overlap_shop as study
from .lantern_forecast_trial import canonical, exact
from .lantern_latch_pulse_http import digest, need

s, base, audit = study.s, study.base, study.audit
SKU, PEER = study.SKUS
ARMS = tuple(run.ARMS)
FILE = run.FILE
PIN = "7a070deb4bf9ad386251645c4adf51a5831bb0120d2f68b89d3564eb927e011b"


def read():
    raw = FILE.read_bytes()
    doc = json.loads(raw, object_pairs_hook=unique)
    need(digest(raw) == PIN and canonical(doc) == raw)
    return doc


def expected(tables, mode, wait):
    """Directly inspect original, uncompressed states. No client calls."""
    view = study.result
    at, current = tables[-1]
    if SKU not in tables[1][1]:
        if not wait:
            return view("missed")
        if len(tables) == 2:
            return view("waiting")
        if len(tables) == 3:
            return view("started")
    if len(tables) == 2:
        return view("started")
    if SKU not in current:
        return view("missing")
    start = 1 if len(tables) == 3 else 2
    if current[SKU] <= 100000:
        history = tables[start:-1]
        if mode != "run":
            history = history[:1]
        for t, board in reversed(history):
            if SKU not in board:
                break
            if board[SKU] > 100000:
                return view("review", observed=at, total=current[SKU], over_at=t)
    return view("empty")


def publication(bodies, tables):
    """Rebuild the three public documents independently from the observed guest totals."""
    now, current = tables[-1]
    rows = sorted(current.items())
    text = [
        '<!doctype html><html lang="ko"><meta charset="utf-8"><title>배송 포함 가격</title>',
        f"<h1>Coast</h1><p>관측 초 {now}</p>",
        "<table><tr><th>상품</th><th>배송 포함 원</th></tr>",
        *(f"<tr><td>{k}</td><td>{v:,}</td></tr>" for k, v in rows),
        "</table></html>",
    ]
    recorded = {}
    for _, board in tables:
        recorded = {k: [*recorded.get(k, ()), v] for k, v in board.items()}
    plain = ["OfferWatch-Now-1", "Coast", now, rows]
    history = [
        "OfferWatch-Run-1",
        "Coast",
        [t for t, _ in tables],
        sorted(recorded.items()),
    ]
    exact(
        bodies,
        {
            "html": "\n".join(text),
            "json": json.dumps(plain, separators=(",", ":")),
            "run": json.dumps(history, separators=(",", ":")),
        },
    )


def evidence(visit, order, tables, earliest):
    first, bodies, t = visit["public"]
    s.clock(earliest, first, t)
    publication(bodies, tables)
    exact(sorted(visit["readers"]), sorted(ARMS))
    for arm in order:
        start, reader, end = visit["readers"][arm]
        s.clock(t, start, end)
        mode, wait = run.ARMS[arm]
        reply = expected(tables, mode, wait)
        replay = study.result("missed" if reply["status"] == "missed" else "replay")
        ticket = reply if reply["status"] == "review" else None
        exact(reader, {"first": reply, "repeat": replay, "ticket": ticket})
        t = end
    return t


def checkout(view, name, edit, t, order, devices, ids):
    current, t = study.override(view, name, edit, t)
    sale = edit["until"]
    if name == "late":
        t = max(t, sale - 3500)
    board, t = base.carts(view["carts"], current, t, min(sale, current["until"]))
    quote = view["carts"][SKU][1]
    issued, firm = view["issued"], view["firm"]
    s.clock(t, issued, firm - 1, sale - 1)
    exact(firm, min(issued + 5000, sale))
    exact(view["consent"], name != "withdrawn")
    exact(sorted(view["decisions"]), sorted(ARMS))
    t = issued
    exact(board[SKU], 101000 if name == "shipping" else 99000)
    if name != "shipping":
        exact(quote["until"], sale)
    inputs = {
        "sku": SKU,
        "cap": 100000,
        "observed": edit["at"] // 1000,
        "sale": sale,
        "firm": firm,
        "consent": view["consent"],
    }
    for arm in order:
        ticket = view["readers"][arm][1]["ticket"]
        row = view["decisions"][arm]
        now = row["at"]
        s.clock(t, now, sale - 1)
        t = now
        need(now - quote["at"] < 1600)
        exact(firm - now <= 3630, name == "late")
        expected_status = study.HOLD.get(name, "ready") if ticket else "empty"
        exact(row["status"], expected_status)
        exact(run.shop.gate.check(ticket, quote, now=now, **inputs), expected_status)
        if expected_status != "ready":
            exact(row, {"status": expected_status, "at": now})
            continue
        start, ident, t = row["send"]
        key = (devices[arm]["screen"], ident)
        need(type(ident) is int and ident > 0 and key not in ids)
        ids.add(key)
        exact(row["key"], SKU + "=99000")
        s.clock(now, start, t, min(firm - 3631, quote["at"] + 1599))
        exact(run.shop.gate.check(ticket, quote, now=t, **inputs), "ready")
    return max(t + 850, firm + 10)


def ledger(row, earliest, case, ids):
    name, omit, second, third = case
    tables = []
    previous = 0
    t = earliest
    for i, (step, value) in enumerate(
        zip(row["steps"], (99000, 99000, second, third, 99000), strict=True)
    ):
        edit, t = audit.edit(step["edit"], t, (value, 99000), 12000)
        at = edit["at"] // 1000
        if i:
            need(edit["at"] < previous and at > tables[-1][0])
        previous = edit["until"]
        board, t = base.carts(step["carts"], edit, t, previous)
        if i == omit:
            del board[SKU]
        tables.append((at, board))
        exact("visit" in step, i in (1, 2, 4))
        if i == 1:
            exact(
                row["users"],
                {
                    arm: {
                        "sku": SKU,
                        "series": "Coast",
                        "cap": 100000,
                        "stop": at + 120,
                        "mode": mode,
                        "wait": wait,
                    }
                    for arm, (mode, wait) in run.ARMS.items()
                },
            )
        if "visit" in step:
            view = step["visit"]
            t = evidence(view, row["order"], tables, t)
            need(t < previous and t // 1000 < tables[1][0] + 120)
            if i != 4:
                exact(sorted(view), ["public", "readers"])
                need(not any(v[1]["ticket"] for v in view["readers"].values()))
    t = checkout(view, name, edit, t, row["order"], row["screens"], ids)
    rise, t = audit.edit(row["rise"], t, (120000, 99000), 12000)
    _, stop = base.carts(row["rise_carts"], rise, t, rise["until"])
    return stop


def screen(row, arm, index, prior, stop, stats):
    name = row["case"]
    panel = row["screens"][arm]
    exact(panel["screen"], (index + ARMS.index(arm)) % len(ARMS))
    samples = panel["samples"]
    s.clock(prior, samples[0][0], samples[0][2], row["steps"][0]["edit"][0])
    s.clock(stop, samples[-1][0], samples[-1][2])
    last = row["steps"][-1]
    view = last["visit"]
    decision = view["decisions"][arm]
    mark = decision["at"]
    spans, gap, unknown = s.periods(
        samples, mark, mark, dict.fromkeys(study.SKUS, 99000)
    )
    exact(spans[PEER], [])
    exact(len(spans[SKU]), int("send" in decision))
    stats["frames"] += len(samples)
    stats["unknown"] += unknown
    stats["gap_ms"] = max(stats["gap_ms"], gap)
    ms = margin = 0
    entered = name not in ("edge", "first_low")
    eligible = entered and name not in study.HOLD
    observed = eligible and name != "missing"
    if "send" in decision:
        event = spans[SKU][0]
        need(not event["wrong"] and not event["shared"])
        s.clock(
            decision["send"][0],
            event["first"],
            event["cleared"],
            view["firm"] - 1,
            last["edit"][1]["until"] - 1,
        )
        ms = event["ms"]
        margin = view["firm"] - event["cleared"]
        stats["shown"] += 1
    timely = observed and ms >= 3000
    stats["timely"] += timely
    stats["unwanted"] += not observed and "send" in decision
    stats["eligible"] += eligible
    stats["observable"] += observed
    stats["crossings"] += entered
    stats["ticket"] += decision["status"] != "empty"
    stats["gate_" + decision["status"]] += 1
    return {
        "status": decision["status"],
        "timely": timely,
        "ms": ms,
        "margin_ms": margin,
    }


def grade(doc):
    exact(doc["sources"], run.sources())
    exact(doc["before"], doc["after"])
    exact(sorted(doc["before"]), ["orders", "sessions"])
    exact(doc["before"]["orders"], 0)
    exact(len(doc["templates"]), len(ARMS))
    for template in doc["templates"]:
        exact(sorted(template.values()), sorted([*run.old.PANELS, "blank"]))
        need(all(len(k) == 64 and bytes.fromhex(k).hex() == k for k in template))
    prior = carts = reads = 0
    methods = {arm: Counter() for arm in ARMS}
    cases = {}
    ids = set()
    for i, (row, case) in enumerate(zip(doc["cases"], run.CASES, strict=True)):
        name = case[0]
        exact(row["case"], name)
        index = i % len(ARMS)
        exact(row["order"], ARMS[index:] + ARMS[:index])
        exact(sorted(row["screens"]), sorted(ARMS))
        stop = ledger(row, prior, case, ids)
        carts += 2 * (len(row["steps"]) + 2)
        reads += sum("visit" in step for step in row["steps"])
        cases[name] = {
            arm: screen(row, arm, i, prior, stop, methods[arm]) for arm in ARMS
        }
        prior = max(v["samples"][-1][2] for v in row["screens"].values())
    exact(sum(counter["shown"] for counter in methods.values()), len(ids))
    return {
        "methods": methods,
        "cases": cases,
        "carts": carts,
        "reads": reads,
        "panels": len(ids),
    }


if __name__ == "__main__":
    print(json.dumps(grade(read()), sort_keys=True))
