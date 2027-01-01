"""One scope, two cart routes and counterbalanced descriptions. No external store."""

import json

from . import catch_renew_finishline as first

need, sha, ROOT = first.need, first.sha, first.ROOT
PATH = ROOT / "results/measured/catch-renew-honour.json"
METHODS = (
    "now-html",
    "now-json",
    "past-html",
    "past-json",
    "cap-html",
    "cap-json",
    "linked",
    "last",
)
SCENES = ("stable", "one", "full", "lower", "fee", "stock", "revoke")
REG = ("new", "back")
ROUTE = ("base", "cap")
QUERY = {"shop": "Lab", "sku": "OA", "zone": "04524", "revision": 3, "quantity": 1}


def prices(name):
    return {
        "price": {"one": 96001, "full": 97000, "lower": 95500}.get(name, 96000),
        "shipping": 4000,
        "fee": int(name == "fee"),
        "stock": 0 if name == "stock" else 2,
    }


def documents(trial):
    _, past, current = trial["history"]
    terms = trial["terms"]
    start, end = terms["start"], terms["end"]
    head = ["OfferWatch1", "Lab", "04524", 3, start, end]
    before = ["P", "OA", 2, past["finished"], 97000, 4000, 1, past["finished"] + 25000]
    now = ["P", "OA", 3, start, 96000, 4000, 1, end]
    check = ["Q", "OA", 201, current["bill"]["total"], current["finished"]]
    extra = ["C", "OA", 1, 96000, 4000, 1000, start, end]
    out = []
    for table in (
        [head, now, check],
        [head, before, now, check],
        [head, before, now, check, extra],
    ):
        html = (
            "<table>"
            + "".join(
                "<tr>" + "".join(f"<td>{x}</td>" for x in row) + "</tr>"
                for row in table
            )
            + "</table>"
        )
        out.extend([html, json.dumps(table, separators=(",", ":"))])
    return out, QUERY | {"terms": extra}


def inputs(trial):
    first_bill, past, _ = trial["history"]
    anchor = first_bill["finished"]
    old = past["finished"]
    x = trial["terms"]
    base = (
        first.HEADER
        + "\nLab,OA,04524,1,"
        + str(anchor)
        + ","
        + str(first_bill["price"])
        + ",4000,1,"
        + str(anchor + 25000)
        + "\n"
    )
    mid = f"Lab,OA,04524,2,{old},97000,4000,1,{old + 25000}\n"
    new = f"Lab,OA,04524,3,{x['start']},96000,4000,1,{x['end']}\n"
    header = first.HEADER + "\n"
    return base, header + new, header + mid + new


def receipt(cart):
    return QUERY | {
        "route": cart["arm"],
        "currency": "KRW",
        "status": cart["status"],
        "total": (cart["bill"] or {}).get("total", 0),
        "checked": cart["finished"],
    }


def answer(cart, route, state, previous, end):
    need(previous <= cart["started"] <= cart["finished"] < end)
    need(
        cart["sku"] == "OA"
        and cart["zone"] == "04524"
        and cart["qty"] == 1
        and cart["arm"] == route
        and cart["coupon"] is None
    )
    need(all(cart[k] == state[k] for k in ("price", "fee", "stock", "shipping")))
    status = 201 if state["stock"] else 400
    mark = cart["started"]
    for (op, b, e, code), (resource, result) in zip(
        cart["events"],
        [("", 200), ("/update-customer", 200), ("/add-item", status)],
        strict=True,
    ):
        need(op == resource and code == result and mark <= b <= e <= cart["finished"])
        mark = e
    need(cart["status"] == status)
    applied = (
        route == "cap"
        and 96000 < state["price"] <= 97000
        and state["fee"] == 0
        and state["shipping"] == 4000
    )
    if route == "cap" and status == 201:
        need(len(cart["checks"]) > 0)
        for when, flag in cart["checks"]:
            need(cart["started"] <= when <= cart["finished"] and flag is applied)
    else:
        need(cart["checks"] == [])
    if status == 400:
        need(
            cart["bill"] is None
            and cart["error"] == "woocommerce_rest_product_out_of_stock"
        )
        return None
    unit = 96000 if applied else state["price"]
    total = unit + state["shipping"] + state["fee"]
    need(
        cart["bill"]
        == {
            "items": unit,
            "discount": 0,
            "shipping": 4000,
            "fees": state["fee"],
            "tax": 0,
            "total": total,
        }
    )
    need(cart["error"] is None)
    return total


def setup(t, rep, previous):
    page = t["page"]
    start = page["start"]
    s, end = t["terms"]["start"], t["terms"]["end"]
    need(end == (s // 1000 + 5) * 1000)
    x = t["reg"] == "new"
    for i, (record, cart, v) in enumerate(
        zip(
            t["setup"], t["history"], (97000 if x else 96000, 97000, 96000), strict=True
        )
    ):
        state = prices("stable") | {"price": v}
        need(state | {"at": record["at"]} == record and previous <= record["at"])
        if i == 2:
            need(record["at"] <= s <= cart["started"])
        answer(cart, "base", state, record["at"], start)
        previous = cart["finished"]
    answer(t["initial"], "cap", prices("stable"), previous, start)
    need(page["end"] >= 2255 and page["blank"] is True and start + page["end"] < end)
    docs, _ = documents(t)
    need(len(t["wire"]) == 6)
    for i, h in enumerate(sorted(t["wire"], key=lambda v: v["index"])):
        need(h["index"] == i and h["tls"] == "TLSv1.3")
        need(h["sha"] == sha(docs[i].encode()) and h["bytes"] == len(docs[i]))
        need(
            start <= h["begin"] <= h["end"] - 147
            and h["end"] <= start + page["received"] + 2
        )
    need(
        start + page["received"]
        <= t["inspect"] + 2
        <= t["ready"] + 2
        <= t["changing"] + 2
    )
    c = {
        "status": "check",
        "items": [{"sku": "OA", "revision": 3, "total": 100000, "until": end}],
    }
    need(t["checks"] == [c if x else {"status": "empty", "items": []}, c])
    step = (REG.index(t["reg"]) * 7 + SCENES.index(t["name"]) + 4 * rep) % 8
    expected = list(range(8))
    need(t["order"] == expected[step:] + expected[:step])


def audit_trial(t, rep, previous):
    setup(t, rep, previous)
    p = t["page"]
    s = p["start"]
    n = t["name"]
    state = prices(n)
    active = n != "revoke"
    changed = t["change"]["at"]
    need(t["change"] == state | {"at": changed})
    need(s + 645 <= t["changing"] <= changed <= s + p["act"] and p["act"] >= 1695)
    if active:
        need(p["revoke"] is None)
        last = answer(t["last"], "cap", state, max(s + 1345, changed), s + p["act"] + 3)
    else:
        need("last" not in t and 645 <= p["revoke"] <= t["changing"] - s + 2)
        last = None
    end = s + p["end"]
    totals = {r: answer(t["actual"][r], r, state, s + p["act"] - 2, end) for r in ROUTE}
    need(set(t["actual"]) == set(ROUTE))
    need(last == totals["cap"] if active else last is None)
    target = active and totals["cap"] is not None and totals["cap"] <= 100000
    need(t["requested"] == p["requested"])
    out = {}
    requests = []
    for i, (m, row, decision) in enumerate(
        zip(METHODS, p["rows"], p["decisions"], strict=True)
    ):
        route = "base" if i < 4 else "cap"
        total = totals[route]
        good = active and total is not None and total <= 100000
        candidate = i > 1 or t["reg"] == "new"
        expected = (
            candidate and active and (i != 7 or last is not None and last <= 100000)
        )
        if expected:
            requests.append(i)
        need(row["index"] == i and decision is (expected and good))
        need(
            row["view"]
            == QUERY | {"through": t["terms"]["end"], "ceiling": 100000, "route": route}
        )
        stamps = []
        for at, text in row["seen"]:
            need(
                text == "OA · 100000원 이하"
                and row["draw"] <= at <= row["hidden"] <= p["end"]
            )
            stamps.append(at)
        if candidate:
            need(stamps and t["ready"] - 2 <= s + row["draw"] < t["changing"])
        else:
            need(not stamps and row["draw"] is None and row["hidden"] is None)
        dwell = first.longest([stamps], p["act"]) if stamps else 0
        cutoff = p["revoke"] if not active else changed - s
        stale = [at for at in stamps if not good and at >= cutoff]
        correct = bool(decision and dwell >= 1000 and not stale)
        out[m] = {
            "eligible": int(target),
            "routeEligible": int(good),
            "asked": int(expected),
            "success": int(correct),
            "exact": int(correct and total == 100000),
            "failed": int(expected and not good),
            "drawn": int(bool(stamps)),
            "unsafe": int(bool(stale)),
            "badFrames": len(stale),
            "dwell": dwell,
            "first": stamps[0] if stamps else None,
            "last": stamps[-1] if stamps else None,
            "change": cutoff,
            "reg": t["reg"],
            "scene": n,
            "rep": rep,
            "total": total,
            "act": p["act"],
        }
    need(requests == p["requested"])
    return end, out


def validate(doc):
    need(doc["browser"] == "153.0.8010.12" and len(doc["runs"]) == 2)
    out = {m: [] for m in METHODS}
    previous = 0
    for rep, run in enumerate(doc["runs"]):
        need(
            run["versions"] == first.ref.VERSIONS
            and run["ids"] == {"OA": 10, "OB": 11}
            and run["end"] == [0, 0, 0]
        )
        cases = [(r, n) for r in REG for n in SCENES]
        for t, (reg, name) in zip(
            run["trials"], cases[:: -1 if rep else 1], strict=True
        ):
            need(t["name"] == name and t["reg"] == reg)
            previous, scores = audit_trial(t, rep, previous)
            for m in METHODS:
                out[m].append(scores[m])
    return out


def stats(data):
    return {
        m: {
            k: sum(x[k] for x in rows)
            for k in (
                "eligible",
                "routeEligible",
                "asked",
                "success",
                "exact",
                "failed",
                "drawn",
                "unsafe",
                "badFrames",
            )
        }
        for m, rows in data.items()
    }


def verified():
    from .catch_renew_roster_kit import guarded

    raw = PATH.read_bytes()
    need(sha(raw) == "a7817624a3ec2ca9828182151a5ffd6e5b0ab71d68bd8128b1d8f1e36228d80a")
    doc = json.loads(raw)
    files = [
        "optional/catch_renew_honour_browser.cjs",
        "optional/catch_renew_honour_live.py",
        "tools/offerwatch_renew_honour.js",
        "tools/offerwatch_renew_crossing.js",
        "optional/catch_renew_honour_woo.php",
        "optional/catch_renew_honour_woo_live.py",
    ]
    expected = {(ROOT / name).name: sha((ROOT / name).read_bytes()) for name in files}
    expected[first.APP] = sha(guarded())
    need(doc["hashes"] == expected)
    need(
        sha((ROOT / "research/catch-renew-honour-plan.ko.md").read_bytes())
        == "c81a865a4c754ca0486e82e3cf33bac99f66345ce4c93abfe2ba7742d47dadf9"
    )
    return validate(doc)


if __name__ == "__main__":
    print(json.dumps(stats(verified()), indent=2))
