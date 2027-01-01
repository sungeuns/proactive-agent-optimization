"""Replay the bounded ID trial, real merchant writes and local guest checks."""

import json
from collections import Counter

from . import catch_renew_firstknock as prior
from . import catch_renew_firstlist_capture as capture
from . import catch_renew_firstlist_follow_live as follow

live = capture.live
app = live.agent
need = live.need
ROOT = capture.ROOT
REPORT = ROOT / "results/catch-renew-firstlist.json"
TRACE = REPORT.parent / "measured" / REPORT.name
PROBE = TRACE.with_name("catch-renew-firstlist-probe.json")
FOLLOW = TRACE.with_name("catch-renew-firstlist-follow.json")
PINS = {
    "probe": "89b6549d22e7c4072868d58483ac89943f69db12df3c50934584fb51c5994161",
    "follow": "a40ffd8e95c2bd6fd1aa2e80999c3435843c76945e1f75a5557a9fe2da13174e",
    "trial": "110ca364af6fbfc925dab82c56a87bad17e236501d84c52ac19a73cb0e921df3",
}


def files(run, history):
    end = len(history)
    key = {"run": run, "end": end}

    def encode(d):
        return json.dumps(d, separators=(",", ":"))

    result = {
        "head.json": encode(key),
        "tail.json": encode(key | {"ids": history[-64:]}),
    }
    for i in range(max(0, (end - 1) // 64 - 63), (end + 63) // 64):
        part = history[i * 64 : i * 64 + 64]
        result[f"{run}-{i}.json"] = encode(
            {"run": run, "end": i * 64 + len(part), "ids": part}
        )
    return result


def probe(rows):
    need(len(rows) == 2)
    names = (
        [
            "on",
            "untouched",
            "form",
            "bad",
            "guest",
            "enable",
            "marked",
            "same",
            "down",
            "other",
            "approveOther",
            "otherMoved",
            "stock",
            "back",
            "fault",
            "retry",
        ]
        + ["parallel"] * 8
        + [
            "broken",
            "long",
            "next",
            "disable",
            "withdrawn",
            "again",
            "private",
            "afterPrivate",
            "off",
            "restart",
            "inactive",
            "after",
        ]
    )
    runs = 0
    for index, doc in enumerate(rows):
        prior.zone(doc, index)
        need(doc["ids"] == [10, 74] and [e["name"] for e in doc["events"]] == names)
        history = []
        seen = set()
        extra = {}
        for event in doc["events"]:
            name = event["name"]
            result = event["result"]
            data = event["files"]
            if name == "disable":
                extra = {"other.json": "{}"}
            if name == "off":
                need(data == extra and not result["active"])
                continue
            head = app.decode(data["head.json"], "head")
            if name in ("on", "retry", "broken", "disable", "private", "restart"):
                run = head["run"]
                need(run not in seen)
                seen.add(run)
                history = []
            need(head["run"] == run)
            if name in ("bad", "guest", "disable"):
                need(not result["saved"])
            if name in ("form", "marked"):
                need(
                    result
                    == {"label": True, "nonce": True, "checked": name == "marked"}
                )
            if name in ("afterPrivate", "inactive"):
                need(not result["enrolled"])
            if name == "private":
                need(result == {"status": 404, "saved": False})
            if name in ("enable", "down", "stock", "back", "broken", "again"):
                history.append(10)
            if name in ("approveOther", "otherMoved"):
                history.append(74)
            if name in ("retry", "fault"):
                need(result["error"] == (name == "fault"))
            if name == "parallel":
                pair = app.decode(data["tail.json"], "tail")["ids"][-2:]
                need(sorted(pair) == [10, 74] and all(not r["error"] for r in result))
                history.extend(pair)
            if name in ("long", "next"):
                n = 4095 if name == "long" else 1
                need(result["count"] == n and result["raw"])
                history.extend([74] * n)
                for mode in ("head", "hybrid"):
                    old = {"run": run, "end": 0}
                    decision = app.choose([10, 74, 88], old, data.__getitem__, mode)
                    need(
                        decision["kind"]
                        == ("changes" if name == "long" else "retention")
                    )
                    need(
                        decision["check"]
                        == ([10, 74] if name == "long" else [10, 74, 88])
                    )
            need(data == files(run, history) | extra)
        runs += len(seen)
    return {
        "runs": runs,
        "concurrentPairs": 16,
        "retainedChunks": 64,
        "publisherOnly": 8192,
    }


def listener(raw):
    need(raw["sources"] == follow.sources() and len(raw["shops"]) == 2)
    names = [
        "start",
        "same",
        "other",
        "discount",
        "again",
        "up",
        "missing",
        "broken",
        "recover",
        "stale",
        "retry",
        "end",
        "withdraw",
    ] + ["quiet"] * 12
    kinds = (
        [
            "start",
            "idle",
            "changes",
            "changes",
            "idle",
            "changes",
            "repair",
            "hold",
            "audit",
            "changes",
            "idle",
            "idle",
            "reset",
        ]
        + ["idle"] * 11
        + ["audit"]
    )
    types = Counter()
    audit_types = Counter()
    for idx, shop in enumerate(raw["shops"]):
        prior.zone(shop, idx)
        events = shop["events"]
        need([e["scenario"] for e in events] == names)
        need([e["decision"]["kind"] for e in events] == kinds)
        need(
            events[6]["cursor"] == events[7]["cursor"]
            and events[7]["cursor"]["end"] + 1 == events[8]["cursor"]["end"]
        )
        need(events[11]["cursor"]["run"] != events[12]["cursor"]["run"])
        for i, e in enumerate(events):
            name, decision = e["scenario"], e["decision"]
            need(
                decision["check_cart"]
                == ([10] if name in ("discount", "missing", "retry") else [])
            )
            p = 0
            for path, status, length in e["requests"]:
                tag = (
                    "price"
                    if path == "product"
                    else "head"
                    if path == "head.json"
                    else "part"
                )
                types[tag] += 1
                p += int(tag == "price")
                if name == "missing" and tag == "part":
                    need(status == 404)
                elif name == "broken" and tag == "price":
                    need(status == 503)
                else:
                    need(status == 200 and length > 0)
            need(p == int(i in [0, 3, 5, 6, 7, 8, 9, 10, 12, 24]))
        need(
            shop["withdrawal"]
            == {"oldFilesOnError": True, "clearedOnRetry": True, "deactivated": True}
        )
        need([r["case"] for r in shop["counts"]] == ["ok", "stuck", "joint"])
        for case in shop["counts"]:
            key = case["case"]
            phases = case["phases"]
            need(len(phases) == 14)
            need(
                phases[12]["decision"]["kind"]
                == ("mismatch" if key == "stuck" else "matched")
            )
            for j, phase in enumerate(phases):
                expected = j == {"ok": -1, "stuck": 12, "joint": 13}[key]
                need(phase["decision"]["check_cart"] == ([10] if expected else []))
                calls = Counter()
                for path, status, size in phase["requests"]:
                    label = (
                        path
                        if path in ("counts.txt", "head.json", "product")
                        else "part"
                    )
                    calls[label] += 1
                    need(status == 200 and size > 0)
                    if label == "counts.txt":
                        need(size == 516)
                need(
                    calls["head.json"] == 1 and calls["counts.txt"] == int(j in (0, 12))
                )
                need(
                    calls["product"]
                    == int(j == 0 or expected or (j == 13 and key == "stuck"))
                )
                audit_types.update(calls)
    return {
        "steps": 50,
        "cartCandidates": 6,
        "requests": dict(types),
        "tallySteps": 84,
        "tallyRequests": dict(audit_types),
        "tallyCandidates": 4,
        "withdrawalRepairs": 2,
    }


def validate(r):
    name = r["name"]
    n = live.CASES[name]
    active = name != "off"
    positive = name.startswith("first") or name in ("last", "missing")
    other = name.startswith("other")
    stop = r["stop"]
    watch = r["watch"]
    need(
        watch
        == {
            "id": 10,
            "sku": "OW-D",
            "enabled": active,
            "prior": 118000,
            "cap": 110000,
            "seen": False,
        }
    )
    need(
        r["setup"]["amount"] == r["before"]["price"] == 118000
        and r["setup"]["at"] <= r["start"]
    )
    need(prior.agent.epoch(r["before"]["offer"]["validThrough"]) == stop)
    batch = r["saves"]
    need(n == batch["count"] and batch["raw"] is False)
    need(r["start"] <= batch["begin"] <= batch["end"] <= r["saved"]["end"] < stop)
    changed = r["saved"]["changed"]
    if other:
        need(changed is None)
    else:
        need(changed["amount"] == 105000 and changed["stock"] == (name != "stock"))
        need(r["start"] <= changed["at"] <= r["saved"]["end"])
        need(
            changed["at"] >= batch["end"]
            if name == "last"
            else changed["at"] <= batch["begin"]
        )
    need(prior.affected(r["prior"], r["marker"]) == {10})
    old = r["old"]
    delta = [74] * n
    if not other:
        delta.insert(len(delta) if name == "last" else 0, 10)
    raw = r["files"]
    end = old["end"] + len(delta)
    top = app.decode(raw["head.json"], "head")
    need(top == {"run": old["run"], "end": end})
    tail = app.decode(raw["tail.json"], "tail")
    need(
        tail["run"] == old["run"]
        and tail["end"] == end
        and tail["ids"][-len(delta) :] == delta[-64:]
    )
    keys = {"head.json", "tail.json"}
    for i in range(old["end"] // 64, (end + 63) // 64):
        if name == "missing" and i == old["end"] // 64:
            continue
        key = f"{old['run']}-{i}.json"
        keys.add(key)
        part = app.decode(raw[key], "part")
        need(part["run"] == old["run"] and part["end"] == min(end, 64 * i + 64))
        for pos, pid in enumerate(part["ids"], i * 64):
            if pos >= old["end"]:
                need(delta[pos - old["end"]] == pid)
    need(set(raw) == keys)
    selected = live.plans(watch, old, raw, r["prior"], r["marker"])
    need(selected == r["selection"])
    if active:
        need(
            selected["head"]["kind"]
            == selected["hybrid"]["kind"]
            == ("repair" if name == "missing" else "changes")
        )
        need(
            bool(selected["head"]["check"])
            == bool(selected["hybrid"]["check"])
            == (not other)
        )
        need(bool(selected["tail"]["check"]) == (not other or n > 64))
        visit = r["visit"]
        item = visit["page"]
        first = visit["review"]
        need(
            r["saved"]["end"]
            <= visit["start"]
            <= first["at"]
            <= first["returned"]
            < stop
        )
        need(
            prior.agent.epoch(item["offer"]["validThrough"]) == stop
            and item["price"] == (118000 if other else 105000)
        )
        need(first["action"] == prior.agent.review(watch, item, first["at"]))
        if positive or name == "fee":
            cart = visit["cart"]
            last = visit["confirm"]
            need(
                first["action"] == "quote"
                and first["returned"]
                <= cart["begin"]
                <= cart["end"]
                <= last["at"]
                <= last["returned"]
                < stop
            )
            need(
                last["action"]
                == prior.agent.review(watch, item, last["at"], cart)
                == ("candidate" if positive else "over")
            )
            need(cart["result"]["total"] == 110000 + int(name == "fee"))
        else:
            need(
                first["action"] == ("quiet" if other else "unavailable")
                and "cart" not in visit
            )
    else:
        need(r["visit"] is None)
    expected = {k for k, v in selected.items() if positive and v["check"]}
    need(
        {x["key"] for x in r["screen"]} == expected
        and len(r["screen"]) == len(expected)
    )
    for card in r["screen"]:
        need(
            card["text"] == card["key"] + " · OW-D · 110,000원"
            and last["returned"] <= card["append"] <= card["shown"] < stop
        )
    need(
        r["close"]
        == {"price": 125000, "onSale": False, "orders": 0, "holds": 0, "customers": 0}
    )
    regular = r["normalCart"]
    need(
        stop < regular["begin"]
        and regular["status"] == 201
        and regular["result"] == {"items": 125000, "fee": 0, "total": 125000}
    )
    return positive, other


def sales(data):
    need(data["sources"] == capture.sources() and len(data["stores"]) == 2)
    arms = {
        k: Counter(timely=0, false=0, price=0, unrelated=0, metadata=0, bytes=0)
        for k in live.MODES
    }
    total = 0
    changes = 0
    shown = []
    for idx, shop in enumerate(data["stores"]):
        prior.zone(shop, idx)
        need([shop["seed"]["id"], shop["other"]["id"]] == [10, 74])
        need(
            [r["name"] for r in shop["trials"]]
            == list(live.CASES)[:: 1 if not idx else -1]
        )
        for r in shop["trials"]:
            positive, other = validate(r)
            total += positive
            changes += r["saves"]["count"]
            for k, item in r["selection"].items():
                arms[k]["price"] += len(item["check"])
                arms[k]["unrelated"] += other and bool(item["check"])
                arms[k]["metadata"] += len(item["reads"])
                for path in item["reads"]:
                    arms[k]["bytes"] += len(
                        r["marker"]
                        if path == "changed.txt"
                        else r["files"].get(path, "")
                    )
            for card in r["screen"]:
                arms[card["key"]]["timely" if positive else "false"] += 1
                shown.append(r["stop"] - card["shown"])
    need(
        total == 14
        and all(
            a["timely"] == (6 if k == "recent" else total) and not a["false"]
            for k, a in arms.items()
        )
    )
    return {
        "opportunities": total,
        "controls": 30 - total,
        "otherSaves": changes,
        "minimumLeadMs": min(shown),
        "browser": data["browser"],
        "arms": arms,
    }


def replay():
    return {
        "sha256": PINS,
        "storage": probe(prior.read(PROBE, PINS["probe"])),
        "listener": listener(prior.read(FOLLOW, PINS["follow"])),
        "sales": sales(prior.read(TRACE, PINS["trial"])),
    }


def check():
    data = replay()
    need(data == json.loads(REPORT.read_bytes()))
    return data


if __name__ == "__main__":
    print(json.dumps(check()["sales"], ensure_ascii=False))
