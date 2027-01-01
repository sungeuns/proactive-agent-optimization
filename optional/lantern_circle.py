"""Independently replay grants, cart amounts and display evidence."""

from . import lantern_circle_run as exp
from . import lantern_wave as w
from .lantern_wave import base, exact, fields, number, ordered, require, scale, v

NAME = "results/measured/lantern-circle.json"
PIN = "db8e6c123da9cbd85ce6a4044acc58fa531fbe53fd04ce5230107f2d22cfcc90"
POLICIES = ("all", "change", "band", "local", "exact")
MODES = tuple(fmt + "_" + policy for policy in POLICIES for fmt in ("html", "json"))
SCHEDULE = {
    "direct": "F",
    "same": "CCF",
    "scope": "DCF",
    "near": "NF",
    "both": "DNF",
    "none": "CDN",
    "revoke": "NF",
    "repeat": "FF",
}
RULES = {
    "C": (w.CATALOG, 2),
    "D": (tuple(range(51, 70)), 2),
    "N": (tuple(i for i in w.CATALOG if i != 52), 0),
    "F": (w.CATALOG, 0),
}


def load():
    return w.evidence(NAME, PIN)


def eligible(policy, mark, prior, prices, left):
    floor = {"C": 302700, "D": 302700, "N": 297800, "F": 297700}[mark]
    selected = []
    visits = 0
    for slot, price in prices.items():
        if left[slot] <= 0:
            continue
        if policy == "change" and mark == prior:
            continue
        if policy in ("band", "local", "exact"):
            if price >= 302700:
                continue
            if policy == "exact" and price < floor:
                continue
            if price // 1000 < floor // 1000:
                continue
        visits += 1
        if policy == "local" and price < floor:
            continue
        selected.append(slot)
        left[slot] -= 1
    return visits, sorted(selected)


def verify_arm(rec, key, pages, offer, last, slots, visits, best, winner, init, score):
    fmt = key.split("_")[0]
    page = pages[1 if fmt == "html" else 2]
    fields(
        rec,
        "start calls read candidate count price at finish"
        + (" fresh cart" if winner else ""),
    )
    finish = ordered(rec, last)
    last = base.read(rec["read"], page, fmt, offer, rec["start"])
    score["http"] += 1
    score["setup_ms" if init else "return_ms"] += finish - rec["start"]
    score["wire"] += rec["read"]["wire"]
    exact(rec["count"], visits)
    exact(rec["price"], best)
    exact(rec["candidate"], w.outcome(offer) if winner else None)
    require(last <= number(rec["at"]) <= finish, "Wrong observation")
    last = rec["at"]
    calls = rec["calls"]
    exact([call[0] for call in calls], slots)
    if not init:
        score["visits"] += visits
        score["wakes"] += len(calls)
        score["processing_ms"] += finish - rec["at"]
    for slot, status, reads, checks in calls:
        ready = slot == winner
        exact(
            [status, reads],
            ["ready", 2] if ready else ["enrolled" if init else "unchanged", 1],
        )
        times = [number(t) for t in checks]
        require(
            len(times) == (10 if ready else 4)
            and times == sorted(times)
            and last <= times[0] <= times[-1] <= finish
            and times[1] - rec["read"]["start"] <= 5000
            and times[-1] - times[0] <= 5000,
            "Bad authorization clock",
        )
        if ready:
            stop, net = scale.invoice(rec["cart"], offer, w.PAIR, times[4])
            exact(net, 297700)
            require(stop <= times[5], "Late cart")
            stop = base.read(rec["fresh"], page, fmt, offer, times[6])
            require(stop <= times[7], "Late public check")
            score["http"] += 3
            score["wire"] += rec["cart"]["wire"] + rec["fresh"]["wire"]
        last = times[-1]
    return finish


def trial(row, i, kind, pages, items, last, coupons):
    fields(row, "kind before start rounds drop")
    exact(row["kind"], kind)
    before = row["before"]
    last = w.created(before, items, last, coupons)
    require(last <= number(row["start"]), "Registration")
    last = row["start"]
    target = (37 * i + 19) % 100
    winner = f"w{target:02}"
    limits = [297700] + 9 * [302700] + 30 * [297699] + 60 * [296000]
    prices = {f"w{j:02}": limits[(j - target) % 100] for j in range(100)}
    left = {
        key: dict.fromkeys(prices, 3 if key.endswith("_all") else 1) for key in MODES
    }
    scores = {
        key: dict.fromkeys(
            (
                "wakes",
                "visits",
                "shown",
                "http",
                "wire",
                "setup_ms",
                "return_ms",
                "processing_ms",
                "visible_ms",
            ),
            0,
        )
        for key in MODES
    }
    prior = None
    probes = screens = 0
    for step, (mark, entry) in enumerate(
        zip("C" + SCHEDULE[kind], row["rounds"], strict=True)
    ):
        fields(entry, "edit probe arms lanes closed finish")
        if not step:
            exact(entry["edit"], None)
            offer = before
        else:
            offer = entry["edit"]
            last = base.coupon(offer, items, RULES[mark], last, original=before)
        allowed, cap = RULES[mark]
        amount, pair = min(
            (base.amount((a, b), cap)[1], (a, b))
            for a in allowed
            for b in allowed
            if a != b
        )
        last, net = scale.invoice(entry["probe"], offer, pair, last)
        probes += 1
        exact(net, amount)
        fields(entry["arms"], " ".join(MODES))
        for key in MODES[i:] + MODES[:i]:
            state = left[key]
            if step == 2 and kind == "revoke":
                state[winner] = 0
            policy = key.split("_")[1]
            visits, slots = (
                eligible(policy, mark, prior, prices, state)
                if step
                else (0, sorted(prices))
            )
            who = winner if amount == 297700 and winner in slots else None
            if who:
                state[winner] = 0
            last = verify_arm(
                entry["arms"][key],
                key,
                pages,
                offer,
                last,
                slots,
                visits,
                amount,
                who,
                not step,
                scores[key],
            )
        until = offer["end"] * 1000
        if any(a["candidate"] for a in entry["arms"].values()):
            fields(entry["lanes"], " ".join(MODES))
            closed = number(entry["closed"])
            require(last <= closed < until, "Bad screen timing")
            for key in MODES:
                out = entry["arms"][key]["candidate"]
                lane = entry["lanes"][key]
                report = v.display(lane, last, until, closed, out, True)
                if out:
                    require(
                        report["success"]
                        and not report["different"]
                        and not scores[key]["shown"],
                        "Wrong or repeated screen",
                    )
                    last = lane["send"]
                    screens += 1
                    scores[key].update(shown=1, visible_ms=report["ms"])
            last = closed
        else:
            exact([entry["lanes"], entry["closed"]], [None, None])
        require(last <= number(entry["finish"]) < until, "Expired or reversed")
        last = entry["finish"]
        prior = mark
    last = scale.control(row["drop"], "drop", last)
    require(last < before["end"] * 1000, "Expired experiment")
    return last, scores, probes, screens


def check(doc):
    try:
        pages, items, last = w.setup(doc, "circle", exp.sources())
        exact(SCHEDULE, exp.CASES)
        exact(MODES, exp.MODES)
        count = 3
        guests = 0
        coupons = set()
        data = {}
        for i, (kind, row) in enumerate(zip(SCHEDULE, doc["rows"], strict=True)):
            last, scores, probes, screens = trial(
                row, i, kind, pages, items, last, coupons
            )
            count += 2 * probes + sum(r["http"] for r in scores.values())
            guests += probes + screens
            data[kind] = scores
        exact(doc["requests"], count)
        exact(doc["guests"], guests)
        return data
    except (
        KeyError,
        TypeError,
        ValueError,
        AttributeError,
        IndexError,
        OverflowError,
    ) as err:
        raise RuntimeError("Invalid Circle study") from err


def summary(data):
    return {
        key: {
            field: sum(row[key][field] for row in data.values())
            for field in (
                "shown",
                "wakes",
                "visits",
                "http",
                "wire",
                "setup_ms",
                "return_ms",
                "processing_ms",
            )
        }
        for key in MODES
    }


if __name__ == "__main__":
    doc = load()
    for k, value in summary(check(doc)).items():
        print(k, value)
    print({k: doc[k] for k in ("requests", "guests", "orders")})
