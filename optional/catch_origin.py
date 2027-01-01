"""Exercise native campaign assignment through both sides of the offline pilot."""

import hashlib
import json
import sys
import tempfile
from collections import Counter
from datetime import datetime, timedelta
from pathlib import Path

from tools import offerwatch_catch_bridge as buyer
from tools import offerwatch_catch_origin as seller

ROOT = Path(__file__).resolve().parents[1]
FILE = ROOT / "results/measured/catch-origin.json"
CHECK = buyer.check
CASES = ("number", "resume", "start", "end", "silent")
RULES = (
    "id",
    "start",
    "window",
    "resume",
    "review",
    "native",
    "prompted",
    "guided",
    "wrong",
    "manual",
    "calendar",
    "bad_plan",
)
LOADS = (0, 1, 5, 10, 20, 50, 100)


def packet(serial, count, number, start=9, end=18, running=True):
    p = seller.sample("first")
    p["serial"] = serial
    s = p["seller"]
    s["at"] = (
        datetime.fromisoformat("2026-05-02T12:00:00+09:00")
        + timedelta(seconds=serial * 10)
    ).isoformat()
    products = p["products"]
    base = products["products"][0]
    products["products"] = [dict(base, product_no=i) for i in range(1, count + 1)]
    s["items"] = [{"sku": f"P{i}", "product_no": i} for i in range(1, count + 1)]
    b = p["benefits"][0]["benefit"]
    b.update(
        benefit_no=number,
        use_benefit="T" if running else "F",
        benefit_start_date=f"2026-05-02T{start:02}:00:00+09:00",
        benefit_end_date=f"2026-05-02T{end:02}:00:00+09:00",
    )
    b["period_sale"]["product_list"] = list(range(1, count + 1))
    return p


def device(state, board, raw):
    now = board["at"] * 1000
    step = buyer.propose(state, raw, "json", now + 20)
    if step["status"] != "check":
        return step["status"]
    quote = {k: board[k] for k in ("store", "channel", "currency")}
    row = buyer.pick(board, state["sku"])
    quote.update({k: row[k] for k in ("sku", "episode", "price", "active", "end")})
    quote.update(fee=0, checked_ms=now + 100, stock=True)
    return buyer.checkout(state, step["ticket"], quote, now + 125)["status"]


def fixture(case):
    return packet(
        3 if case == "resume" else 2,
        1,
        4 if case == "number" else 3,
        10 if case == "start" else 9,
        19 if case == "end" else 18,
    )


def direct(p, rule, case, new):
    doc = seller.normalize(p)
    board = doc["board"]
    row = board["offers"][0]
    label = row["episode"]
    if rule in ("start", "window", "resume"):
        label += f".{row['start']}"
    if rule in ("window", "resume"):
        label += f".{row['end']}"
    if rule == "resume" and case == "resume":
        label += ".restart"
    if rule == "manual":
        label = "E2" if new else "E1"
    row["episode"] = label
    return buyer.validate(board)


def schedule(lines):
    return (
        ",".join(seller.HEADER)
        + "\n"
        + "".join(
            f"shop1,1,{k},{begin},{stop},{ref}\n" for k, begin, stop, ref in lines
        )
    ).encode()


def time_of(i):
    return (
        datetime.fromisoformat("2026-05-02T12:00:00+09:00") + timedelta(seconds=i * 10)
    ).isoformat()


def score(path, case, new, rule):
    initial = packet(1, 1, 3)
    last = fixture(case)
    mode = "review" if rule == "review" else "native"
    use_ledger = rule in ("native", "review", "prompted", "guided", "wrong")
    prior = (
        seller.transact(path, "open", initial, mode=mode)
        if use_ledger
        else direct(initial, rule, None, False)
    )
    from_table = rule in ("calendar", "bad_plan")
    if from_table:
        key = last["benefits"][0]["benefit"]["benefit_no"]
        change = time_of(last["serial"])
        csv = schedule(
            [
                (3, time_of(1), change, "A"),
                (key, change, time_of(4), "B" if new == (rule == "calendar") else "A"),
            ]
        )
        prior = seller.transact(path, "open", initial, mode="calendar", schedule=csv)
    device_state = buyer.enroll(prior, "P1", 100000)
    decisions = int(rule == "manual")
    if case == "resume":
        mid = packet(2, 1, 3, running=False)
        paused = (
            seller.transact(path, "publish", mid)
            if use_ledger
            else direct(mid, rule, None, False)
        )
        if from_table:
            paused = seller.transact(path, "publish", mid, schedule=csv)
        CHECK(device(device_state, paused, buyer.encode(paused)) == "quiet")
    reasons = []
    if use_ledger:
        plan = seller.transact(path, "review", last)
        g = plan["groups"][0]
        reasons = g["reasons"]
        action = "new" if new else "keep"
        if rule == "wrong":
            action = "keep" if new else "new"
        approval = None
        if rule != "native" and (
            reasons or (rule in ("guided", "wrong") and action != g["automatic"])
        ):
            decisions = 1
            approval = {
                "token": plan["token"],
                "decisions": {str(g["benefit_no"]): action},
            }
        try:
            current = seller.transact(path, "publish", last, approval)
        except seller.cafe.Invalid:
            CHECK(rule == "native" and reasons)
            return {"status": "held", "decisions": 0, "reasons": reasons}
        CHECK(seller.transact(path, "publish", last, approval) == current)
    elif from_table:
        current = seller.transact(path, "publish", last, schedule=csv)
    else:
        current = direct(last, rule, case, new)
    status = device(device_state, current, buyer.render(current, "json", "episode"))
    CHECK(status in ("local_card", "repeat"))
    CHECK(
        buyer.propose(
            device_state, buyer.encode(current), "json", current["at"] * 1000 + 200
        )["status"]
        == "repeat"
    )
    buyer.apply(device_state, "stop", {})
    CHECK(
        buyer.propose(
            device_state, buyer.encode(current), "json", current["at"] * 1000 + 300
        )["status"]
        == "withdrawn"
    )
    return {"status": status, "decisions": decisions, "reasons": reasons}


def pairs(root):
    outcomes = []
    totals = {}
    for rule in RULES:
        count = Counter()
        for case in CASES:
            for new in (False, True):
                row = score(root / f"{case}-{new}-{rule}.db", case, new, rule)
                outcomes.append(dict(row, case=case, new=new, rule=rule))
                shown = row["status"] == "local_card"
                count["holds"] += row["status"] == "held"
                count["decisions"] += row["decisions"]
                count["hits"] += shown and new
                count["misses"] += not shown and new
                count["duplicates"] += shown and not new
        totals[rule] = dict(count)
    return {"cases": outcomes, "totals": totals}


def volume(root, count, exceptions):
    path = root / f"{count}-{exceptions}.db"
    first = seller.transact(path, "open", packet(1, count, 3), mode="native")
    watchers = [buyer.enroll(first, r["sku"], 100000) for r in first["offers"]]
    ids = {first["offers"][0]["episode"]}
    by_start = {(3, 9)}
    number, start, answers, hits, raw_hits = 3, 9, 0, 0, 0
    for i in range(1, 101):
        if i * exceptions // 100 > (i - 1) * exceptions // 100:
            start = 19 - start
        else:
            number += 1
            raw_hits += count
        blob = packet(i + 1, count, number, start=start)
        by_start.add((number, start))
        plan = seller.transact(path, "review", blob)
        answer = None
        if plan["groups"][0]["reasons"]:
            answer = {"token": plan["token"], "decisions": {str(number): "new"}}
            answers += 1
        board = seller.transact(path, "publish", blob, answer)
        CHECK(seller.transact(path, "publish", blob, answer) == board)
        tokens = {r["episode"] for r in board["offers"]}
        CHECK(len(tokens) == 1 and ids.isdisjoint(tokens))
        ids.update(tokens)
        raw = buyer.render(board, "json", "episode")
        for st in watchers:
            hits += device(st, board, raw) == "local_card"
    CHECK(
        answers == exceptions
        and hits == 100 * count
        and raw_hits == count * (100 - exceptions)
    )
    return {
        "items": count,
        "renewals": 100,
        "exceptions": exceptions,
        "decisions": answers,
        "manual": 100,
        "native_number_hits": raw_hits,
        "number_start_hits": (len(by_start) - 1) * count,
        "cards": hits,
    }


def hidden(root):
    path = root / "calendar.db"
    csv = schedule([(3, time_of(i), time_of(i + 1), f"Plan{i}") for i in range(1, 102)])
    first = seller.transact(
        path, "open", packet(1, 1, 3), mode="calendar", schedule=csv
    )
    st = buyer.enroll(first, "P1", 100000)
    raw = direct(packet(1, 1, 3), "window", None, False)
    control = buyer.enroll(raw, "P1", 100000)
    count = Counter()
    for i in range(2, 102):
        blob = packet(i, 1, 3)
        board = seller.transact(path, "publish", blob, schedule=csv)
        other = direct(blob, "window", None, False)
        count["calendar"] += device(st, board, buyer.encode(board)) == "local_card"
        count["number_and_dates"] += (
            device(control, other, buyer.encode(other)) == "local_card"
        )
    return dict(count)


def measure():
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        result = pairs(root)
        result["hidden"] = hidden(root)
        result["batches"] = [volume(root, n, f) for n in (1, 10, 100) for f in LOADS]
    return result


def signature():
    return {
        f: hashlib.sha256((ROOT / f).read_bytes()).hexdigest()
        for f in (
            "tools/offerwatch_catch_bridge.py",
            "tools/offerwatch_catch_bridge_cli.py",
            "tools/offerwatch_catch_bridge_cafe.py",
            "tools/offerwatch_catch_origin.py",
            "research/catch-origin-plan.ko.md",
            "optional/catch_origin.py",
        )
    }


def main():
    CHECK(sys.argv[1:] in ([], ["--write"], ["--replay"]))
    if sys.argv[1:]:
        result = measure()
        result["sources"] = signature()
        if "--write" in sys.argv:
            FILE.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n")
        CHECK(result == json.loads(FILE.read_bytes()))
    result = json.loads(FILE.read_bytes())
    CHECK(result["sources"] == signature())
    with tempfile.TemporaryDirectory() as tmp:
        for key, value in pairs(Path(tmp)).items():
            CHECK(value == result[key])
        CHECK(
            hidden(Path(tmp))
            == result["hidden"]
            == {"calendar": 100, "number_and_dates": 0}
        )
    CHECK(len(result["batches"]) == 21)
    for b, (n, f) in zip(
        result["batches"], ((n, f) for n in (1, 10, 100) for f in LOADS), strict=True
    ):
        CHECK(
            b
            == {
                "items": n,
                "renewals": 100,
                "exceptions": f,
                "decisions": f,
                "manual": 100,
                "native_number_hits": n * (100 - f),
                "number_start_hits": n * min(100, 2 * (100 - f) + 1),
                "cards": n * 100,
            }
        )
    print(json.dumps(result["totals"]))
    print(sum(b["cards"] for b in result["batches"]), "simulated cards")


if __name__ == "__main__":
    main()
