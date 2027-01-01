"""Verify seller publication, web reads, every cart call and every painted total."""

import json
from collections import Counter
from hashlib import sha256

from . import catch_renew_firstplan_capture as cap

a = cap.live.a
need = a.need
ROOT = cap.ROOT
OUT = ROOT / "results/catch-renew-firstplan.json"
RAW = OUT.parent / "measured" / OUT.name
PIN = "8299fc1011b91492dbc75f8a3bd4d1ebb0bdc2dd993894786eecd6ae770652ac"


def verify_cart(cart, slot, policy, kind, after, before):
    i, at, end, codes, size, lines = cart
    need(i == slot and after <= at <= end <= before and size > 0)
    need(codes == ([200] if kind == "return" else [200, 200, 201]))
    price = a.PRICES[slot]
    minimum, cost = policy
    fee = cost if price < minimum else 0
    need(lines == [[price, 0, fee, price + fee, []]])
    return price + fee


def reads(row):
    start, edge, end = row["start"], row["edge"], row["end"]
    announced, actual = a.CASES[row["case"]]
    src = row["reads"]
    need(list(src) == list(a.PUBLIC) and len(row["requests"]) == len(src))
    documents = {}
    for mode, (name, at) in zip(a.PUBLIC, row["requests"], strict=True):
        packet = src[mode]
        kind = a.PUBLIC[mode]
        expected = (
            ("now" if mode == "origin" else "old" if mode == "old" else "plan")
            + "."
            + kind
        )
        need(
            name == expected == packet["name"]
            and packet["start"] <= at <= packet["end"]
        )
        if mode == "origin":
            need(packet["start"] >= row["changed"])
            plan = a.after(edge, end, actual)
        else:
            need(start * 1000 <= packet["start"] and packet["end"] < edge * 1000)
            plan = a.document(start, edge, end, None if mode == "old" else announced)
        body = packet["body"]
        need(
            body == a.calendar.render(plan, kind)
            and packet["bytes"] == len(body.encode())
        )
        need(packet["sha"] == sha256(body.encode()).hexdigest())
        documents[mode] = a.calendar.read(body, kind)
        need(documents[mode] == plan)
    need(documents["html"] == documents["json"] == documents["fill"])
    return documents


def validate(row, reverse, initial):
    case = row["case"]
    actual = a.CASES[case][1]
    start, edge, end = row["start"], row["edge"], row["end"]
    need(edge == start + 2 and end == edge + a.SECONDS)
    need(edge * 1000 <= row["changed"] <= row["done"] < end * 1000)
    base = row["base"]
    need(base["at"] <= start)
    for key, pair in (
        ("base", a.BASE),
        ("actual", actual),
        ("check", actual),
        ("restored", a.BASE),
    ):
        info = row[key]
        need(
            info["prices"] == a.PRICES
            and info["end"] > end
            and info["terms"][:2] == list(pair)
        )
        need(info["sha256"] == base["sha256"] and info["modified"] == base["modified"])
    need(
        edge <= row["actual"]["at"] <= row["check"]["at"] < end <= row["restored"]["at"]
    )
    pages = reads(row)
    need(len(row["old"]) == len(row["truth"]) == len(a.PRICES))
    private = a.watches(row["old"])
    eligible = {}
    for i, w in enumerate(private):
        old = verify_cart(
            row["old"][i], i, a.BASE, "prime" if initial else "return", 0, base["at"]
        )
        new = verify_cart(row["truth"][i], i, actual, "fresh", edge, row["check"]["at"])
        need(w["prior"] == old > w["limit"])
        if new <= w["limit"]:
            eligible[i] = new
    need(len(eligible) == (0 if case == "cancel" else 3))
    modes = a.MODES[::-1] if reverse else a.MODES
    need(list(row["runs"]) == list(modes))
    last = row["reads"]["origin"]["end"]
    counts = {}
    leads = []
    for mode in modes:
        run = row["runs"][mode]
        at = run["at"]
        need(last <= at <= run["finish"] <= row["done"])
        prior = []
        target = []
        for i in range(4 - int(mode in a.PUBLIC)):
            order = a.rank(mode, pages.get(mode), at // 1000, private, reverse, prior)
            if i >= len(order):
                break
            slot = order[i]
            cart = run["carts"][i]
            total = verify_cart(
                cart, slot, actual, "return", at // 1000, run["finish"] // 1000
            )
            need(
                total == row["truth"][slot][-1][0][3]
                and slot not in [r[0] for r in prior]
            )
            prior.append(cart)
            if slot in eligible:
                target.append(slot)
        screen = run["screen"]
        need(run["carts"] == prior and len(screen) == len(target))
        last = run["finish"]
        for n, (slot, draw) in enumerate(zip(target, screen, strict=True), 1):
            need(draw["nodes"] == n and not draw["reused"] and draw["key"] == str(slot))
            need(draw["text"] == f"{mode} · INBOX-{slot} · {eligible[slot]:,}원")
            need(last <= draw["append"] <= draw["shown"] <= row["done"])
            last = draw["shown"]
            leads.append(end * 1000 - last)
        counts[mode] = Counter(
            opportunities=len(eligible),
            shown=len(screen),
            cart=len(prior),
            bytes=sum(x[4] for x in prior) + row["reads"].get(mode, {}).get("bytes", 0),
            requests=len(prior) + int(mode in a.PUBLIC),
        )
    need(
        last // 1000 <= row["truth"][0][1]
        and counts["html"]["shown"] == counts["json"]["shown"]
    )
    return counts, leads


def summarize(raw):
    need(cap.sources() == raw["sources"] and len(raw["stores"]) == 2)
    by = {k: {mode: Counter() for mode in a.MODES} for k in a.CASES}
    totals = {mode: Counter() for mode in a.MODES}
    expected = {mode: Counter() for mode in a.MODES}
    leads = []
    delays = []
    for i, (shop, zone) in enumerate(zip(raw["stores"], a.ZONES, strict=True)):
        v = shop["versions"]
        need(
            v["timezone"] == zone
            and v["wordpress"] == "7.2"
            and v["woocommerce"] == "11.4.1"
        )
        need(shop["orders"] == 0 and len(set(shop["seed"]["ids"])) == 10)
        cases = list(a.CASES)
        if i:
            cases.reverse()
        need([r["case"] for r in shop["trials"]] == cases)
        for j, row in enumerate(shop["trials"]):
            counts, margin = validate(row, bool(i), j == 0)
            for mode, c in counts.items():
                by[row["case"]][mode].update(c)
                totals[mode].update(c)
                if row["case"] in ("free", "fee", "both"):
                    expected[mode].update(c)
            leads.extend(margin)
            delays.append(row["changed"] - 1000 * row["edge"])
    return {
        "input": PIN,
        "browser": raw["browser"],
        "minimumLeadMs": min(leads),
        "storeDelayMs": [min(delays), max(delays)],
        "total": totals,
        "asPlanned": expected,
        "byCase": by,
    }


def replay():
    raw = RAW.read_bytes()
    need(sha256(raw).hexdigest() == PIN)
    return summarize(json.loads(raw, object_pairs_hook=a.calendar.terms.unique))


def check():
    stats = replay()
    need(stats == json.loads(OUT.read_bytes()))
    return stats


if __name__ == "__main__":
    print(json.dumps(check()["total"]))
