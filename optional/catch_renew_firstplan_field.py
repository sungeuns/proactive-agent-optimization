"""Verify the local web_fetch observations and replay against paired measured carts."""

import json
import re
import sys
from collections import Counter
from itertools import product

from . import catch_renew_firstplan_field_bridge as bridge
from . import catch_renew_firstplan_field_live as lab
from . import catch_renew_firstplan_field_reader as reader

ROOT = lab.ROOT
app = lab.application
shop = lab.shop
need = lab.need
PIN = "0e5430ac4c14b08aedeeccd09e7ba605f37934d6f89624405c939a483769eb15"
MODULE = "648955e062b511cadbc01640f713218edfa70bd535e9b0926349ad0f830de4a5"
OUT = ROOT / "results/catch-renew-firstplan-field.json"
RAW = OUT.parent / "measured" / OUT.name
BRIDGE_PIN = "997c6fdaf253dc25953853a00ee6f737d6c75b31d07c3d1ba6b1eb568f2f00a1"
BRIDGE_RAW = RAW.with_name("catch-renew-firstplan-field-bridge.json")
LANES = (*lab.LANES, "hold", "edge")
BUDGET = 6


def verify_bridge(buf):
    need(lab.sha(buf) == BRIDGE_PIN)
    data = json.loads(buf, object_pairs_hook=app.terms.unique)
    need(
        data["sources"] == bridge.signature()
        and data["module"] == MODULE
        and data["node"] == "24.19.0"
    )
    origin = None
    stats = Counter()
    acquired = {}
    for (doc, req), obs in zip(bridge.examples(), data["out"], strict=True):
        msg = obs["message"]
        if origin is None:
            origin = msg["url"].removesuffix(req["path"])
            need(re.fullmatch(r"http://127\.0\.0\.1:[0-9]{1,5}", origin))
        path = req["path"]
        url = origin + path
        cached = path in acquired
        clipped = path.endswith("/long")
        need(msg["url"] == msg["finalUrl"] == url and obs["path"] == path)
        need(obs["gets"] == int(not cached) and msg.get("cached", False) is cached)
        need(msg["contentType"] == req["media"] and msg["extractMode"] == req["mode"])
        need(msg["truncated"] is clipped)
        stats.update(fetch=1, gets=obs["gets"])
        if clipped:
            need(msg["spill"]["path"] == "OMITTED" and "OMITTED" in msg["text"])
        payload = json.dumps(msg, ensure_ascii=False).encode()
        args = {"now": doc["asof"], "store": doc["store"], "url": url}
        try:
            decoded = reader.consume(payload, **args)
        except ValueError:
            need(cached or clipped)
            if cached:
                recovered = reader.consume(payload, **args, allow_cache=True)
                need(recovered == acquired[path] and recovered != doc)
                stats["heldCache"] += 1
            else:
                stats["heldTruncated"] += 1
        else:
            need(not cached and not clipped and decoded == doc)
            acquired[path] = decoded
            stats["exact"] += 1
    return dict(stats)


def verify(raw, stores):
    need(
        raw["version"] == lab.package.VERSION
        and raw["module"] == MODULE
        and raw["node"] == "24.19.0"
    )
    need(raw["sources"] == lab.sources())
    texts = raw["texts"]
    need(all(lab.sha(text) == key for key, text in texts.items()))
    used = set()
    returned = {}
    decoded = {}
    counts = Counter()
    previous = 0
    extracted = {}
    lengths = {}
    for i, (recorded, (key, doc, request)) in enumerate(
        zip(raw["out"], lab.fixtures(stores), strict=True)
    ):
        fmt, mode, cap = key[:3]
        path = request["path"]
        need(recorded["i"] == i and recorded["path"] == path)
        need(previous <= recorded["start"] <= recorded["end"])
        previous = recorded["end"]
        need(lab.sha(request["body"]) == recorded["served"])
        need(recorded["extractor"] == ("raw-html" if fmt == "html" else "json"))
        cached = len(key) == 7 and key[-2] == "same" and key[-1] > 0
        need(recorded["cached"] is cached and recorded["gets"] == int(not cached))
        need(recorded["bytes"] == (0 if cached else len(request["body"].encode())))
        if cached:
            expected = returned[path]
        else:
            expected = doc
            returned[path] = doc
        first = recorded["text"]
        used.add(first)
        need(0 < recorded["length"] == len(texts[first]) <= cap)
        saved = recorded["saved"]
        clipped = saved is not None
        need(recorded["truncated"] is clipped and recorded["reads"] == int(clipped))
        if clipped:
            used.add(saved)
            need(saved != first and texts[saved].startswith(texts[first]))
        complete = saved or first
        if (fmt, mode, complete) not in decoded:
            decoded[fmt, mode, complete] = reader.parse(texts[complete], fmt, mode)
        payload = decoded[fmt, mode, complete]
        need(payload == expected)
        counts.update(
            fetch=1,
            gets=recorded["gets"],
            cacheHits=int(cached),
            reads=recorded["reads"],
            bytes=recorded["bytes"],
        )
        if len(key) == 4:
            n = key[-1]
            need(len(payload["steps"]) == n)
            lengths.setdefault(f"{fmt}/{mode}/{cap}", {})[str(n)] = {
                "bodyBytes": recorded["bytes"],
                "firstChars": recorded["length"],
                "fullChars": len(texts[complete]),
                "read": int(clipped),
            }
            continue
        need(not clipped)
        extracted[key] = (payload, recorded["gets"], recorded["bytes"])
    need(used == set(texts))
    counts.update(distinct=len(used), elapsedMs=previous - raw["out"][0]["start"])
    return extracted, dict(counts), lengths


def cart_set(store, i):
    """Success is a new in-budget condition, judged by a separate fresh cart."""
    old, now = store["frames"][i - 1 : i + 1]
    prior = {r[0]: shop.quote(r) for r in old["prime" if i == 1 else "fresh"]}
    fresh = {r[0]: shop.quote(r) for r in now["fresh"]}
    items = []
    eligible = set()
    for pos, cart in enumerate(now["return"]):
        slot = cart[0]
        p = now["public"]["prices"][slot % 10]
        items.append(
            {"price": p, "limit": p, "prior": prior[slot], "coupon": slot >= 10}
        )
        if prior[slot] > p >= fresh[slot]:
            eligible.add(pos)
    return items, eligible, fresh, now["return"]


def score_carts(trial, order, max_checks):
    items, eligible, fresh, carts = trial
    need(0 <= max_checks <= BUDGET and len(order) == len(set(order)))
    c = Counter(opportunities=len(eligible), correct=0, wrong=0, cartGets=0, errors=0)
    for j in order:
        if c["cartGets"] == max_checks:
            break
        item = items[j]
        need(item["prior"] > item["limit"])
        cart = carts[j]
        for r in cart[-1]:
            if c["cartGets"] == max_checks:
                break
            c["cartGets"] += 1
            if r[-1]:
                c["errors"] += 1
                continue
            if r[3] <= item["limit"]:
                if j in eligible and fresh[cart[0]] == r[3]:
                    c["correct"] += 1
                else:
                    c["wrong"] += 1
            break
    need(c["correct"] <= c["opportunities"] and c["wrong"] == 0)
    return c


def panel(stores):
    return {
        (s, i): cart_set(store, i)
        for s, store in enumerate(stores)
        for i in range(1, len(store["frames"]))
    }


def baseline(carts):
    c = Counter()
    for trial in carts.values():
        order = [i for i, w in enumerate(trial[0]) if w["prior"] > w["limit"]]
        c.update(score_carts(trial, order, BUDGET))
    return dict(c)


def series(stores, carts, reads, settings, plan, lane, fallback):
    totals = Counter(
        enrollBytes=0, enrollGets=0, fetch=0, gets=0, bytes=0, matchedRule=0
    )
    need(lane in LANES)
    source = "clock" if lane in ("edge", "hold") else lane
    for s, store in enumerate(stores):
        name = f"lab{s}"
        previous = None
        next_due = None
        for i, f in enumerate(store["frames"]):
            now = f["public"]["at"]
            requested = (
                not i or lane in lab.LANES or (lane == "edge" and next_due <= now)
            )
            if requested:
                new, gets, size = reads[(*settings, s, plan, source, i)]
                current = app.replace(previous, new, now)
                if i:
                    totals.update(fetch=1, gets=gets, bytes=size)
                else:
                    totals.update(enrollBytes=size, enrollGets=gets)
            else:
                current = previous
            previous = current
            next_due = next(t for t in app.boundaries(current) if t > now)
            if not i:
                continue
            terms = app.current(current, name, now)
            totals["matchedRule"] += int(
                [terms[k] for k in lab.KEYS] == f["public"]["terms"]
            )
            trial = carts[s, i]
            order = app.terms.shortlist(terms, now, trial[0], fallback=fallback)
            totals.update(score_carts(trial, order, BUDGET - int(requested)))
    totals["calls"] = totals["fetch"] + totals["cartGets"]
    need(totals["calls"] <= 14 * BUDGET and totals["opportunities"] == 28)
    return dict(totals)


def compare(stores, reads):
    data = panel(stores)
    rows = {}
    for plan, lane, fallback in product(lab.PLANS, LANES, (False, True)):
        example = None
        sizes = {}
        for fmt, mode, cap in product(lab.FORMATS, lab.MODES, lab.CAPS):
            r = series(stores, data, reads, (fmt, mode, cap), plan, lane, fallback)
            cost = [r.pop("enrollBytes"), r.pop("bytes")]
            need(sizes.setdefault(fmt, cost) == cost)
            if example is None:
                example = r
            need(example == r)
        rows[f"{plan}/{lane}" + ("/fill" if fallback else "")] = example | {
            "bytesByFormat": sizes
        }
    return {"priorOnly": baseline(data), "budget": BUDGET, "paired": rows}


def replay():
    buf = RAW.read_bytes()
    need(lab.sha(buf) == PIN)
    raw = json.loads(buf, object_pairs_hook=app.terms.unique)
    stores = lab.stores()
    observations, counts, lengths = verify(raw, stores)
    return {
        "pin": PIN,
        "adapter": verify_bridge(BRIDGE_RAW.read_bytes()),
        "adapterPin": BRIDGE_PIN,
        "module": MODULE,
        "openclaw": raw["version"],
        "node": raw["node"],
        "measured": counts,
        "longCalendars": lengths,
        **compare(stores, observations),
    }


def check():
    result = replay()
    need(json.loads(OUT.read_bytes(), object_pairs_hook=app.terms.unique) == result)
    return result


def main():
    if sys.argv[1:] == ["--demo"]:
        data = check()
        print("웹 도구 실측", data["measured"]["fetch"], "회")
        print("경로별 새 할인 후보 · 한 차례 최대 6회 조회 · 목표 28건")
        for key in (
            "current/same",
            "all/same",
            "amend/same",
            "amend/edge",
            "one/edge",
            "one/hold",
        ):
            row = data["paired"][key]
            print(
                key,
                row["correct"],
                "건 · 공개 조회와 장바구니 합계",
                row["calls"],
                "회",
            )
    else:
        need(not sys.argv[1:])
        print(json.dumps(check()["measured"]))


if __name__ == "__main__":
    main()
