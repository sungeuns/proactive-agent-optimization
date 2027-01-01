"""Cross-check the bounded publisher, fresh carts, private checks and actual screen times."""

import json
from hashlib import sha256

from . import catch_renew_firstagain as study
from . import catch_renew_firstagain_peaks_capture as cap

live = cap.live
need, peaks = live.need, live.peaks
OUT = study.OUT.with_name("catch-renew-firstagain-peaks.json")
RAW = study.RAW.with_name(OUT.name)
PIN = "804ff8832ed4313e20fb9442a35d3cffed727eba164745ac12f7eaac9dad6c25"


def audit(
    shop, policy, *, rules=peaks, bound=8, advance=peaks.publish, scenarios=live.CASES
):
    v = shop["versions"]
    need(
        shop["policy"] == policy
        and v["timezone"] == "UTC"
        and v["woocommerce"] == "11.4.1"
        and shop["orders"] == 0
    )
    full = []
    committed = []

    def keep(trail):
        nonlocal committed
        committed = advance(committed, trail[-1], policy)
        need(len(committed) <= bound)
        return committed

    cursor = 0
    total = {
        "eligible": 0,
        "shown": 0,
        "misfires": 0,
        "requests": 0,
        "cartBytes": 0,
        "extBytes": 0,
    }
    cases = {}
    for i, (run, (name, preface, hidden, final)) in enumerate(
        zip(shop["runs"], scenarios, strict=True)
    ):
        need(name == run["case"])
        for s, p in zip(run["preface"], preface, strict=True):
            cursor = study.publication(s, p, full, cursor, 120, keep)
        cursor = study.publication(run["initial"], live.LOW, full, cursor, 120, keep)
        prev = full[-1]
        study.cart(
            run["enroll"],
            live.LOW,
            run["initial"]["doc"],
            cursor,
            run["missed"][0]["begin"],
            not i,
        )
        if policy == "recent":
            cursor = study.call(
                run["register"], cursor, {"action": "registered", "seq": prev[0]}
            )
        for s, p in zip(run["missed"], hidden, strict=True):
            cursor = study.publication(s, p, full, cursor, 120, keep)
        cursor = study.publication(run["final"], final, full, cursor, 3, keep)
        latest = full[-1]
        need(cursor <= run["begin"] <= run["end"] < latest[4] * 1000 <= run["closing"])
        qty = study.cart(
            run["return"], final, run["final"]["doc"], run["begin"], run["end"]
        )
        cart = live.reader.terms(run["return"], run["end"])
        watch = run["watch"]
        need(
            watch
            == {
                "shop": "trial",
                "sku": "INBOX-0",
                "limit": 100000,
                "enabled": True,
                "until": watch["until"],
            }
        )
        check = run["client"]
        if policy == "recent":
            verdict = live.app.evaluate(watch, prev, cart, check["start"])
        else:
            cart["extensions"] = {rules.EXT: run["return"][6]}
            verdict = rules.review(watch, prev, cart, check["start"])
        cursor = study.call(check, run["end"], verdict)
        actual = max(map(sum, hidden)) > watch["limit"] >= qty
        active = verdict["action"] == "candidate"
        need(active == ("screen" in run))
        total["eligible"] += int(actual)
        total["requests"] += 1
        total["cartBytes"] += run["return"][4]
        total["extBytes"] += len(
            json.dumps(run["return"][6], separators=(",", ":")).encode()
        )
        row = cases[name] = {
            "eligible": actual,
            "active": active,
            "kept": [
                [r[0] - prev[0], r[2] + r[3] if len(r) == 5 else r[1]]
                for r in committed
            ],
        }
        if active:
            t = study.draw(run["screen"], policy, qty, cursor, verdict["before_ms"])
            row["margin"] = latest[4] * 1000 - t
            need(row["margin"] > 0)
            total["shown" if actual else "misfires"] += 1
        cursor = study.publication(
            run["closed"], (99000, 5000), full, run["closing"], 120, keep
        )
    total["publications"] = len(full)
    return total, cases


def summarize(data):
    need(data["sources"] == cap.sources())
    total = {}
    cases = {}
    for shop, policy in zip(data["stores"], live.POLICIES, strict=True):
        total[policy], cases[policy] = audit(shop, policy)
    return {"pin": PIN, "total": total, "cases": cases, "browser": data["browser"]}


def frozen():
    raw = RAW.read_bytes()
    need(sha256(raw).hexdigest() == PIN)
    return json.loads(raw, object_pairs_hook=live.app.unique)


def check():
    result = summarize(frozen())
    need(result == json.loads(OUT.read_bytes()))
    return result


if __name__ == "__main__":
    print(json.dumps(check()["total"]))
