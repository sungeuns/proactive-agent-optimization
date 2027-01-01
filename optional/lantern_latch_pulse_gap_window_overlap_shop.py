"""Check published content, persistent tickets and displayed pixels against all carts."""

import json
from collections import Counter

from tools.sale_times import unique

from . import lantern_latch_pulse_gap_window_overlap_shop_run as run
from . import lantern_latch_pulse_gap_window_recheck_shop as check
from .lantern_forecast_trial import canonical, exact
from .lantern_latch_pulse_http import digest, need

base, s, audit = check.base, check.s, check.pair.audit
SKU, PEER = SKUS = run.SKUS
ARMS = run.ARMS
CAP = 100000
FILE = run.FILE
PIN = "e160fc98acf60550db8a51f2aab921d4f661d3d7765010938e738b207f4d6a6c"
HOLD = {
    "stock": "cart",
    "cheaper": "cart",
    "shipping": "cart",
    "withdrawn": "withdrawn",
    "late": "late",
    "stale": "stale",
}


def read():
    raw = FILE.read_bytes()
    doc = json.loads(raw, object_pairs_hook=unique)
    need(digest(raw) == PIN and canonical(doc) == raw)
    return doc


def expected(tables):
    """Direct quadratic reference from guest checkout amounts, independent of the JS stack."""
    times = [t for t, _ in tables]
    highs = {}
    rows = []
    for k in SKUS:
        values = [b[k] for _, b in tables]
        highs[k] = [
            values[-1],
            *max((v, t) for t, v in zip(times, values, strict=True)),
        ]
        points = [
            [i, v] for i, v in enumerate(values) if all(x < v for x in values[i + 1 :])
        ]
        rows.append([k, points])
    return ["OfferWatch-Trail-1", "Coast", times, rows], highs


def publication(doc, tables):
    packet, highs = expected(tables)
    raw = json.dumps(packet, separators=(",", ":")).encode()
    wire = doc["body"]
    exact(sorted(wire), sorted(ARMS))
    exact(doc["params"], {"uri": "offerwatch://local/prices"})
    exact(doc["protocol"], "2025-11-25")
    need(wire["trail_mcp"].encode() == raw == run.unpack(wire["trail_html"]))
    exact(json.loads(wire["high_json"], object_pairs_hook=unique), highs)
    for arm in ARMS[:2]:
        exact(run.base.paths.decode(arm, wire[arm].encode()), tables[-1][1])
    return highs[SKU]


def result(status, **extra):
    return {
        "status": status,
        "scheduled": False,
        "sent": False,
        "may_display": False,
        **extra,
    }


def evidence(visit, order, tables, prior, stamp):
    first, provider, t = visit["public"]
    s.clock(stamp, first, t)
    at, board = tables[-1]
    value, peak, when = publication(provider, tables)
    exact(sorted(visit["readers"]), sorted(ARMS))
    # The oracle can inspect every intermediate change, even when neither endpoint moved.
    over = next(
        (
            x
            for x, b in reversed(tables[:-1])
            if prior and x >= prior and b[SKU] > CAP and value <= CAP
        ),
        None,
    )
    for arm in order:
        start, decoded, end = visit["readers"][arm]
        s.clock(t, start, end)
        t = end
        which = over
        if not arm.startswith("trail"):
            before = dict(tables)[prior][SKU] if prior else None
            which = prior if prior and before > CAP and value <= CAP else None
            if arm == "high_json" and prior and when >= prior and value <= CAP < peak:
                which = when
        ticket = (
            result("review", observed=at, total=board[SKU], over_at=which)
            if which
            else None
        )
        if arm.startswith("trail"):
            logs = decoded["log"]
            ticks = [tick for tick, _ in logs]
            s.clock(start // 1000, *ticks, end // 1000)
            need(ticks[0] >= at and (not prior or ticks[-1] - prior < 10800))
            if prior:
                empty = result("empty")
                replay = result("replay", through=at, pending=False)
                replies = [
                    result("advanced", through=at, pending=ticket is not None),
                    ticket or empty,
                    replay,
                    empty,
                    replay,
                ]
            else:
                replies = [result("started", through=at)]
            exact([v for _, v in logs], replies)
            exact(decoded, {"ticket": ticket, "log": logs})
        else:
            exact(decoded, {"ticket": ticket, "receipt": [at, value]})
    return t, bool(over), bool(value <= CAP < peak)


def override(view, name, edit, t):
    exact("change" in view, name in {"cheaper", "stock", "shipping"})
    if name == "stock":
        return base.edit(view["change"], t, run.LOW, run.base.NORMAL, "stock", edit)
    if name == "cheaper":
        return audit.edit(view["change"], t, (98000, 99000), 12000)
    if name == "shipping":
        start, updated, end = view["change"]
        s.clock(t, start, updated["at"], end, updated["until"] - 1)
        need(
            start - 999 <= updated["begin"] <= updated["at"]
            and updated["begin"] % 1000 == 0
        )
        exact(updated["until"], updated["begin"] + 12000)
        exact(updated["regular"], edit["regular"])
        exact(updated["items"], {k: [95000, 6000, True] for k in SKUS})
        return updated, end
    return edit, t


def decisions(visit, name, order, edit, t, devices, ids):
    current, t = override(visit, name, edit, t)
    sale = edit["until"]
    if name == "late":
        t = max(t, sale - 3500)
    board, t = base.carts(visit["carts"], current, t, min(current["until"], sale))
    quote = visit["carts"][SKU][1]
    issued, firm = visit["issued"], visit["firm"]
    s.clock(t, issued, firm - 1, sale - 1)
    exact(firm, min(issued + 5000, sale))
    exact(visit["consent"], name != "withdrawn")
    exact(sorted(visit["decisions"]), sorted(ARMS))
    t = issued
    for arm in order:
        ticket = visit["readers"][arm][1]["ticket"]
        row = visit["decisions"][arm]
        now = row["at"]
        s.clock(t, now, sale - 1)
        t = now
        exact(now - quote["at"] >= 1600, name == "stale")
        exact(firm - now <= 3630, name == "late")
        if name in ("cheaper", "stock", "shipping"):
            exact(
                board[SKU], {"cheaper": 98000, "stock": None, "shipping": 101000}[name]
            )
        else:
            exact(board[SKU], 99000)
            exact(quote["until"], sale)
        want = HOLD.get(name, "ready") if ticket else "empty"
        exact(row["status"], want)
        inputs = {
            "sku": SKU,
            "cap": CAP,
            "observed": edit["at"] // 1000,
            "sale": sale,
            "firm": firm,
            "consent": visit["consent"],
        }
        exact(run.gate.check(ticket, quote, now=now, **inputs), want)
        if want != "ready":
            exact(row, {"status": want, "at": now})
            continue
        start, ident, t = row["send"]
        screen = devices[arm]["screen"]
        key = (screen, ident)
        need(type(ident) is int and ident > 0 and key not in ids)
        ids.add(key)
        exact(row["key"], SKU + "=99000")
        s.clock(now, start, t, min(firm - 3631, quote["at"] + 1599))
        exact(run.gate.check(ticket, quote, now=t, **inputs), "ready")
    return max(t + 850, firm + 10)


def ledger(row, prior, hidden, ids):
    t = prior
    tables = []
    cursor = None
    last = None
    windows = []
    for i, (step, pair) in enumerate(
        zip(
            row["steps"],
            (run.LOW, run.LOW, run.HIGH, run.LOW, hidden, run.LOW),
            strict=True,
        )
    ):
        edit, t = audit.edit(step["edit"], t, pair, 12000)
        at = edit["at"] // 1000
        if last:
            need(edit["at"] < last["until"] and at > tables[-1][0])
        last = edit
        board, t = base.carts(step["carts"], edit, t, edit["until"])
        tables.append((at, board))
        exact("visit" in step, i in (1, 2, 3, 5))
        if "visit" not in step:
            continue
        view = step["visit"]
        t, enter, naive = evidence(view, row["order"], tables, cursor, t)
        need(t < edit["until"])
        cursor = at
        if i == 1:
            exact(
                row["config"],
                {"cap": CAP, "sku": SKU, "series": "Coast", "stop": at + 120},
            )
            need(t // 1000 < row["steps"][2]["edit"][1]["at"] // 1000)
        need(t // 1000 < row["config"]["stop"])
        if i in (3, 5):
            name = "ordinary" if i == 3 else row["case"]
            t = decisions(view, name, row["order"], edit, t, row["screens"], ids)
            windows.append(
                (view, enter, enter and name not in HOLD, naive, edit["until"])
            )
        else:
            need(not enter and "decisions" not in view)
    rise, t = audit.edit(row["rise"], t, run.HIGH, 12000)
    _, stop = base.carts(row["rise_carts"], rise, t, rise["until"])
    return windows, stop


def screens(row, arm, index, prior, stop, windows, counter):
    panel = row["screens"][arm]
    exact(panel["screen"], (index + ARMS.index(arm)) % len(ARMS))
    samples = panel["samples"]
    s.clock(prior, samples[0][0], samples[0][2], row["steps"][0]["edit"][0])
    s.clock(stop, samples[-1][0], samples[-1][2])
    attempts = [view["decisions"][arm] for view, *_ in windows]
    spans, gap, unknown = s.periods(
        samples, attempts[0]["at"], attempts[-1]["at"], dict.fromkeys(SKUS, 99000)
    )
    exact(spans[PEER], [])
    exact(len(spans[SKU]), sum("send" in d for d in attempts))
    counter["frames"] += len(samples)
    counter["unknown"] += unknown
    counter["gap_ms"] = max(gap, counter["gap_ms"])
    events = iter(spans[SKU])
    out = []
    for i, (decision, (view, enter, valid, _, until)) in enumerate(
        zip(attempts, windows, strict=True)
    ):
        ms = margin = 0
        if "send" in decision:
            event = next(events)
            need(not event["wrong"] and not event["shared"])
            s.clock(
                decision["send"][0],
                event["first"],
                event["cleared"],
                view["firm"] - 1,
                until - 1,
            )
            ms = event["ms"]
            margin = view["firm"] - event["cleared"]
            counter["shown"] += 1
            counter["unwanted"] += not valid
        success = valid and ms >= 3000
        counter["ordinary" if i == 0 else "again"] += success
        counter["eligible"] += valid
        counter["timely"] += success
        counter["crossings"] += enter
        counter["ticket"] += decision["status"] != "empty"
        counter["gate_" + decision["status"]] += 1
        out.append(
            {
                "status": decision["status"],
                "ms": ms,
                "margin_ms": margin,
                "timely": success,
            }
        )
    return out


def grade(doc):
    exact(doc["sources"], run.sources())
    exact(doc["before"], doc["after"])
    exact(sorted(doc["before"]), ["orders", "sessions"])
    exact(doc["before"]["orders"], 0)
    exact(len(doc["templates"]), len(ARMS))
    for template in doc["templates"]:
        exact(sorted(template.values()), sorted([*run.old.PANELS, "blank"]))
        need(all(len(k) == 64 and bytes.fromhex(k).hex() == k for k in template))
    prior = duplicates = carts = mcp = 0
    methods = {arm: Counter() for arm in ARMS}
    cases = {}
    ids = set()
    for i, (row, (name, hidden)) in enumerate(
        zip(doc["cases"], run.CASES, strict=True)
    ):
        exact(row["case"], name)
        offset = i % len(ARMS)
        exact(row["order"], ARMS[offset:] + ARMS[:offset])
        exact(sorted(row["screens"]), sorted(ARMS))
        windows, stop = ledger(row, prior, hidden, ids)
        carts += 2 * (len(row["steps"]) + len(windows) + 1)
        mcp += sum("visit" in step for step in row["steps"])
        duplicates += sum(naive and not enter for _, enter, _, naive, _ in windows)
        cases[name] = {
            arm: screens(row, arm, i, prior, stop, windows, methods[arm])
            for arm in ARMS
        }
        prior = max(v["samples"][-1][2] for v in row["screens"].values())
    exact(sum(counter["shown"] for counter in methods.values()), len(ids))
    return {
        "methods": methods,
        "cases": cases,
        "carts": carts,
        "reads": mcp,
        "panels": len(ids),
        "naive_extra": duplicates,
    }


if __name__ == "__main__":
    print(json.dumps(grade(read()), sort_keys=True))
