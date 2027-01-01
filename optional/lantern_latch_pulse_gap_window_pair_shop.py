"""Offline verification of one watch per method across two local routes."""

import json
from collections import Counter

from tools.sale_times import unique

from . import lantern_latch_pulse_gap_window_pair_shop_run as run
from . import lantern_latch_pulse_gap_window_resume_shop as prior
from .lantern_forecast_trial import canonical, exact
from .lantern_latch_pulse_http import digest, need

audit, s, base, sku = prior.audit, prior.s, prior.base, prior.SKU
FILE = run.FILE
PIN = "d8ab6ad0c55d05197d2b6ddd982ba8511981f759d2b18ef1ab77aae30dd6b465"
# Independent expected schedule. A letter denotes a connected route; the
# connected but unapproved backup in revoked must still fail readiness.
SCHEDULE = {
    "online": ("pb", "b", "b"),
    "backup": ("b", "b"),
    "return": ("b", "p", "p"),
    "early": ("", "b"),
    "late": ("", "b"),
    "revoked": ("b", "b"),
    "ambiguous": ("pb", "b", "b"),
    "withdraw": ("pb", "pb"),
    "quiet": ("pb", "pb"),
}
STAGES = ("first", "retry", "renew")
CLOSED = {"status": "withdrawn", "pending": None}


def read():
    raw = FILE.read_bytes()
    doc = json.loads(raw, object_pairs_hook=unique)
    need(raw == canonical(doc) and digest(raw) == PIN)
    return doc


def observations(row, prices, earliest):
    tables = []
    previous_end = 0
    for i, (step, pair) in enumerate(zip(row["steps"], prices, strict=True)):
        length = 12000 if i == len(prices) - 1 else 5000
        edit, t = audit.edit(step["edit"], earliest, pair, length)
        if i:
            need(earliest < edit["at"] < previous_end)
        previous_end = edit["until"]
        cart, earliest = base.carts(step["carts"], edit, t, edit["until"])
        tables.append((edit["at"], cart))
        if not i:
            exact(sorted(row["enroll"]), sorted(run.METHODS))
            for method in run.METHODS:
                earliest = prior.observed(
                    row["enroll"][method], earliest, prior.resume()
                )
    return tables, edit, earliest


def check_public(cycle, tables, sale):
    at = cycle["at"]
    exact(cycle["packets"], run.issue(tables, at, sale))
    states = {}
    for method in run.METHODS:
        raw = cycle["packets"][method]
        path = tables if method == "history" else [tables[0], tables[-1]]
        info = {"at": at, "pin": raw["pin"], "firm": min(at + 5000, sale)}
        # Verify all public cap intervals, from the carts retained by each arm.
        prior.public(
            path,
            info
            | {
                "sale": sale,
                "current": run.paths.encode("current_html", path[-1][1]).decode(),
                "resume": raw["raw"],
            },
            sale,
        )
        states[method] = info
    return states


def expected_view(info, origin, total, claim, expired=False):
    if claim:
        return prior.resume(info, claim=origin) | {"outcome": claim}
    work = (
        None
        if not origin
        else {
            "sku": sku,
            "total": total,
            "origin": origin,
            "at": info["at"],
            "until": info["firm"],
        }
    )
    return prior.resume(info, work, expired=expired and bool(work))


def route_state(name, stage):
    online = SCHEDULE[name][STAGES.index(stage)]
    return {
        role: {
            "online": role[0] in online,
            "authorized": not (name == "revoked" and role == "backup"),
        }
        for role in run.ROLES
    }


def checks(log, inputs, start, stop, status):
    queried = []
    for instant, key, verdict in log["checks"]:
        s.clock(start, instant, stop)
        start = instant
        need(key in ("pin", "primary", "backup"))
        want = True if key == "pin" else all(inputs[key].values())
        exact(verdict, want)
        queried.append(key)
    if status in ("accepted", "uncertain"):
        chosen = log["notify"][0]["role"]
        order = (
            ["pin", "primary"] if chosen == "primary" else ["pin", "primary", "backup"]
        )
        exact(queried, order * 2)
        need(start <= log["notify"][0]["start"])
    elif status == "unavailable":
        exact(queried, ["pin", "primary", "backup"])
    else:
        exact(queried, [])


def attempt(row, stage, method, log, quote, info, origin, claim, at, ids):
    name = row["case"]
    inputs = route_state(name, stage)
    exact(log["inputs"], inputs)
    start, result, end = log["submit"]
    late = name == "late" and stage == "retry"
    closed = name == "withdraw"
    want = (
        CLOSED
        if closed
        else expected_view(info, origin, quote["total"], claim.get("status"), late)
    )
    at = prior.observed(log["before"], at, want)
    s.clock(at, start, end)
    cutoff = min(quote["at"] + 1600, info["firm"] - 3630)
    need(start < quote["at"] + 1600)
    if late:
        need(start > info["firm"])
    chosen = None
    status = want["status"]
    if status == "pending":
        need(start < cutoff)
        chosen = next((role for role in run.ROLES if all(inputs[role].values())), None)
        status = (
            "unavailable"
            if not chosen
            else "uncertain"
            if name == "ambiguous"
            else "accepted"
        )
    exact(result, {"route": chosen, "status": status})
    exact(len(log["notify"]), int(chosen is not None))
    checks(log, inputs, start, end, status)
    if chosen:
        need(not claim)
        call = log["notify"][0]
        screen = row["screens"][f"{method}_{chosen}"]["screen"]
        ident = call["id"]
        token = screen, ident
        need(type(ident) is int and 0 < ident < 2**32 and token not in ids)
        ids.add(token)
        s.clock(start, call["start"], call["at"], end)
        need(call["at"] < cutoff)
        exact(
            call,
            {
                "id": ident,
                "key": f"{sku}={quote['total']}",
                "start": call["start"],
                "at": call["at"],
                "role": chosen,
                "origin": origin,
                "ack": status == "accepted",
                "cutoff": cutoff,
            },
        )
        claim.update(status=status, role=chosen, stage=stage, call=call, packet=info)
        want = expected_view(info, origin, quote["total"], status)
    stop = prior.observed(log["after"], end, want)
    # A primary-only reader might catch up on a later poll, even if this
    # actual pair already consumed the opportunity via the backup.
    possible = bool(
        origin and not closed and start < cutoff and all(inputs["primary"].values())
    )
    return stop, result | {"start_ms": start - info["at"], "primary_possible": possible}


def timeline(row, tables, edit, t, ids):
    name = row["case"]
    sale = edit["until"]
    claims = {m: {} for m in run.METHODS}
    origins = {
        "current": prior.crossing([tables[0], tables[-1]], 100000),
        "history": prior.crossing(tables, 100000),
    }
    stages = {}
    sizes = Counter()
    carts = len(tables) * 2
    exact(len(row["rounds"]), len(SCHEDULE[name]) - 1)
    for i, cycle in enumerate(row["rounds"]):
        exact("confirmed" in cycle, bool(i))
        if i:
            _, t = base.carts(cycle["confirmed"], edit, t, sale)
            carts += 2
        s.clock(t, cycle["at"], sale - 1)
        states = check_public(cycle, tables, sale)
        t = cycle["at"]
        exact(sorted(cycle["review"]), sorted(run.METHODS))
        for m in run.METHODS:
            sizes[m] += len(cycle["packets"][m]["raw"].encode())
            view = expected_view(
                states[m], origins[m], tables[-1][1][sku], claims[m].get("status")
            )
            t = prior.observed(cycle["review"][m], t, view)
        exact("withdraw" in cycle, name == "withdraw")
        if name == "withdraw":
            exact(sorted(cycle["withdraw"]), sorted(run.METHODS))
            for m in run.METHODS:
                t = prior.observed(cycle["withdraw"][m], t, CLOSED)
        exact("late_carts" in cycle, name == "late")
        _, t = base.carts(cycle["carts"], edit, t, sale)
        carts += 2
        quote = cycle["carts"][sku][1]
        order = ("renew",) if i else ("first", "retry")
        exact([k for k in STAGES if k in cycle], list(order))
        for stage in order:
            if stage == "retry":
                t += 100
                if name == "late":
                    _, t = base.carts(
                        cycle["late_carts"], edit, max(t, cycle["at"] + 5010), sale
                    )
                    carts += 2
                    quote = cycle["late_carts"][sku][1]
            stages[stage] = {}
            exact(sorted(cycle[stage]), sorted(run.METHODS))
            for m in run.METHODS:
                t, stages[stage][m] = attempt(
                    row,
                    stage,
                    m,
                    cycle[stage][m],
                    quote,
                    states[m],
                    origins[m],
                    claims[m],
                    t,
                    ids,
                )
    rise, t = audit.edit(
        row["rise"], max(t, min(row["rounds"][-1]["at"] + 5000, sale)), run.base.H, 5000
    )
    _, t = base.carts(row["rise_carts"], rise, t, rise["until"])
    return claims, stages, sizes, carts + 2, t


def screens(row, tables, claims, index, earliest, stop):
    current = tables[-1][1]
    exact(sorted(row["screens"]), sorted(run.ARMS))
    out = {}
    for j, arm in enumerate(run.ARMS):
        method, role = arm.split("_")
        panel = row["screens"][arm]
        exact(panel["screen"], (index + j) % 4)
        samples = panel["samples"]
        s.clock(earliest, samples[0][0], samples[0][2], row["steps"][0]["edit"][0])
        s.clock(stop, samples[-1][0], samples[-1][2])
        first = row["rounds"][0]["first"][method]["submit"][0]
        last = row["rounds"][-1]["renew" if len(row["rounds"]) == 2 else "retry"][
            method
        ]["submit"][0]
        intervals, gap, unknown = s.periods(samples, first, last, current)
        exact(intervals[s.SKUS[1]], [])
        spans = intervals[sku]
        claim = claims[method]
        exact(len(spans), int(claim.get("role") == role))
        dwell = latency = slack = 0
        if spans:
            (span,) = spans
            need(not span["wrong"] and not span["shared"])
            packet = claim["packet"]
            s.clock(
                claim["call"]["start"],
                span["first"],
                span["cleared"],
                packet["firm"] - 1,
            )
            dwell = span["ms"]
            latency = span["first"] - packet["at"]
            slack = packet["firm"] - span["cleared"]
        out[arm] = {
            "ms": dwell,
            "first_ms": latency,
            "cleared_before_ms": slack,
            "frames": len(samples),
            "unknown": unknown,
            "gap_ms": gap,
        }
    return out, max(p["samples"][-1][2] for p in row["screens"].values())


def grade(doc):
    exact(doc["sources"], run.sources())
    exact(doc["before"], doc["after"])
    exact(sorted(doc["before"]), ["orders", "sessions"])
    exact(doc["before"]["orders"], 0)
    exact(len(doc["templates"]), 4)
    for t in doc["templates"]:
        exact(sorted(t.values()), sorted([*run.old.PANELS, "blank"]))
        need(all(len(key) == 64 and bytes.fromhex(key).hex() == key for key in t))
    methods = {m: Counter() for m in run.METHODS}
    ids = set()
    cases = {}
    earliest = carts = gap = panels = 0
    for index, (row, (name, prices)) in enumerate(
        zip(doc["cases"], run.CASES, strict=True)
    ):
        exact(row["case"], name)
        tables, edit, ready = observations(row, prices, earliest)
        claims, stages, sizes, count, stop = timeline(row, tables, edit, ready, ids)
        panels += sum(bool(c) for c in claims.values())
        screen, earliest = screens(row, tables, claims, index, earliest, stop)
        carts += count
        gap = max(gap, *(v["gap_ms"] for v in screen.values()))
        eligible = bool(prior.crossing(tables, 100000)) and name != "withdraw"
        for m, d in methods.items():
            claim = claims[m]
            d["eligible"] += eligible
            d["checks"] += len(stages)
            d["packets"] += len(row["rounds"])
            d["bytes"] += sizes[m]
            d["primary_only_possible"] += any(
                v[m]["primary_possible"] for v in stages.values()
            )
            d["attempts"] += bool(claim)
            d["accepted"] += claim.get("status") == "accepted"
            d["uncertain"] += claim.get("status") == "uncertain"
            for role in run.ROLES:
                panel = screen[f"{m}_{role}"]
                d[role] += claim.get("role") == role
                d["timely"] += panel["ms"] >= 3000
                d["frames"] += panel["frames"]
                d["unknown"] += panel["unknown"]
        cases[name] = {
            "stages": stages,
            "screens": screen,
            "eligible": eligible,
            "bytes": sizes,
            "carts": count,
        }
    exact(len(ids), panels)
    return {
        "cases": cases,
        "methods": methods,
        "carts": carts,
        "panels": panels,
        "gap_ms": gap,
    }


if __name__ == "__main__":
    print(json.dumps(grade(read()), sort_keys=True))
