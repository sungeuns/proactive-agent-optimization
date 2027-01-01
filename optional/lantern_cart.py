"""Verify fixed WooCommerce cart outcomes or rerun in disposable offline stores."""

import argparse
import json
from collections import Counter

from . import lantern_cart_detach as detach
from . import lantern_cart_run as experiment
from . import lantern_cart_transfer as transfer
from .lantern_cart_run import EVENTS, MODES, TARGET, UCP, lab, require
from .lantern_discovery import ROOT, read, sha

first = detach.first
PINS = {
    "transfer": "7f85897092c68535bd7cf9145c82769290e353f82836032f7904be56573a88b7",
    "cart": "56ee7a56c9ba5e91479bc16aa6b9e52c4755bbd39be5afe8de6d735d55c556e7",
    "session": "10184511403bfe4239ced308c82427ea7fc6a9e067cce871952efc0121b0a146",
    "detach": "95be988a5a0ff54c2f65b378808592772cdc1dd8560978ee7458df13db6bcfb1",
}
COST = ("sessions", "keys", "wire", "us", "calls", "cpu")


def sources(which):
    files = [
        "tools/lantern_cart.py",
        "optional/lantern_cart_http.py",
        "optional/lantern_cart_run.py",
        "optional/lantern_cart.php",
        "optional/lantern_panel.py",
        "optional/native_display.py",
        "research/lantern-cart-plan.ko.md",
        *[
            "optional/woo/" + f
            for f in (
                "runtime.py",
                "turns_batch.py",
                "turns_batch.php",
                "quote_http.py",
                "quote_ucp.py",
                "rest.php",
                "bootstrap.php",
                "fixture.php",
                "zones.php",
            )
        ],
    ]
    if which != "cart":
        files += [first.PLAN, "optional/lantern_cart_session.py"]
    if which in ("detach", "transfer"):
        files += [detach.PLAN, "optional/lantern_cart_detach.py"]
    if which == "transfer":
        files += [transfer.PLAN, "optional/lantern_cart_transfer.py"]
    return {p: sha(p) for p in files}


def reference(event, zone):
    stock = event == "stock"
    denied = event in ("hold", "spent", "expire", "minimum")
    free = (zone == "KR") == (event in ("steady", "hold", "release", "home"))
    fee = 0 if free else 15000
    ready = not (stock or denied)
    return {
        "status": "unavailable" if stock else "coupon_rejected" if denied else "ready",
        "total": TARGET + fee + int(event == "rise") if ready else None,
        "discount": 10000 if ready else None,
        "shipping": fee if ready else None,
    }


def version(store, count):
    require(
        store["versions"]["wordpress"] == "7.2"
        and store["versions"]["woocommerce"] == "11.4.1",
        "Wrong store",
    )
    require(
        store["orders"] == 0 and store["requests"] == count,
        "Unexpected requests or orders",
    )


def meter(b, *, calls=1, replay=False, keys=0, sessions=0):
    require(
        set(b) == {*COST, "http", "replayed"}
        and all(type(b[k]) is int and b[k] >= 0 for k in COST),
        "Invalid cost record",
    )
    require(
        b["calls"] == calls
        and b["http"] == (207 if calls > 1 else 200)
        and b["keys"] == keys
        and b["replayed"] is replay
        and b["sessions"] == sessions
        and min(b[k] for k in ("us", "wire", "cpu")) > 0,
        "HTTP metrics",
    )


def billed(a, bills):
    a["requests"] += len(bills)
    for b in bills:
        for k in COST:
            a[k] += b[k]


def offer(event, mode, obs):
    stock = event == "stock"
    denied = event in ("hold", "spent", "expire", "minimum")
    failed = stock and mode == "post"
    replay = mode == "retry"
    money = 104200 + int(event == "rise" and not replay)
    discount = (
        10000
        if replay
        or (mode == "get" and event == "steady")
        or (mode in ("post", "put") and not (denied or failed))
        else 0
    )
    fee = (
        15000
        if discount and not replay and event not in ("steady", "release", "home")
        else None
    )
    ok = bool(discount) and (replay or not stock)
    warnings = []
    if not replay:
        if stock:
            warnings = ["out_of_stock"]
        elif denied and (mode != "get" or event == "hold"):
            warnings = [
                {
                    "hold": "discount_code_user_not_logged_in",
                    "spent": "discount_code_user_not_logged_in",
                    "expire": "discount_code_expired",
                }.get(event, "discount_code_invalid")
                if mode == "post"
                else "discount_code_invalid"
            ]
    expected = {
        "status": "error" if failed else "success",
        "warnings": warnings,
        "echo": not failed and (mode != "get" or event == "steady"),
        "applied": discount,
        "subtotal": None if failed else money,
        "shipping": fee,
        "total": None if failed else money - discount + (fee or 0),
        "proceed": ok and not replay and money - discount <= TARGET,
        "display": ok and money - discount + (fee or 0) <= TARGET,
    }
    require(obs == expected | {"meter": obs["meter"]}, "UCP evidence changed")
    meter(
        obs["meter"],
        replay=replay,
        keys=int(mode in ("put", "post") and not failed),
        sessions=int(mode == "post" and not failed),
    )


def steps(truth):
    return {
        "ready": [200, 201, 200],
        "unavailable": [200, 400, 200],
        "coupon_rejected": [200, 201, 400],
    }[truth["status"]]


def check_panels(stores):
    require(len(stores) == 2, "Need both repetitions")
    summary = {m: Counter() for m in MODES}
    for store in stores:
        version(store, 123)
        require(set(store["warm"]) == set(UCP[:3]), "Cold start controls")
        for b in store["warm"].values():
            meter(b, keys=1, sessions=1)
        for event, row in zip(EVENTS, store["rows"], strict=True):
            offers = row["offers"]
            require(
                row["event"] == event
                and set(row["zones"]) == set(lab.ZONES)
                and set(offers) == set(UCP),
                "Changed trial",
            )
            for m, obs in offers.items():
                offer(event, m, obs)
            for zone, r in row["zones"].items():
                truth = reference(event, zone)
                due = truth["total"] == TARGET
                require(
                    r["reference"] == truth
                    and r["status"] == steps(truth)
                    and r["quote"] == truth["total"]
                    and r["accepted"] == (TARGET if due else None),
                    "Unmatched independent guest",
                )
                start, finish = r["meters"]
                meter(start)
                meter(finish, calls=4, sessions=1)
                require(set(r["visible"]) == set(MODES), "Incomplete panels")
                for m, ms in r["visible"].items():
                    selected = (
                        offers[m]["display"]
                        if m in UCP
                        else due and (m == "fresh" or offers["put"]["proceed"])
                    )
                    require(
                        type(ms) is int and (ms >= 500 if selected else ms == 0),
                        "Wrong display",
                    )
                    summary[m]["hit" if due else "wrong"] += int(selected)
                    summary[m]["miss"] += int(due and not selected)
                    # Hypothetical cost per independent location, excluding warmup.
                    if m != "fresh":
                        billed(
                            summary[m], [offers["put" if m == "filter" else m]["meter"]]
                        )
                    if m == "fresh" or (m == "filter" and offers["put"]["proceed"]):
                        billed(summary[m], r["meters"])
    return summary


def check_session(store, second):
    version(store, 722)
    stats = {m: Counter() for m in ("new", "one")}
    cases = [(e, z) for e in EVENTS for z in lab.ZONES]
    for (event, zone), trial in zip(cases, store["trials"], strict=True):
        truth = reference(event, zone)
        amount = truth["total"]
        require(
            trial["event"] == event
            and trial["country"] == zone
            and trial["reference"] == amount
            and len(trial["rows"]) == 8,
            "Lost pair",
        )
        for j, pair in enumerate(trial["rows"]):
            require(pair.keys() == stats.keys(), "Missing comparison")
            for mode, r in pair.items():
                cached = mode == "one"
                init = not cached or (event == "steady" and j == 0)
                status = r["status"]
                bills = r["meters"]
                require(len(bills) == 1 + int(init), "Missing HTTP call")
                if init:
                    meter(bills[0])
                meter(bills[-1], calls=len(status) + 1, sessions=int(init))
                expected = steps(truth)
                if cached:
                    line = not init and not (
                        event == "stock" and j > 0 or event == "back" and j == 0
                    )
                    expected = ([200] if line else []) + expected
                    if second:
                        expected += [
                            400 if truth["status"] == "coupon_rejected" else 200
                        ]
                    elif not r["empty"]:
                        expected[-1] = 400
                require(status == expected, "Unexpected batch response")
                require(
                    type(r["empty"]) is bool
                    and (r["empty"] or (cached and not second)),
                    "Unexpected residual coupon",
                )
                quote = r["total"]
                require(quote == (amount if r["empty"] else None), "Bad quote")
                a = stats[mode]
                billed(a, bills)
                a["remaining"] += int(not r["empty"])
                a["matches"] += int(amount == quote)
                a["miss"] += int(amount == TARGET and quote != TARGET)
                a["hit"] += int(quote == amount == TARGET)
                a["wrong"] += int(quote == TARGET and amount != TARGET)
                a["suberrors"] += sum(x >= 400 for x in status)
    return stats


def check_transfer(store):
    version(store, 602)
    stats = {m: Counter() for m in ("new", "one")}
    lineup = [
        (i, z) for i in range(100) for z in (("JP", "KR") if i % 2 else ("KR", "JP"))
    ]
    for (i, z), r in zip(lineup, store["trials"], strict=True):
        price = 104150 + (37 * i) % 100
        expected_order = "new" if (z == "KR") == (i % 2 == 0) else "one"
        require(
            (r["step"], r["zone"], r["price"], r["first"])
            == (i, z, price, expected_order),
            "Different price or order",
        )
        require(
            r["event"] == transfer.CHANGES.get(i % 25, "steady")
            and r["runs"].keys() == stats.keys(),
            "Wrong event",
        )
        unavailable = i % 25 == 20
        denied = i % 25 in (3, 9, 14)
        fee = 0 if (z == "KR") == (i % 20 < 10) else 15000
        truth = None if unavailable or denied else price - 10000 + fee
        due = truth is not None and truth <= TARGET
        for k, a in stats.items():
            rec = r["runs"][k]
            init = i == 0 or k == "new"
            codes = [200, 400 if unavailable else 201, 400 if denied else 200]
            if k == "one":
                codes.append(400 if denied else 200)
                if not init and i % 25 != 21:
                    codes.insert(0, 200)
            require(
                rec["status"] == codes and rec["empty"] is True, "Unexpected subrequest"
            )
            bills = rec["meters"]
            require(len(bills) == 1 + int(init), "Unexpected call count")
            if init:
                meter(bills[0])
            meter(bills[-1], calls=1 + len(codes), sessions=int(init))
            billed(a, bills)
            t = rec["total"]
            require(t is None or type(t) is int, "Unexpected amount")
            hit = t is not None and t <= TARGET
            a["suberrors"] += sum(s >= 400 for s in codes)
            a["matches"] += int(truth == t)
            a["hit"] += int(due and truth == t)
            a["wrong"] += int(hit and t != truth)
            a["miss"] += int(due and not hit)
    require(all(v["matches"] == 200 for v in stats.values()), "Mismatch on new prices")
    return stats


def check(which, doc):
    require(doc["sources"] == sources(which), "Changed experiment inputs")
    if which == "cart":
        return check_panels(doc["stores"])
    if which == "transfer":
        return check_transfer(doc["measurement"])
    return check_session(doc["measurement"], which == "detach")


def load(which):
    name = "lantern-cart" + ("" if which == "cart" else "-" + which) + ".json"
    path = ROOT / "results/measured" / name
    require(sha(path) == PINS[which], "Unrecognized report")
    data = read(path)
    require(lab.canonical(data) == path.read_bytes(), "Noncanonical JSON")
    return data


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--rerun", choices=tuple(PINS))
    args = p.parse_args()
    for k, module in {
        "cart": experiment,
        "session": first,
        "detach": detach,
        "transfer": transfer,
    }.items():
        if args.rerun and k != args.rerun:
            continue
        if args.rerun:
            report = {
                "sources": sources(k),
                "stores" if k == "cart" else "measurement": module.run(),
            }
        else:
            report = load(k)
        print(k, json.dumps(check(k, report), sort_keys=True))


if __name__ == "__main__":
    main()
