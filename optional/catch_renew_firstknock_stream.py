"""Check each SSE delivery against the store transition, quote, and local receipt."""

import json
from collections import Counter
from hashlib import sha256
from pathlib import Path
from statistics import median

from . import catch_renew_firstknock as base
from . import catch_renew_firstknock_stream_capture as harness

app = base.agent
flow = harness.flow
need = base.need
TRACE = base.TRACE.with_name("catch-renew-firstknock-stream.json")
RESULT = base.REPORT.with_name(TRACE.name)
PIN = "b3e94232e563b7e9c604898946ea3ecc911cf223dfc57329741ce86949b60c85"
POSITIVE = {"early", "late", "stale", "lost", "miss"}


def check_cohort(t, order, idx):
    name = t["name"]
    start, stop = t["start"], t["stop"]
    first = t["first"]
    saved = t["saved"]
    all_slots = set(range(64))
    need(
        len(first) == (516 if idx == 0 else 28)
        and start % 1000 == 0
        and stop - start == 6000
    )
    need(
        t["watch"]
        == {
            "enabled": True,
            "seen": False,
            "id": 10,
            "sku": "OW-D",
            "cap": 110000,
            "prior": 118000,
        }
    )
    need(t["setup"]["amount"] == 118000 and t["setup"]["at"] < start)
    base.verify_page(t["before"], 118000, True, start - 2000, stop)
    moved = first
    if name != "idle":
        need(start + flow.CASES[name] <= saved["at"] <= saved["end"] < stop)
        moved = saved["body"]
        need(
            base.affected(first, moved)
            == (all_slots if idx else {11 if name == "other" else 10})
        )
        if name == "other":
            need(saved["result"] == {"price": 90150 + order, "error": False})
        else:
            need(
                saved["result"]["amount"] == 105000 and saved["result"]["stock"] is True
            )
    else:
        need(saved is None)
    need(base.affected(moved, t["restored"]) == (all_slots if idx else {10}))
    need(
        t["closed"]
        == {"price": 125000, "onSale": False, "orders": 0, "customers": 0, "holds": 0}
    )
    need(
        t["cart"]["begin"] > stop
        and t["cart"]["status"] == 201
        and t["cart"]["result"] == {"fee": 0, "items": 125000, "total": 125000}
    )
    due = Counter()
    need(
        [e["kind"] for e in t["events"] if e["kind"] in ("lost", "push")]
        == ([] if name == "idle" else ["lost" if name in ("lost", "miss") else "push"])
    )
    visit_list = sorted(t["checks"], key=lambda v: v["begin"])
    last = {k: app.tag(first, 10) for k in flow.MODES}
    asleep = dict.fromkeys(flow.MODES, 0)
    retired = set()
    expected = {}
    retry = {}
    counted = {k: Counter() for k in flow.MODES}
    for e in t["events"]:
        kind = e["kind"]
        due[kind] += 1
        when = e["at"]
        need(start <= when < stop)
        raw = e["body"]
        if kind == "tick":
            n = due[kind]
            need(start + n * 1000 <= when < start + n * 1000 + 200)
            scheduled = ["page", "file", "backup1"]
            if n == 3:
                scheduled.append("backup3")
            if raw:
                need(raw in (first, moved))
                if saved and when > saved["end"]:
                    need(raw == moved)
        elif kind == "retry":
            scheduled = [k for k in flow.PUSH if 0 < retry.get(k, -1) <= when]
            need(scheduled and raw is None)
        else:
            need(kind in ("push", "lost") and raw == moved)
            scheduled = list(flow.PUSH) if kind == "push" else []
        ready = [k for k in scheduled if k not in retired and asleep[k] <= when]
        need(ready == e["eligible"])
        selected = []
        for k in ready:
            if kind == "tick" and k != "page":
                need(raw)
                counted[k]["markers"] += 1
            if (
                k == "page"
                or kind == "retry"
                or (k == "file" and retry.get(k) == 0)
                or last[k] != app.tag(raw, 10)
            ):
                selected.append(k)
        need(e["selected"] == selected)
        if not selected:
            continue
        v = visit_list.pop(0)
        need(v["keys"] == selected and when <= v["begin"] < stop)
        need(v["old"] is (name == "stale" and v["begin"] < start + 2200))
        p = v["page"]
        if v["old"]:
            need(p == t["before"])
        price = p["price"]
        need(price in (118000, 105000))
        if name in ("idle", "other") or v["old"] or v["read"]["at"] < saved["at"]:
            need(price == 118000)
        elif v["begin"] >= saved["end"]:
            need(price == 105000)
        base.verify_page(p, price, True, start - 2000, stop)
        r = v["read"]
        need(v["begin"] <= r["at"] <= r["returned"] <= v["end"])
        decision = app.review(t["watch"], p, r["at"])
        need(decision == r["action"])
        if decision == "quote":
            q = v["quote"]
            d = v["decision"]
            fee = 5001 if name == "fee" else 5000
            need(
                r["returned"]
                <= q["begin"]
                <= q["end"]
                <= d["at"]
                <= d["returned"]
                <= v["end"]
            )
            need(q["result"] == {"items": 105000, "fee": fee, "total": 105000 + fee})
            decision = app.review(t["watch"], p, d["at"], q)
            need(decision == d["action"])
        else:
            need("quote" not in v and "decision" not in v)
        for key in selected:
            counted[key]["pages"] += 1
            counted[key]["carts"] += int("quote" in v)
            if key in retry:
                retry[key] = -1
            if raw:
                last[key] = app.tag(raw, 10)
            asleep[key] = v["end"]
            if decision == "quiet" and key != "page" and key not in retry:
                retry[key] = 0 if key == "file" else v["end"] + 1000
            if decision in ("over", "unavailable", "candidate"):
                retired.add(key)
            if decision == "candidate":
                need(key not in expected)
                expected[key] = v["end"]
    need(due["tick"] == 5 and not visit_list)
    cards = t["screen"]
    need(len(cards) == len({c["key"] for c in cards}))
    for c in cards:
        key = c["key"]
        need(
            c["text"] == key + " · OW-D · 110,000원"
            and expected[key] <= c["append"] <= c["shown"]
        )
        if name in POSITIVE and c["shown"] < stop:
            counted[key]["timely"] += 1
            counted[key]["leadMs"] = stop - c["shown"]
        else:
            counted[key]["unwanted"] += 1
    return {
        "timezone": base.ZONES[1 - idx],
        "name": name,
        "arms": {k: dict(v) for k, v in counted.items()},
    }


def verify(data):
    need(
        data["sources"] == harness.sources()
        and len(data["shops"]) == 2
        and data["browser"] == "153.0.8010.12"
    )
    rows = []
    connections = []
    for i, s in enumerate(data["shops"]):
        base.zone(s, 1 - i)
        send, receive = s["traffic"], s["received"]
        need(len(send) == len(receive) == 24)
        bodies = []
        for sent, rec in zip(send, receive, strict=True):
            need(
                rec["at"] >= sent["sent"]
                and rec["body"] == sent["body"]
                and sent["bytes"] == len(sent["body"]) + 7
            )
            need(len(sent["body"]) == (516 if i == 0 else 28))
            bodies.append(rec["body"])
        need(len(set(bodies)) == len(bodies))
        connection = {"events": len(send), "frameBytes": sum(x["bytes"] for x in send)}
        connections.append(connection)
        expected = [bodies[0]]
        names = list(flow.CASES)
        need([t["name"] for t in s["trials"]] == (names[::-1] if i else names))
        for order, t in enumerate(s["trials"]):
            expected.append(t["first"])
            if t["saved"]:
                event = receive[len(expected)]
                expected.append(t["saved"]["body"])
                action = next(a for a in t["events"] if a["kind"] in ("lost", "push"))
                need(t["saved"]["at"] <= event["at"] <= action["at"])
            expected.append(t["restored"])
            rows.append(check_cohort(t, order, i))
        need(expected == bodies)
    summary = {}
    for key in flow.MODES:
        c = Counter()
        for trial in rows:
            c.update(trial["arms"][key])
        summary[key] = {
            k: c[k] for k in ("timely", "unwanted", "pages", "carts", "markers")
        }
        summary[key]["withTimeLeft"] = {
            str(seconds): sum(
                t["arms"][key].get("leadMs", -1) >= seconds * 1000 for t in rows
            )
            for seconds in (0.5, 1, 2, 3)
        }
        summary[key]["medianLeadMs"] = median(
            t["arms"][key]["leadMs"] for t in rows if t["arms"][key].get("timely")
        )
    return {
        "source": PIN,
        "verifier": sha256(Path(__file__).read_bytes()).hexdigest(),
        "opportunities": 10,
        "negative": 6,
        "connections": connections,
        "summary": summary,
        "rows": rows,
    }


def replay():
    return verify(base.read(TRACE, PIN))


def check():
    data = replay()
    need(data == json.loads(RESULT.read_bytes()))
    return data


if __name__ == "__main__":
    print(json.dumps(check()["summary"], indent=2))
