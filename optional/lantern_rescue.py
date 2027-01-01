"""Verify commitments, timed checks and displays against the independent shop timeline."""

from copy import deepcopy
from statistics import median

from . import lantern_flare as flare
from . import lantern_rescue_run as exp
from .lantern_pledge import phase, w
from .lantern_wave import base, exact, fields, number, ordered, require, scale, v

NAME = "results/measured/lantern-rescue.json"
PIN = "b06c09e5447b81c24745b1db1c70e1f86ae1de0a0dce43100656b996c8507a06"
PATHS = ("live", "fixed", "plan", "retry", "both")
MODES = tuple(fmt + "_" + path for path in PATHS for fmt in ("html", "json"))
# Independently encode expansion, optional published timer and delivery outcomes.
SCHEDULE = {
    "surprise": (1, None, "recovered"),
    "early": (1, 2, "lost"),
    "lostack": (1, 1, "duplicate"),
    "gap": (2, 2, "lost"),
    "stale": (2, 2, "stale"),
    "unscheduled": (2, None, "lost"),
    "delayed": (3, 2, "lost"),
    "normal": (3, None, "live"),
    "drift": (3, 4, "recovered"),
    "end": (4, 4, "lost"),
    "rescue": (4, 4, "recovered"),
    "late": (4, 2, "live"),
    "cancel": (None, 2, "cancel"),
    "revoked": (2, 2, "live"),
}


def load():
    return w.evidence(NAME, PIN)


def registration(rec, key, pages, before, last, origin, advertised):
    record = deepcopy(rec)
    fmt, path = key.split("_")
    hint = advertised if path in ("both", "plan") else None
    expected = None if path == "live" else (hint or origin + 13200)
    exact(record.pop("timer"), expected)
    if hint:
        item = record["reads"][0]["data"]["content"]
        tail = (
            f'<pre>{{"revisit_ms":{hint}}}</pre>'
            if fmt == "json"
            else f"<p>다시 확인할 시각 {hint}밀리초 (Unix) · 할인 미확정</p>"
        ) + "\n"
        require(item["rendered"].endswith(tail), "Missing schedule")
        item["rendered"] = item["rendered"][: -len(tail)]
    return phase(record, key, pages, before, last, True, 0, separate=True)


def trial(row, i, kind, pages, items, last, coupons, seen):
    fields(row, "kind before plan start earlier baseline origin rounds drop")
    opening, hint, flow = SCHEDULE[kind]
    exact(row["kind"], kind)
    before = row["before"]
    last = base.coupon(before, items, (w.CATALOG, 2), last, seen=coupons)
    origin = number(row["origin"])
    require(last + 3000 <= origin <= last + 4000, "Unscheduled enrollment")
    plan = row["plan"]
    fields(plan, "start finish at scheduler")
    last = ordered(plan, last)
    advertised = origin + (hint - 1) * 6000 + 1200 if hint else None
    exact(plan["at"], advertised)
    exact(plan["scheduler"], "4.2.0")
    require(last <= number(row["start"]), "Registration before plan")
    last, orig = scale.invoice(row["earlier"], before, w.PAIR, row["start"])
    exact(orig, 302700)
    fields(row["baseline"], " ".join(MODES))
    offset = i % len(MODES)
    order = MODES[offset:] + MODES[:offset]
    totals = {}
    for key in order:
        record = row["baseline"][key]
        last = registration(record, key, pages, before, last, origin, advertised)
        totals[key] = {
            "pages": 1,
            "wire": record["reads"][0]["wire"],
            "wake": [],
            "display": None,
            "lag": None,
            "ms": 0,
            "other": False,
        }
    require(last < origin, "Unfinished enrollment")
    offer = before
    until = offer["end"] * 1000
    pending = []
    stamp = None
    probes = 1
    require(len(row["rounds"]) == 5, "Incomplete timeline")
    for step, entry in enumerate(row["rounds"], 1):
        fields(entry, "start edit signal probe worker tick arms lanes closed finish")
        finish = ordered(entry, last)
        last = entry["start"]
        target = origin + (step - 1) * 6000
        require(target <= last < target + 500, "Unscheduled dispatch")
        change = opening == step
        restore = opening and step == opening + 1
        if change or restore:
            offer = entry["edit"]
            last = base.coupon(
                offer, items, (w.CATALOG, 0 if change else 2), last, original=before
            )
            signal = entry["signal"]
            ts = number(signal["stamp"])
            require(offer["start"] <= ts <= last, "Hook timing")
            ack = flow == "live" if change else None
            job = None
            if change and not ack:
                stamp = ts
                job = number(signal["job"])
                require(job > 0 and job not in seen and not pending, "Unexpected job")
                pending.append(job)
                seen.add(job)
            exact(
                signal,
                {
                    "stamp": ts,
                    "open": change,
                    "ack": ack,
                    "job": job,
                    "pending": pending,
                },
            )
        else:
            exact([entry["signal"], entry["edit"]], [None, None])
        if change:
            last, net = scale.invoice(entry["probe"], offer, w.PAIR, last)
            exact(net, 297700)
            probes += 1
        else:
            exact(entry["probe"], None)
        recovered = False
        if pending and (flow != "stale" or restore):
            job = entry["worker"]
            fields(job, "start finish job state events")
            last = ordered(job, max(target + 920, last))
            exact(job["job"], pending.pop())
            exact(job["state"], "complete")
            (event,) = job["events"]
            at = number(event["at"])
            require(job["start"] <= at <= last and stamp < at, "Invalid retry timing")
            status = {
                "duplicate": "delivered",
                "recovered": "delivered",
                "stale": "suppressed",
                "lost": "lost",
            }[flow]
            exact(event, {"stamp": stamp, "at": at, "status": status})
            recovered = status == "delivered"
        else:
            exact(entry["worker"], None)
        now = number(entry["tick"]["now"])
        require(max(target + 1200, last) <= now < target + 2200, "Invalid local clock")
        last = now
        revoked = kind == "revoked" and step >= 2
        direct = (change and flow in ("duplicate", "live")) or bool(
            restore and flow == "stale"
        )
        exact(
            entry["tick"],
            {
                "now": now,
                "direct": direct,
                "replay": recovered,
                "permitted": not revoked,
            },
        )
        triggers = {
            "live": direct,
            "fixed": direct or step == 3,
            "plan": direct or step == (hint or 3),
            "retry": direct or recovered or step == 3,
            "both": direct or recovered or step == (hint or 3),
        }
        fields(entry["arms"], " ".join(MODES))
        active = set()
        for key in order:
            result = totals[key]
            wake = (
                triggers[key.split("_", 1)[1]]
                and not revoked
                and result["display"] is None
            )
            rec = entry["arms"][key]
            last = flare.read(rec, key, pages, offer, last, wake)
            result["pages"] += len(rec["reads"])
            result["wire"] += sum(r["wire"] for r in rec["reads"])
            if wake:
                result["wake"].append(step)
            if rec["candidate"]:
                active.add(key)
                result["wire"] += rec["cart"]["wire"]
        if active:
            fields(entry["lanes"], " ".join(MODES))
            closed = number(entry["closed"])
            require(last <= closed <= finish < until, "Late display")
            for key in MODES:
                lane = entry["lanes"][key]
                report = v.display(
                    lane, last, until, closed, entry["arms"][key]["candidate"], True
                )
                if key in active:
                    require(
                        change
                        and report["success"]
                        and not report["different"]
                        and lane["first"] >= offer["finish"],
                        "Ineligible display",
                    )
                    totals[key].update(
                        display=step,
                        lag=lane["first"] - offer["finish"],
                        ms=report["ms"],
                        other=report["different"],
                    )
                    last = lane["send"]
        else:
            exact([entry["lanes"], entry["closed"]], [None, None])
        require(last <= finish < until, "Trial timeline")
        last = finish
    last = scale.control(row["drop"], "drop", last)
    require(last < until and not pending, "Unfinished coupon")
    return last, totals, probes


def check(doc):
    try:
        pages, items, last = w.setup(doc, "rescue", exp.sources())
        exact(list(SCHEDULE), list(exp.CASES))
        exact(MODES, exp.MODES)
        seen, coupons, results = set(), set(), {}
        guests = 0
        count = 3
        for i, (kind, row) in enumerate(zip(SCHEDULE, doc["rows"], strict=True)):
            last, data, probes = trial(row, i, kind, pages, items, last, coupons, seen)
            guests += probes + sum(r["display"] is not None for r in data.values())
            count += sum(r["pages"] for r in data.values())
            results[kind] = data
        exact(doc["guests"], guests)
        exact(doc["requests"], count + 2 * guests)
        return results
    except (
        TypeError,
        ValueError,
        KeyError,
        AttributeError,
        IndexError,
        OverflowError,
    ) as err:
        raise RuntimeError("Incomplete rescue evidence") from err


def summary(results):
    out = {}
    for key in MODES:
        rows = [cases[key] for cases in results.values()]
        shown = [r for r in rows if r["display"]]
        pages = sum(r["pages"] for r in rows)
        out[key] = {
            "displays": len(shown),
            "pages": pages,
            "http": pages + len(shown) * 2,
            "wire": sum(r["wire"] for r in rows),
            "median_lag": median(r["lag"] for r in shown) if shown else None,
            "unclassified": sum(r["other"] for r in shown),
        }
    return out


def timing(doc):
    rounds = [s for row in doc["rows"] for s in row["rounds"]]
    windows = []
    offsets = []
    for row in doc["rows"]:
        for i, s in enumerate(row["rounds"]):
            offsets.append(s["start"] - row["origin"] - i * 6000)
            if s["probe"]:
                windows.append(
                    row["rounds"][i + 1]["edit"]["start"] - s["edit"]["finish"]
                )
    jobs = [s["worker"]["events"][0] for s in rounds if s["worker"]]
    return {
        "min": min(windows),
        "max": max(windows),
        "drift": max(offsets),
        "jobs": len(jobs),
        "events": {
            status: sum(j["status"] == status for j in jobs)
            for status in ("delivered", "lost", "suppressed")
        },
        "lag": [j["at"] - j["stamp"] for j in jobs],
    }


def alternatives(results):
    out = {}
    for signal, plan in (("live", "plan"), ("retry", "both")):
        base = {
            k
            for k, (slot, _, flow) in SCHEDULE.items()
            if slot
            and k != "revoked"
            and (
                flow in ("live", "duplicate")
                or (signal == "retry" and flow == "recovered")
            )
        }
        planned = {k for k, r in results.items() if r["json_" + plan]["display"]}
        out[plan] = []
        for t in range(1, 5):
            fixed = base | {
                k
                for k, (slot, _, _) in SCHEDULE.items()
                if t == slot and k != "revoked"
            }
            out[plan].append(
                (len(fixed), sorted(planned - fixed), sorted(fixed - planned))
            )
    return out


if __name__ == "__main__":
    doc = load()
    results = check(doc)
    for key, record in summary(results).items():
        print(key, record)
    print({k: doc[k] for k in ("guests", "requests", "orders")})
    print(timing(doc))
    print(alternatives(results))
