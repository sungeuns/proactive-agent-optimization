"""Reconstruct decisions from the shared quote times and local marker observations."""

import json
import re
from collections import Counter
from hashlib import sha256
from pathlib import Path
from statistics import median

from . import catch_renew_firstknock_capture as capture
from . import catch_renew_firstknock_listen_live as listener

live = capture.live
agent = live.agent
need = live.need
ROOT = capture.ROOT
REPORT = ROOT / "results/catch-renew-firstknock.json"
TRACE = REPORT.parent / "measured" / REPORT.name
PROBE = TRACE.with_name("catch-renew-firstknock-probe.json")
PINS = {
    "trial": "34fb899c3a5d4487261a03901a73c1caaa3e7f94e5e570e03f0c526819b42edd",
    "probe": "0b74179651925298edd9fdf40bf679d5a00330e122e17d8eb36fff45f9cc4625",
    "listen": "4a4ad1151dd21248fc9cf98614ac958fe4480eaf0db65998dcdf483e7004d33e",
}
ZONES = ("Asia/Seoul", "UTC")
POSITIVE = {"early", "second", "later", "short", "cache"}


def read(path, pin):
    raw = path.read_bytes()
    need(sha256(raw).hexdigest() == pin)
    return json.loads(raw, object_pairs_hook=agent.unique)


def zone(doc, i):
    v = doc["versions"]
    need(
        v["wordpress"] == "7.2"
        and v["woocommerce"] == "11.4.1"
        and v["timezone"] == ZONES[i]
    )


def affected(a, b):
    return {i for i in range(64) if agent.tag(a, i + 64) != agent.tag(b, i + 64)}


def probe(data):
    need(len(data) == 2)
    for i, doc in enumerate(data):
        zone(doc, i)
        actions = doc["actions"]
        names = [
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
        need([r["name"] for r in actions] == names)
        need(
            [r["marker"] for r in actions]
            == [
                1,
                1,
                1,
                1,
                1,
                2,
                2,
                2,
                3,
                3,
                4,
                5,
                6,
                7,
                7,
                8,
                14,
                14,
                15,
                16,
                16,
                0,
                17,
                17,
                17,
            ]
        )
        rows = {a["name"]: a["result"] for a in actions}
        for k in ("form", "marked"):
            need(rows[k] == {"label": True, "nonce": True, "checked": k == "marked"})
        for k in ("bad", "guest", "enable", "approveOther", "disable", "again"):
            need(rows[k]["saved"] is (k in ("enable", "approveOther", "again")))
        need(
            rows["private"] == {"status": 404, "saved": False}
            and not rows["afterPrivate"]["enrolled"]
        )
        need(
            not rows["off"]["active"]
            and not rows["inactive"]["enrolled"]
            and rows["restart"]["active"]
        )
        need(
            rows["fault"] == {"price": 102000, "error": True}
            and rows["retry"] == {"price": 102000, "error": False}
        )
        a, b = doc["ids"]
        stamps = doc["stamps"]
        need((a, b) == (10, 11) and len(set(stamps)) == len(stamps) == 18)
        need(all(len(s) == (516 if i else 28) for s in stamps[1:]))
        for n in range(2, 18):
            actual = affected(stamps[n - 1], stamps[n])
            if not i or n in (8, 17):
                want = set(range(64))
            elif 9 <= n <= 13:
                want = {a, b}
            else:
                want = {b if n in (4, 5) else a}
            need(actual == want)
        need(len(doc["races"]) == 5)
        for j, x in enumerate(doc["races"]):
            need(
                x
                == {
                    "marker": j + 9,
                    "results": [
                        {"price": p + j, "error": False} for p in (105200, 108300)
                    ],
                }
            )
    return {"stores": 2, "checks": 50, "pairedSaves": 10, "writesRecovered": 2}


def listen(data):
    need(data["sources"] == listener.sources() and len(data["shops"]) == 2)
    summary = []
    for i, s in enumerate(data["shops"]):
        zone(s, i)
        decisions = [
            "baseline",
            "wait",
            "retry",
            "quiet",
            "quiet",
            "quiet",
            "hold",
            "quiet",
            "retry",
            "check_cart",
            "off",
        ]
        if i:
            decisions[2:4] = ["wait", "wait"]
        need([r["decision"] for r in s["events"]] == decisions)
        calls = Counter()
        order = [
            "start",
            "same",
            "elsewhere",
            "follow",
            "missing",
            "again",
            "broken",
            "recover",
            "stale",
            "retry",
            "end",
        ]
        for event, k in zip(s["events"], order, strict=True):
            need(k == event["scenario"])
            req = event["requests"]
            names = [] if k == "end" else ["marker"]
            if event["decision"] not in ("wait", "off"):
                names.append("product")
            need([r[0] for r in req] == names)
            for path, code, size in req:
                status = (
                    404
                    if path == "marker" and k == "missing"
                    else 503
                    if path == "product" and k == "broken"
                    else 200
                )
                need(status == code)
                if status != 200:
                    need(size == 0)
                elif path == "marker":
                    need(size == (516 if i else 28))
                else:
                    need(size > 500)
                calls[path] += 1
                calls["bodyBytes"] += size
        summary.append(dict(calls))
    return summary


def verify_page(p, price, stock, start, stop):
    need(p["sku"] == "OW-D" and p["id"] == 10 and p["price"] == price)
    need(p["bytes"] > 50000 and re.fullmatch("[a-f0-9]{64}", p["hash"]))
    need(p["api"] is None and p["sentence"] is None and p["markup"] == [])
    o = p["offer"]
    need(o["priceCurrency"] == "KRW" and o["price"] == str(price))
    need(
        o["availability"]
        == "https://schema.org/" + ("InStock" if stock else "OutOfStock")
    )
    need(
        agent.epoch(o["validFrom"]) == start - 8000
        and agent.epoch(o["validThrough"]) == stop
    )


def inspect_visit(r, info, arms, tick):
    start, stop = info["start"], info["stop"]
    watch, p = info["watch"], r["page"]
    name = info["name"]
    need(r["arms"] == arms and r["begin"] >= tick)
    need(r["cached"] is (name == "cache" and r["begin"] < start + 2200))
    if r["cached"]:
        need(p == info["before"])
    amount = p["price"]
    if name == "other" or r["cached"]:
        need(amount == 118000)
    elif r["begin"] >= info["saved"]["end"]:
        need(amount == 105000)
    elif r["result"]["at"] <= info["saved"]["begin"]:
        need(amount == 118000)
    need(amount in (118000, 105000))
    verify_page(p, amount, name != "stock" or amount == 118000, start, stop)
    result = r["result"]
    need(r["begin"] <= result["at"] <= result["returned"] <= r["end"])
    action = agent.review(watch, p, result["at"])
    need(result["action"] == action)
    if action == "quote":
        cart = r["cart"]
        need(
            result["returned"]
            <= cart["begin"]
            <= cart["end"]
            <= r["confirm"]["at"]
            <= r["confirm"]["returned"]
            <= r["end"]
        )
        fee = 5001 if name == "fee" else 5000
        need(cart["result"] == {"items": 105000, "fee": fee, "total": 105000 + fee})
        action = agent.review(watch, p, r["confirm"]["at"], cart)
        need(r["confirm"]["action"] == action)
    else:
        need("cart" not in r and "confirm" not in r)
    return action


def trial(info, index, mode):
    name = info["name"]
    start, stop = info["start"], info["stop"]
    saved = info["saved"]
    watch = info["watch"]
    need(
        watch
        == {
            "id": 10,
            "sku": "OW-D",
            "enabled": name != "off",
            "cap": 110000,
            "prior": 118000,
            "seen": False,
        }
    )
    need(
        stop == start + 6000
        and start % 1000 == 0
        and info["setup"]["at"] < start
        and info["setup"]["amount"] == 118000
    )
    verify_page(info["before"], 118000, True, start, stop)
    need(start + live.CASES[name] <= saved["begin"] <= saved["end"] < stop)
    if name == "other":
        need(saved["result"] == {"price": 89100 + index, "error": False})
    else:
        need(
            saved["result"]["amount"] == 105000
            and saved["result"]["stock"] is (name != "stock")
        )
        need(saved["begin"] <= saved["result"]["at"] <= saved["end"])
    need(
        info["close"]
        == {"price": 125000, "onSale": False, "orders": 0, "holds": 0, "customers": 0}
    )
    normal = info["normalCart"]
    need(
        stop < normal["begin"] <= normal["end"]
        and normal["status"] == 201
        and normal["result"] == {"items": 125000, "total": 125000, "fee": 0}
    )
    first = info["markers"][0]
    moved = saved["stamp"]
    need(len(first) == len(moved) == (516 if mode else 28))
    need(
        affected(first, moved)
        == ({11 if name == "other" else 10} if mode else set(range(64)))
    )
    need(affected(moved, info["closedMarker"]) == ({10} if mode else set(range(64))))
    need(info["markers"] == ([first] if name == "off" else [first, moved]))
    state = {
        key: {"tag": agent.tag(first, 10), "ready": 0, "retry": 0, "done": False}
        for key in live.MODES
    }
    visits = {v["i"]: v for v in info["visits"]}
    need(len(visits) == len(info["visits"]))
    cards = {c["key"]: c for c in info["screen"]}
    need(len(cards) == len(info["screen"]))
    counts = {k: Counter() for k in live.MODES}
    expected = set()
    physical = Counter()
    for i, line in enumerate(info["timing"], 1):
        j, tick, due, which, arms = line
        need(j == i and start + i * 200 <= tick < stop)
        eligible = [
            k
            for k, (stride, _) in live.MODES.items()
            if watch["enabled"]
            and i % stride == 0
            and not state[k]["done"]
            and state[k]["ready"] <= tick
        ]
        need(due == eligible)
        signaled = any(live.MODES[k][1] for k in due)
        need(signaled == (which is not None))
        if signaled:
            need(which in (0, 1))
            if tick > saved["end"]:
                need(which == 1)
            if tick < saved["begin"] - 2:
                need(which == 0)
            physical["markers"] += 1
        raw = info["markers"][which or 0]
        expected_arms = []
        for key in due:
            st = state[key]
            if live.MODES[key][1]:
                counts[key]["markers"] += 1
                counts[key]["markerBytes"] += len(raw)
                retry = bool(st["retry"] and tick >= st["retry"])
                if agent.tag(raw, 10) == st["tag"] and not retry:
                    continue
            expected_arms.append(key)
        need(expected_arms == arms)
        if not arms:
            continue
        v = visits.pop(i)
        action = inspect_visit(v, info, arms, tick)
        physical["pages"] += 1
        physical["carts"] += int("cart" in v)
        for key in arms:
            st = state[key]
            n = counts[key]
            n["pages"] += 1
            n["htmlBytes"] += v["page"]["bytes"]
            n["carts"] += int("cart" in v)
            n["cached"] += int(v["cached"])
            st["ready"] = v["end"]
            if action not in ("hold", "expired"):
                st["tag"] = agent.tag(raw, 10)
            if key == "repair" and action == "quiet":
                st["retry"] = 0 if st["retry"] else v["end"] + 700
            st["done"] = action in ("over", "unavailable", "candidate")
            if action == "candidate" and v["end"] < stop:
                need(key not in expected)
                expected.add(key)
                if key in cards:
                    c = cards[key]
                    need(
                        c["text"] == key + " · OW-D · 110,000원"
                        and v["end"] <= c["append"] <= c["shown"]
                    )
                    if c["shown"] < stop and name in POSITIVE:
                        n["timely"] = 1
                        n["leadMs"] = stop - c["shown"]
                    else:
                        n["unwanted"] = 1
    need(len(info["timing"]) == 29 and not visits and set(cards) <= expected)
    return {
        "name": name,
        "saleLeadMs": stop - saved["end"],
        "physical": dict(physical),
        "arms": {k: dict(v) for k, v in counts.items()},
    }


def verify(doc):
    need(
        doc["sources"] == capture.sources()
        and len(doc["stores"]) == 2
        and doc["browser"] == "153.0.8010.12"
    )
    rows = []
    for i, shop in enumerate(doc["stores"]):
        zone(shop, i)
        need(shop["seed"]["id"] == 10 and shop["other"]["id"] == 11)
        names = list(live.CASES)
        need([r["name"] for r in shop["trials"]] == (names[::-1] if i else names))
        rows.extend(trial(r, j, i) for j, r in enumerate(shop["trials"]))
    totals = {}
    for arm in live.MODES:
        counts = Counter()
        for x in rows:
            counts.update(x["arms"][arm])
        totals[arm] = {
            k: counts[k]
            for k in (
                "timely",
                "unwanted",
                "pages",
                "carts",
                "markers",
                "markerBytes",
                "htmlBytes",
                "cached",
            )
        }
        totals[arm]["medianLeadMs"] = median(
            x["arms"][arm]["leadMs"] for x in rows if x["arms"][arm].get("timely")
        )
    return {"opportunities": 10, "negative": 8, "arms": totals, "trials": rows}


def replay():
    return {
        "pins": PINS,
        "verifier": sha256(Path(__file__).read_bytes()).hexdigest(),
        "probe": probe(read(PROBE, PINS["probe"])),
        "listen": listen(read(listener.OUT, PINS["listen"])),
        "sales": verify(read(TRACE, PINS["trial"])),
    }


def check():
    result = replay()
    need(result == json.loads(REPORT.read_bytes()))
    return result


if __name__ == "__main__":
    print(json.dumps(check()["sales"]["arms"], indent=2))
