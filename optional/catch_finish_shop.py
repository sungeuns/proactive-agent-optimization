"""Offline audit of authorized requests, reply arrival times and visible durations."""

import json
from collections import Counter
from statistics import median

from tools.sale_times import unique

from . import catch_finish_shop_run as run
from . import catch_ring_shop as ring
from . import catch_shop as prior
from .lantern_forecast_trial import canonical, exact
from .lantern_latch_pulse_http import digest, need

ARMS = ("all", "early", "only")
GROUPS = ("natural", "medium", "slow", "controls")
SKU, PEER, CAP = prior.SKU, prior.PEER, prior.CAP
FILE = run.FILE
PIN = "493060f4ca9516bce4b8090d4d623ef2628979ff611da007e212bb826dec2aba"
clock = prior.s.clock
reply = prior.study.result


def read():
    raw = FILE.read_bytes()
    doc = json.loads(raw, object_pairs_hook=unique)
    need(digest(raw) == PIN and canonical(doc) == raw)
    return doc


def size(receipts):
    return sum(len(canonical(q)) - 1 for _, q, _ in receipts.values())


def observe(row, pair, earliest):
    """Rebuild both publications and both reviews from independently checked carts."""
    t = earliest
    tabs = []
    public_bytes = journal_bytes = 0
    first = None
    for step, value in zip(row["steps"], pair, strict=True):
        exact(sorted(step), ["carts", "crash", "edit", "public", "reader"])
        edit, t = prior.audit.edit(step["edit"], t, (value, 99000), 12000)
        at = edit["at"] // 1000
        if first is None:
            exact(
                row["user"],
                {"sku": SKU, "series": "Coast", "cap": CAP, "stop": at + 120},
            )
            first = edit
        else:
            need(step["edit"][0] >= first["at"] + 2100 and edit["at"] < first["until"])
        board, t = prior.base.carts(step["carts"], edit, t, edit["until"])
        public_bytes += size(step["carts"])
        tabs.append((at, board))
        _, lines = ring.publication("fresh", tabs)
        start, line, end = step["public"]
        exact(line, lines[-1])
        journal_bytes += sum(len(s.encode("ascii")) + 1 for s in lines)
        a, code, b = step["crash"]
        exact(code, 71)
        c, ans, take = step["reader"]
        clock(t, start, end, a, b, c, take, edit["until"] - 1)
        need(take // 1000 < row["user"]["stop"])
        ticket = None
        if len(tabs) == 2 and board[SKU] <= CAP < tabs[0][1][SKU]:
            ticket = reply("review", observed=at, over_at=tabs[0][0], total=board[SKU])
        exact(
            ans, {"ticket": ticket, "again": reply("empty"), "replay": reply("replay")}
        )
        t = take
    return edit, t, ticket, public_bytes, journal_bytes


def cart(record, sku, edit, authorized, deadline):
    start, q, t = record
    clock(authorized, start, q["at"], q["end"], t, deadline - 1)
    amount, fee, stock = edit["items"][sku]
    exact(
        q,
        {
            "at": q["at"],
            "end": q["end"],
            "sku": sku,
            "currency": "KRW",
            "stock": stock,
            "quantity": 1,
            "unit": amount,
            "fee": fee,
            "total": amount + fee,
            "until": edit["until"],
        },
    )


def checkout(row, edit, t, ticket, pause, ids):
    name, arm, view = row["case"], row["arm"], row["final"]
    fields = {
        "authorized_at",
        "authorized",
        "initial_consent",
        "consent",
        "firm",
        "carts",
        "received",
        "decision",
    }
    if name == "shipping":
        fields.add("change")
    exact(sorted(view), sorted(fields))
    actual, t = prior.study.override(view, name, edit, t)
    sale = edit["until"]
    firm = min(edit["at"] + 5000, sale)
    initial = name != "withdrawn"
    consent = initial and name != "revoked"
    auth = view["authorized_at"]
    clock(t, auth, sale - 1)
    if name == "late":
        need(auth >= edit["at"] + 1500)
    allowed = initial and ticket is not None and auth < firm
    exact(view["firm"], firm)
    exact(view["initial_consent"], initial)
    exact(view["authorized"], allowed)
    exact(view["consent"], consent)
    keys = [SKU] if arm == "only" else [SKU, PEER]
    carts, received = view["carts"], view["received"]
    exact(sorted(carts), keys if allowed else [])
    exact(sorted(received), sorted(carts))
    for key, record in carts.items():
        cart(record, key, actual, auth, min(sale, actual["until"]))
        delay = pause if key == PEER else 0
        clock(record[2] + delay, received[key])
    if PEER in carts:
        # Parallel requests must actually overlap in both two-cart arms.
        need(max(c[0] for c in carts.values()) < min(c[2] for c in carts.values()))
    decision = view["decision"]
    now = decision["at"]
    target = received.get(SKU, auth)
    waiting = max(0, received.get(PEER, 0) - target) if arm == "all" else 0
    clock(auth, target, target + waiting, now)
    if name == "expired":
        need(now >= sale + 10)
    q = carts[SKU][1] if allowed else None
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
    args = {
        "sku": SKU,
        "cap": CAP,
        "observed": edit["at"] // 1000,
        "sale": sale,
        "firm": firm,
        "consent": consent,
    }
    exact(run.shop.gate.check(ticket, q, now=now, **args), expected)
    end = now
    if expected == "ready":
        start, ident, end = decision["send"]
        key = (row["screen"], ident)
        need(type(ident) is int and ident > 0 and key not in ids)
        ids.add(key)
        exact(sorted(decision), ["at", "key", "send", "status"])
        exact(decision["key"], f"{SKU}={q['total']}")
        clock(now, start, end, min(firm - 3631, q["at"] + 1599))
        exact(run.shop.gate.check(ticket, q, now=end, **args), "ready")
    else:
        exact(sorted(decision), ["at", "status"])
    need_prior = max(firm + 10, max([end, *received.values()]) + 850)
    return need_prior, {
        "status": expected,
        "authorized": allowed,
        "quotes": len(carts),
        "quote_bytes": size(carts),
        "decision_ms": now - edit["at"],
        "authorization_ms": auth - edit["at"],
        "recheck_ms": now - auth,
        "target_ms": target - auth if allowed else None,
        "peer_ms": carts[PEER][2] - carts[PEER][0] if PEER in carts else None,
        "peer_pause_ms": received[PEER] - carts[PEER][2] if PEER in carts else None,
        "peer_wait_ms": waiting,
    }


def screen(row, before, after, eligible, out):
    samples = row["samples"]
    clock(before, samples[0][0], samples[0][2], row["steps"][0]["edit"][0])
    clock(after, samples[-1][0], samples[-1][2])
    view = row["final"]
    decision = view["decision"]
    edit = row["steps"][1]["edit"][1]
    amount = sum(edit["items"][SKU][:2])
    spans, gap, unknown = prior.s.periods(
        samples, decision["at"], decision["at"], {SKU: amount, PEER: 99000}
    )
    exact(spans[PEER], [])
    shown = out["status"] == "ready"
    exact(len(spans[SKU]), int(shown))
    out.update(
        frames=len(samples),
        gap_ms=gap,
        unknown=unknown,
        eligible=eligible,
        shown=shown,
        unwanted=shown and not eligible,
        ms=0,
        from_edit_ms=None,
        margin_ms=None,
    )
    if shown:
        event = spans[SKU][0]
        need(not event["wrong"] and not event["shared"] and amount <= CAP)
        clock(
            decision["send"][0],
            event["first"],
            event["cleared"],
            view["firm"] - 1,
            edit["until"] - 1,
        )
        out.update(
            ms=event["ms"],
            from_edit_ms=event["first"] - edit["at"],
            margin_ms=view["firm"] - event["cleared"],
        )
    out["timely"] = eligible and out["ms"] >= 3000
    return samples[-1][2]


def summarize(rows):
    totals = Counter()
    for row in rows:
        for key in (
            "eligible",
            "shown",
            "timely",
            "unwanted",
            "authorized",
            "quotes",
            "quote_bytes",
            "public_bytes",
            "journal_bytes",
            "frames",
            "unknown",
        ):
            totals[key] += row[key]
        totals["gate_" + row["status"]] += 1
    totals["trials"] = len(rows)
    totals["gap_ms"] = max(r["gap_ms"] for r in rows)
    for key in (
        "public_ms",
        "review_ms",
        "decision_ms",
        "authorization_ms",
        "recheck_ms",
        "target_ms",
        "peer_ms",
        "peer_pause_ms",
        "peer_wait_ms",
    ):
        values = [r[key] for r in rows if r[key] is not None]
        if values:
            totals["median_" + key] = median(values)
    return totals


def paired_timing(rows):
    """Post hoc timing diagnostic only. Never count hypothetical screen displays.

    Both real replies are available in the all and early conditions. Compare
    remaining time at target delivery and at the later delivery in that *same*
    run, assuming zero scheduling overhead and unchanged authorization.
    """
    summary = {key: Counter() for key in GROUPS[:-1]}
    for row in rows:
        name = row["case"].split("_")[0]
        final = row["final"]
        received = final["received"]
        if name not in summary or PEER not in received:
            continue
        q = final["carts"][SKU][1]
        ticket = row["steps"][1]["reader"][1]["ticket"]
        need(final["authorized"] and final["consent"] and q["total"] == ticket["total"])
        cutoff = min(final["firm"] - 3630, q["at"] + 1600)
        target = received[SKU]
        both = max(received.values())
        counts = summary[name]
        counts["pairs"] += 1
        counts["target_in_time"] += target < cutoff
        counts["both_in_time"] += both < cutoff
        counts["lost_if_waiting"] += target < cutoff <= both
    return summary


def grade(doc):
    exact(sorted(doc), ["after", "before", "cases", "sources", "templates"])
    exact(doc["sources"], run.sources())
    exact(doc["before"], doc["after"])
    exact(sorted(doc["before"]), ["orders", "sessions"])
    exact(doc["before"]["orders"], 0)
    need(type(doc["before"]["sessions"]) is int and doc["before"]["sessions"] >= 0)
    exact(run.ARMS, ARMS)
    exact(len(doc["templates"]), 3)
    for template in doc["templates"]:
        exact(sorted(template.values()), sorted([*run.old.PANELS, "blank"]))
        need(all(len(k) == 64 and bytes.fromhex(k).hex() == k for k in template))
    need(len(doc["cases"]) == 54)
    t = 0
    cases, ids = {}, set()
    for i, (row, (name, arm, pair, pause)) in enumerate(
        zip(doc["cases"], run.CASES, strict=True)
    ):
        exact(
            sorted(row),
            [
                "arm",
                "case",
                "final",
                "rise",
                "rise_carts",
                "samples",
                "screen",
                "steps",
                "user",
            ],
        )
        exact(row["case"], name)
        exact(arm, ARMS[(i + i // 3) % 3])
        exact(row["arm"], arm)
        exact(row["screen"], (i // 3 + ARMS.index(arm)) % 3)
        start = t
        edit, t, ticket, public, journal = observe(row, pair, t)
        t, out = checkout(row, edit, t, ticket, pause, ids)
        rise, t = prior.audit.edit(row["rise"], t, (120000, 99000), 12000)
        _, t = prior.base.carts(row["rise_carts"], rise, t, rise["until"])
        group = name.split("_")[0] if i < 36 else "controls"
        exact(pause, {"natural": 0, "medium": 350, "slow": 900, "controls": 0}[group])
        t = screen(row, start, t, group != "controls", out)
        out.update(group=group, public_bytes=public, journal_bytes=journal)
        out["public_ms"] = row["steps"][1]["public"][2] - edit["at"]
        out["review_ms"] = row["steps"][1]["reader"][2] - edit["at"]
        bucket = cases.setdefault(name, {})
        need(arm not in bucket)
        bucket[arm] = out
    need(len(cases) == 18 and all(set(group) == set(ARMS) for group in cases.values()))
    methods = {arm: summarize([r[arm] for r in cases.values()]) for arm in ARMS}
    groups = {
        g: {
            arm: summarize([r[arm] for r in cases.values() if r[arm]["group"] == g])
            for arm in ARMS
        }
        for g in GROUPS
    }
    checks = sum(v["quotes"] for v in methods.values())
    exact(sum(v["shown"] for v in methods.values()), len(ids))
    return {
        "methods": methods,
        "groups": groups,
        "paired_timing": paired_timing(doc["cases"]),
        "cases": cases,
        "carts": 6 * len(doc["cases"]) + checks,
        "second_carts": checks,
        "orders": doc["after"]["orders"],
        "panels": len(ids),
        "crashes": 2 * len(doc["cases"]),
    }


if __name__ == "__main__":
    result = grade(read())
    for group, methods in result["groups"].items():
        for arm, stats in methods.items():
            print(group, arm, dict(stats))
    print({k: v for k, v in result.items() if k not in ("cases", "methods", "groups")})
