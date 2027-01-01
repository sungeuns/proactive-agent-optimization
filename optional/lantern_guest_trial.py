"""Independently score the guest-cart, screen, session and group timelines."""

import json

from . import lantern_guest_complete as complete
from . import lantern_guest_run as run
from . import lantern_tap_trial as past
from .lantern_guest_run import ROOT, base, canonical, need, tap
from .lantern_tap_trial import exact, outcome, timed

PINS = {
    "burst": "04f8e7694f1837ca9c8dcb44fb8f46a1a6f3de984e40b57b24fad02880c51efa",
    "sequence": "cdbdd31432ab0ea340bb4364db6ac76a62c4570fb44130f28dc3041ebc96cadd",
    "complete": "3f1682c670ddb86899917bedb714c3a8cece0a57f95d564cc3aaa7b4dd3a4923",
}


def load(name):
    raw = (ROOT / f"results/measured/lantern-guest-{name}.json").read_bytes()
    exact(base.digest(raw), PINS[name])
    data = json.loads(raw)
    exact(canonical(data) == raw, True)
    exact(name, data["kind"])
    return data


def check(data):
    exact(data["sources"], (complete if data["kind"] == "complete" else run).sources())
    exact(data["store"], past.load()["store"])
    exact(data["activation"], {"enabled": True, "theme": "ipsum"})
    exact(data["plugin"], base.digest(run.shop.plugin.package()))
    extra = 21 if data["kind"] == "sequence" else len(data["runs"])
    exact(data["before"], {"sessions": 1, "orders": 0})
    exact(data["after"], {"sessions": 1 + extra, "orders": 0})


def proof(row, msg, truth):
    exact(row["series"], msg["series"])
    exact(row["rev"], msg["rev"])
    exact(row["adds"], 1)
    exact(row["cart"], truth["after"])
    exact(row["sizes"], [r[1] for r in truth["sizes"]])
    need(type(row["queries"]) is int and row["queries"] > 0)
    need(0 < row["at"] <= row["end"] < msg["expires"] * 1000)


def alerts(arm, msg, truth, ids, required):
    ready = []
    receipt = None
    deadline = msg["expires"] * 1000
    need(arm["start"] <= arm["stop"] < deadline)
    exact(len(arm["proofs"]), int(required))
    if required:
        (record,) = arm["proofs"]
        row = timed(record, arm["start"], arm["stop"] + 1)
        proof(row, msg, truth)
        need(record[0] <= row["at"] <= row["end"] <= record[2])
        receipt = {k: row[k] for k in ("cart", "series", "rev", "at", "end")}
        cutoff = min(deadline, row["at"] + 2000)
        need(arm["stop"] < cutoff)
        ready = [
            {
                "slot": j,
                "sku": "LOC01",
                "sample_krw": int(truth["after"]["totals"]["total_price"]),
                "checked_ms": row["at"],
                "use_before_ms": cutoff,
            }
            for j in ids
        ]
    actual = {
        "profile": "KR-04524-guest-1",
        "seq": msg["seq"],
        "held": [],
        "ready": ready,
    }
    exact(arm["report"], actual)
    if "again" in arm:
        exact(arm["again"], actual | {"ready": []})
    return {"profile": actual["profile"], "event": msg, "sample": receipt}


def sequence(data):
    check(data)
    exact(sorted(data["templates"].values()), sorted([*run.PANELS, "blank"]))
    trace = []
    seq = rev = due = last = 0
    prev = None
    total = None
    for j, (change, row) in enumerate(zip(run.PLAN, data["rows"], strict=True)):
        at, close, event = row["at"], row["close"], row["event"]
        need(last <= at <= event["start"] <= event["end"] < row["finish"] < close)
        exact(event["cause"], "start" if j == 0 else "signal" if change else "timer")
        if change:
            u, rate, threshold, kind = change
            save = timed(row["edit"], at, event["start"] + 1)
            need(save["item"] == 10 and at <= save["done"] <= row["edit"][2] + 1)
            due = save["end"] + 1 if kind == "expires" else 0
            need((not due and not save["end"]) or close < save["end"] * 1000)
            exact(close, at + 5000)
        else:
            need(due and event["start"] >= due * 1000)
            u, rate, threshold, due = 111000, 3000, 200000, 0
            exact(close, event["start"] + 5000)
        fee = 0 if u >= threshold else rate
        changed = prev != (u, fee)
        rev += int(changed)
        status = "first" if not j else "change" if changed else "same"
        snap = event["read"]
        exact(
            snap,
            {
                "status": status,
                "series": "ShopTrial",
                "sku": "LOC01",
                "unit": u,
                "fee": fee,
                "id": 10,
                "rev": rev,
                "due": due,
                "until": data["rows"][0]["event"]["read"]["until"],
            },
        )
        need(row["queries"] > 0 and close < snap["until"] * 1000)
        price = u + fee
        ids = [k for k, limit in enumerate(run.LIMITS) if j and price <= limit < total]
        truth = past.cart(row["truth"], event["end"], close, u, fee, u >= threshold)
        delivery = {"price": price, "count": len(ids), "origin": row["queries"]}
        if not j or price < total:
            seq += 1
            msg = event["notice"]
            past.notice(event, seq, total)
            for key in ("public", "demand"):
                arm = row[key]
                need(event["end"] <= arm["start"] <= arm["stop"] <= row["truth"][0])
                envelope = alerts(
                    arm, msg, truth, ids, bool(j and (key == "public" or ids))
                )
                exact(
                    arm["bytes"],
                    len(tap.encode(envelope if key == "public" else msg)) + 1,
                )
                delivery[key] = arm["bytes"]
                delivery[key + "_sql"] = sum(p[1]["queries"] for p in arm["proofs"])
        else:
            need(
                event["notice"] is None
                and not ids
                and "public" not in row
                and "demand" not in row
            )
        if run.SCREEN in ids:
            screen = outcome(row["screen"], price, row["public"]["stop"], at, close)
            cutoff = row["public"]["report"]["ready"][0]["use_before_ms"]
            need(screen["ok"] == 1 and screen["cleared"] + at < cutoff)
            delivery["screen_ms"] = screen["first"]
        else:
            need("screen" not in row)
        trace.append(delivery)
        last = row["finish"]
        total = price
        prev = (u, fee)
    exact([rev, seq], [19, 11])
    return trace


def pressure(data):
    check(data)
    full = data["kind"] == "complete"
    order = complete.ORDER if full else run.ORDER
    summary = []
    last = 0
    for i, (name, row) in enumerate(zip(order, data["runs"], strict=True)):
        exact(name, row["mode"])
        for k, (edit, point, fee) in enumerate(
            [("rise", "high", 7000), ("fall", "low", 5000)]
        ):
            event = row[point]
            saved = timed(row[edit], last, event["start"] + 1)
            need(
                saved["item"] == 10
                and event["start"] <= event["end"]
                and row["queries"][k] > 0
            )
            last = event["end"]
            n = i * 2 + k + 1
            snap = event["read"]
            exact(event["cause"], "signal" if n > 1 else "start")
            exact(
                snap,
                {
                    "rev": n,
                    "status": "change" if n > 1 else "first",
                    "due": 0,
                    "unit": 95000,
                    "fee": fee,
                    "series": "ShopTrial",
                    "sku": "LOC01",
                    "id": 10,
                    "until": data["runs"][0]["high"]["read"]["until"],
                },
            )
            if n == 1 or k:
                past.notice(event, i + k + 1, 102000 if k else None)
            else:
                need(event["notice"] is None)
        at = row["fall"][0]
        msg = row["low"]["notice"]
        truth = past.cart(row["truth"], last, msg["expires"] * 1000, 95000, 5000)
        step = {
            "four": 25,
            "public": 100,
            "host": 100,
            "none-host": 100,
            "none-public": 100,
        }.get(name, 1)
        slots = [a["slot"] for a in row["attempts"]]
        if full:
            exact(row["before"], {"sessions": i + 1, "orders": 0})
            exact(row["before"], row["after"])
            exact(slots, list(range(0, 100, step)))
        else:
            need(0 < len(slots) <= 100)
            exact(slots, sorted(set(slots)))
            need(min(slots) >= 0 and max(slots) < 100)
            expected = [
                "duplicate" if name == "public" or j in slots else "entered"
                for j in range(100)
            ]
            exact(row["synced"], expected)
        good = late = carts = work = 0
        for arm in row["attempts"]:
            need(last <= arm["start"] <= arm["stop"] <= row["truth"][0])
            if full:
                exact(arm["status"], "ok")
            else:
                need(arm["start"] < at + 5000)
            ids = [] if name.startswith("none") else list(range(step))
            alerts(arm, msg, truth, ids, name != "none-host")
            carts += len(arm["proofs"])
            work += sum(q[1]["queries"] for q in arm["proofs"])
            if arm["stop"] < at + 5000:
                good += len(ids)
            else:
                late += len(ids)
        elapsed = max(a["stop"] for a in row["attempts"]) - at
        summary.append(
            {
                "name": name,
                "timely": good,
                "later": late,
                "carts": carts,
                "ms": elapsed,
                "cart_sql": work,
                "origin_sql": sum(row["queries"]),
            }
        )
        last = row["truth"][2]
    if not full:
        race = data["race"]
        for key in ("dirty", "stale"):
            exact(race[key], "held")
        a, b = race["msg"], race["again"]
        exact([a["rev"], race["fresh"]["rev"], b["rev"]], [14, 15, 16])
        need(
            last
            <= race["good"]["at"]
            < race["repeat"]["at"]
            <= race["finish"]
            < a["expires"] * 1000
        )
        for key, v in [("good", a), ("repeat", b)]:
            exact([v["unit"], v["fee"]], [95000, 5000])
            proof(race[key], v, truth)
    return summary


def results():
    trace = sequence(load("sequence"))
    return {
        "trace": trace,
        "burst": pressure(load("burst")),
        "complete": pressure(load("complete")),
    }


if __name__ == "__main__":
    answer = results()
    rows = answer.pop("trace")
    print(
        {
            k: sum(r.get(k, 0) for r in rows)
            for k in ("count", "origin", "public", "demand", "public_sql", "demand_sql")
        }
    )
    print("displays", [r["screen_ms"] for r in rows if "screen_ms" in r])
    print(json.dumps(answer, indent=2))
