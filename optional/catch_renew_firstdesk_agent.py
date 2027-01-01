"""Verify each subprocess exit, current cart, screen event and post-crash lookup."""

import json
from collections import Counter
from hashlib import sha256

from . import catch_renew_firstdesk as native
from . import catch_renew_firstdesk_agent_capture as cap

need = cap.need
OUT = cap.ROOT / "results/catch-renew-firstdesk-agent.json"
RAW = OUT.parent / "measured" / OUT.name
PIN = "b7a742bf1669ce9efd148b45344077337e8a1099ddd50c5543c7818061c1f1d8"
KEYS = ("a0", "a1", "a3", "b1", "x3", "q2")
POSITIVE = {"a0": "discount", "a1": "restock", "a3": "both"}


def store(data):
    need(data["orders"] == 0 and data["versions"]["timezone"] == data["zone"])
    need(
        data["versions"]["woocommerce"] == "11.4.1"
        and data["versions"]["wordpress"] == "7.2"
    )
    ids, until = data["ids"], data["until"]
    need(len(set(ids)) == len(ids) == 8 and len(data["ops"]) == 35)
    need(len(data["editions"]) == len(data["prime"]) == 4)
    t = 0
    events = iter(data["ops"])

    def consume(key, op, code=0):
        nonlocal t
        event = next(events)
        need((key, op, code) == (event["key"], event["op"], event["exit"]))
        need(t <= event["start"] <= event["end"] < until * 1000)
        t = event["end"]
        if code:
            need("result" not in event)
        return event

    def observed(event, j, reason=None):
        result = event["result"]
        seen = result["observed_ms"]
        need(event["start"] <= seen <= event["end"])
        expected = {
            "action": "observing",
            "products": 8,
            "edition": j + 1,
            "observed_ms": seen,
        }
        if reason:
            expected.update(
                action="check_cart",
                sku="INBOX-" + event["key"][-1],
                reason=reason,
                total=100000,
                before=until,
            )
        need(result == expected and event["calls"] == [])

    def quiet(event, action):
        need(event["result"] == {"action": action} and not event["calls"])

    for j, ed in enumerate(data["editions"]):
        at = ed["stamp"]["at"]
        need(t // 1000 <= at <= ed["listing"][0] and ed["stamp"]["until"] >= until)
        if not j:
            for i, row in enumerate(data["prime"]):
                native.cart(row, i, 0, False)
                need(
                    ed["listing"][1]
                    <= row[1]
                    <= row[2]
                    <= data["ops"][0]["start"] // 1000
                )
        for key in KEYS:
            event = consume(key, "step" if j else "start")
            native.listing(
                ed["listing"] + [ed["products"]], ids, j, False, event["start"]
            )
            if key == "x3" and j:
                quiet(event, "cancelled")
            else:
                reason = (
                    POSITIVE.get(key)
                    if j == 3 or (j == 2 and key in ("a0", "a1"))
                    else None
                )
                observed(event, j, reason)
        if not j:
            quiet(consume("x3", "cancel"), "cancelled")

    def cart(event, slot):
        call = event["calls"][0]
        need(
            call["op"] == "cart"
            and event["start"] <= call["start"] <= call["end"] <= event["end"]
        )
        need(
            call["start"] // 1000
            <= call["trace"][1]
            <= call["trace"][2]
            <= call["end"] // 1000
        )
        need(native.cart(call["trace"], slot, 3, True) == 100000)
        return call["end"]

    wrong = consume("a0", "review", 2)
    cart(wrong, 2)
    need(len(wrong["calls"]) == 1)
    for key, reason in POSITIVE.items():
        i = int(key[-1])
        event = consume(key, "review", -9 if key == "a1" else 0)
        need(len(event["calls"]) == 2)
        checked = cart(event, i)
        show = event["calls"][1]
        need(
            show["op"] == "show"
            and show["reason"] == reason
            and checked
            <= show["start"]
            <= show["before"]
            <= min(event["calls"][0]["start"] + 2500, until * 1000)
        )
        native.card(
            show["card"], i, reason, show["start"], event["end"], show["before"]
        )
        details = {"sku": "INBOX-" + key[-1], "reason": reason, "total": 100000}
        if key == "a1":
            event = consume(key, "review")
            (lookup,) = event["calls"]
            need(
                lookup["op"] == "lookup"
                and event["start"] <= lookup["start"] <= event["end"]
            )
            need(
                lookup["receipt"]
                == details | {"seq": 4, "shown_ms": show["card"]["shown"]}
            )
        need(event["result"] == details | {"action": "done"})
        if i != 3:
            quiet(consume(key, "review"), "done")
    observed(consume("b1", "review"), 3)
    quiet(consume("x3", "review"), "cancelled")
    observed(consume("q2", "review"), 3)
    need(next(events, None) is None)
    counts = Counter(e["op"] for e in data["ops"])
    counts.update(c["op"] for e in data["ops"] for c in e["calls"])
    counts.update(
        processes=len(data["ops"]),
        wrongCartHeld=1,
        recovered=1,
        eligible=3,
        quietControls=3,
        duplicates=0,
        late=0,
        orders=0,
    )
    return counts


def summarize(data):
    need(data["sources"] == cap.sources() and data["browser"] == "153.0.8010.12")
    need([s["zone"] for s in data["stores"]] == ["UTC", "Asia/Seoul"])
    total = Counter()
    for s in data["stores"]:
        total.update(store(s))
    return {
        "total": total,
        "scope": "Two local shops. Each operation used a fresh CLI. Screen host stayed alive across client exits. No push or human receipt.",
    }


def frozen():
    raw = RAW.read_bytes()
    need(sha256(raw).hexdigest() == PIN)
    return json.loads(raw, object_pairs_hook=native.public.app.base.unique)


def check():
    result = summarize(frozen())
    need(result == json.loads(OUT.read_bytes()))
    return result


if __name__ == "__main__":
    print(json.dumps(check()["total"]))
