"""Reconstruct the eligibility set from independent guest carts, then audit every receipt."""

import json
from collections import Counter
from hashlib import sha256

from . import catch_renew_firstfleet_capture as cap
from .catch_renew_firstecho import sizes

live = cap.live
need, public = live.need, live.public
RAW = cap.ROOT / "results/measured/catch-renew-firstfleet.json"
OUT = RAW.parent.parent / RAW.name
PIN = "a1676aa53123bca5f235d81b535f0e8730776d3315d634b97c3ba47a31724ef7"
SCALE_PIN = "82f05acf3fff64e0046762569a542051b415effad025fab238a8afa90ef9ec0f"
STEPS = {
    "start": 2,
    "repeat": 2,
    "visible": 3,
    "return": 6,
    "returnRetry": 6,
    "again": 8,
    "againRetry": 8,
}


def trace(rec, i, row, private=False):
    slot, start, end, codes, length, lines, ext = rec
    need(slot == i and row[1] <= start <= end < row[4])
    need(codes == ([200] if private else [200, 200, 201, 200]) and length > 0)
    need(lines == [[row[2], 0, row[3], sum(row[2:4]), []]])
    need(
        ext
        == {
            "sku": live.ROSTER[i],
            "currency": "KRW",
            "now": row,
            "after": 0,
            "peak": [],
        }
    )
    return lines[0][3]


def evidence(s):
    need(s["orders"] == 0 and s["versions"]["timezone"] == s["zone"])
    need(
        s["versions"]["wordpress"] == "7.2" and s["versions"]["woocommerce"] == "11.4.1"
    )
    past = [[] for _ in range(8)]
    truth = []
    prev = 0
    for seq, (rec, args) in enumerate(
        zip(s["editions"], live.design(), strict=True), 1
    ):
        name, prices, fee, _ = args
        rows = rec["rows"]
        need(
            rec["name"] == name
            and len(rec["truth"]) == len(rows) == len(rec["public"]) == 8
        )
        at = rows[0][1]
        need(prev // 1000 <= at <= rec["done"] // 1000 < at + 35)
        prev = rec["done"]
        costs = []
        for i, row in enumerate(rows):
            need(row == [seq, at, prices[i], fee, at + 35])
            past[i].append(row)
            costs.append(trace(rec["truth"][i], i, row))
            doc = {"sku": live.ROSTER[i], "currency": "KRW", "rows": past[i]}
            need(public.signal.publish(doc) == rec["public"][i])
            if seq == 2 and i < 7:
                trace(rec["prime"][i], i, row)
        truth.append(costs)
    return truth


def eligible(truth, seen):
    answer = {}
    for letter, limit in (("a", 100000), ("b", 100001)):
        for i in range(6):
            for seq in (3, 6, 8):
                if truth[seq - 1][i] <= limit and any(
                    truth[j - 1][i] > limit for j in seen if 2 <= j < seq
                ):
                    answer[letter + str(i)] = seq
                    break
    return answer


def audit(s, truth, mode):
    style, size = live.MODES[mode]
    target = eligible(truth, range(2, 9))
    need(target == {"a0": 6, "a1": 6, "a2": 6, "a4": 8, "a5": 8})
    detectable = eligible(truth, (2, 3, 6, 8)) if style == "price" else target
    counts = Counter(
        watches=12,
        eligible=len(target),
        false=0,
        duplicates=0,
        late=0,
        blocked=0,
        recovered=0,
        receiptLookup=0,
    )
    shown = {}
    done = set()
    cache = {}
    records = [r for r in s["checks"] if r["mode"] == mode]
    for (step, seq), r in zip(STEPS.items(), records, strict=True):
        rec = s["editions"][seq - 1]
        need(
            r["step"] == step
            and rec["rows"][0][1] * 1000 <= r["begin"] <= r["end"] <= rec["done"]
        )
        pages = public.groups(live.SHOP, rec["public"], size)
        need(len(r["pages"]) == (6 + size - 1) // size)
        need(sorted(p[0] for p in r["pages"]) == list(range(len(r["pages"]))))
        for g, status, etag, meter in r["pages"]:
            old = cache.get(g)
            reply = public.response(pages[str(g)], style, old)
            need(reply["etag"] == etag and status == reply["status"])
            need(meter == sizes(reply, style + "/" + str(g), old))
            need((status == 304) == (step in ("repeat", "returnRetry", "againRetry")))
            cache[g] = etag
            counts.update(
                gets=1,
                notModified=int(status == 304),
                publicBytes=meter["sent"] + meter["received"],
                bodyBytes=meter["body"],
            )
        expected = {
            letter + str(i): "quiet"
            for i in range(6)
            for letter in "ab"
            if letter + str(i) not in done
        }
        pending = {}
        t = r["begin"]
        for call in r["calls"]:
            op, key = call["op"], call["key"]
            i = int(key[1:])
            need(
                t <= call["begin"] <= r["end"]
                and key in expected
                and detectable[key] == target[key] == seq
            )
            t = call["begin"]
            if op == "cart":
                need(key not in shown and key not in pending)
                bad = step == "return" and key == "a1"
                j = 3 if bad else i
                q = call["trace"]
                trace(q, j, rec["rows"][j], True)
                need(
                    t // 1000 <= q[1] <= q[2] <= call["end"] // 1000
                    and call["end"] <= r["end"]
                )
                t = call["end"]
                counts.update(privateGET=1, privateBodyBytes=q[4])
                if bad:
                    counts["blocked"] += 1
                    expected[key] = "retry"
                else:
                    pending[key] = t
                    if key == "a1":
                        need(step == "returnRetry")
                        counts["recovered"] += 1
            elif op == "show":
                card = call["card"]
                need(key not in shown and key in pending)
                at = card["shown"]
                need(
                    pending[key] <= t <= card["append"] <= at <= r["end"]
                    and at < pending.pop(key) + 2500
                )
                need(at < rec["rows"][i][4] * 1000)
                need(
                    card["nodes"] == 1
                    and card["reused"] is False
                    and card["key"] == str(i)
                )
                need(
                    card["text"] == f"{mode} · INBOX-{i} · 100,000원"
                    and truth[seq - 1][i] == 100000
                )
                shown[key] = {"seq": seq, "total": 100000, "shown_ms": at}
                t = at
                if key == "a2":
                    need(call["lost"] is True)
                    expected[key] = "pending"
                    continue
            else:
                need(
                    op == "lookup"
                    and key == "a2"
                    and step == "returnRetry"
                    and key in shown
                )
                counts["receiptLookup"] += 1
            if op != "cart":
                need(call["answer"] == shown[key] and key not in done)
                expected[key] = "done"
                done.add(key)
        need(not pending and r["results"] == expected)
    need(done == set(shown) == set(detectable))
    counts.update(shown=len(shown), miss=len(target) - len(shown))
    return counts


def summarize(data):
    need(data["sources"] == cap.sources() and data["browser"] == "153.0.8010.12")
    need([s["zone"] for s in data["stores"]] == ["UTC", "Asia/Seoul"])
    total = {k: Counter() for k in live.MODES}
    for i, s in enumerate(data["stores"]):
        truth = evidence(s)
        modes = list(total)[:: 1 if i == 0 else -1]
        need(
            [(r["step"], r["mode"]) for r in s["checks"]]
            == [(k, m) for k in STEPS for m in modes]
        )
        need(all(a["end"] <= b["begin"] for a, b in zip(s["checks"], s["checks"][1:])))
        for mode in modes:
            total[mode].update(audit(s, truth, mode))
    return {
        "scope": "Two isolated shops, synthetic KRW watches, Chromium DOM. No external messages.",
        "witnessCarts": 128,
        "primeCarts": 14,
        "orders": 0,
        "total": total,
    }


def frozen():
    raw = RAW.read_bytes()
    need(sha256(raw).hexdigest() == PIN)
    return json.loads(raw, object_pairs_hook=public.app.base.unique)


def check():
    r = summarize(frozen())
    need(r == json.loads(OUT.read_bytes()))
    return r


if __name__ == "__main__":
    print(json.dumps(check()["total"]))
