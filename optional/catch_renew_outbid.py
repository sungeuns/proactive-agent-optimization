"""Reconstruct each single-cart decision from Woo records and visible pixels."""

import json
import sys
from copy import deepcopy
from datetime import datetime
from itertools import product

from . import catch_renew_outbid_choice_run as alt
from . import catch_renew_outbid_live as live
from . import catch_renew_outbid_run as capture
from . import catch_renew_rival as prior
from .catch_renew_dispatch import compact, need, sha, stamps
from .catch_renew_shelfstart_woo import same

PINS = {
    "first": "0a60f49cb7d99fec3c0d4ccfbbdde8fba1f54d33895ff517c4952adab2944818",
    "repeat": "650eff60e711dd21f384e2cb0a96db764f420e4708865400bd55c533f68f4ec2",
    "choice": "2451d08b0ceba6ad957e1ba34b7f3d4e90d50aae8a363187452521cc43a9888b",
}
OUT = capture.path("first").with_name("catch-renew-outbid.json")
TESTS = ["".join(x) for x in product("01234", "01", "01")]
CONTROLS = ["off", "mismatch", "region", "late", "stale", "mapper"]
PLAIN = ["unit", "remember", "incumbent", "challenger", "both"]
CHOOSE = ["incumbent", "try-incumbent", "challenger", "try-challenger", "both"]
SKUS = ["OW-A", "OW-B"]


def read(name):
    module = alt if name == "choice" else capture
    data = module.path(name).read_bytes()
    need(sha(data) == PINS[name])
    doc = json.loads(data)
    need(doc["mode"] == name)
    same(doc["sources"], module.sources(), "code mismatch")
    return doc["data"]


def bill(unit, fee):
    return {"status": 201, "fee": 0, "unit": unit, "shipping": fee, "total": unit + fee}


def cart(entry, expected, stats, earliest):
    stamps(earliest, entry["start"], entry["end"])
    result = entry["data"]
    same(result["bill"], expected, "cart charge")
    need(
        result["arm"] == "one"
        and (entry["end"] - entry["start"] + 1) * 10**6 >= result["ns"]
    )
    prior.woo.audit_trace(result, [["POST", "lab-quote", 200]], 0, stats)
    return entry["end"]


def view(v, sku, expected, after, due=None):
    need(
        v["sku"] == sku
        and (v["price"], v["rate"]) == (expected["unit"], expected["shipping"])
    )
    stamps(after, v["before"], v["after"], v["until"])
    if due is None:
        return
    need(v["until"] == due)
    obj = v["offer"]
    (offer,) = obj["offers"]
    need(
        obj["sku"] == sku
        and offer["priceCurrency"] == "KRW"
        and int(offer["price"]) == v["price"]
    )
    need(int(datetime.fromisoformat(offer["validThrough"]).timestamp()) * 1000 == due)
    need("Current price is: &#8361;" + format(v["price"], ",") + "." in v["html"])
    expected_doc = deepcopy(obj)
    rows = expected_doc["offers"][0]["shippingDetails"]
    need(len(rows) == 2 and all("shippingRate" not in r for r in rows))
    (row,) = [
        r
        for r in rows
        if r["shippingDestination"]
        == [{"@type": "DefinedRegion", "addressCountry": "KR", "postalCode": ["04524"]}]
    ]
    row["shippingRate"] = {
        "@type": "MonetaryAmount",
        "currency": "KRW",
        "value": v["rate"],
    }
    same(v["marked"], expected_doc, "WooCommerce must change one shipping amount only")


def decision(policy, idx, opened, current, case):
    costs = []
    role = ["incumbent", "challenger"][:: 1 - 2 * idx]
    exposed = policy.removeprefix("try-")
    for j, x in enumerate(current):
        fresh = x["shipping"] if case != "mapper" or j != idx else 4
        estimated = (
            0
            if policy == "unit"
            else fresh
            if exposed in ("both", role[j])
            else opened[j]["shipping"]
        )
        costs.append(x["unit"] + estimated)
    pick = min(range(2), key=lambda j: (costs[j], j != idx))
    if policy.startswith("try-"):
        known = role.index(exposed)
        pick = known if costs[known] < 100000 else 1 - known
    return {"projected": costs, "pick": pick, "goal": 100000}


def channel(e, i, rev, idx, fmt, policy, shoppers, trace, opened, current, truth):
    case = e["case"]
    request = e["requests"][i]
    d = decision(policy, idx, opened, current, case)
    j = d["pick"]
    result = e["reports"][i]
    q = e["responses"][i]
    same(d, result["prediction"], "decision")
    same(
        request,
        {"rev": rev, "asked": request["asked"], "sku": SKUS[j]},
        "unexpected request",
    )
    s, doc, a, b = trace
    stamps(
        e["clock"],
        e["sent"][i],
        s[0],
        result["at"],
        doc[0],
        result["loaded"],
        request["asked"],
        a[0],
        shoppers[j][i]["start"],
    )
    stamps(
        max(group[-1]["end"] for group in e["work"] if group),
        q["ts"],
        b[0],
        result["received"],
        result["done"],
    )
    need(s[1:] == ["send", rev] and a[1:] == ["ask", rev] and result["rev"] == rev)
    body = live.page(
        fmt, policy.removeprefix("try-"), rev, e["views"], case, bool(idx)
    )["raw"].encode()
    need(sha(body) == result["hash"] and len(body) == result["bytes"])
    same(
        doc[1:],
        ["read", rev, sha(body), sha(compact({"rev": rev}).encode())],
        "publication",
    )
    expected = prior.quote(j, truth[j]["unit"], rev, e["until"]) | truth[j]
    if case == "mismatch":
        expected["sku"] = SKUS[1 - j]
    if case == "region":
        expected["zone"] = "63122"
    same(q["quote"], expected, "bill response")
    need(
        result["answer"] == sha(compact(q["quote"]).encode())
        and b[1:] == ["quote", rev, result["answer"]]
    )
    claimed = truth[j]["total"] < 100000
    late = max(result["received"], result.get("submit", 0)) + 1400 >= e["until"]
    verdict = (
        "withdrawn"
        if case == "off"
        else "reject"
        if case in ("mismatch", "region")
        else "over"
        if not claimed
        else "late"
        if late
        else "sent"
    )
    need(result["status"] == verdict)
    if "submit" in result:
        need(verdict in ("sent", "late"))
        stamps(result["received"], result["submit"], result["done"])
        same(
            result["choice"],
            {"shop": "AB"[j], "total": truth[j]["total"], "until": e["until"]},
            "display claim",
        )
    if verdict == "sent":
        need(result["notice"] > 0 and result["submit"] + 1400 < e["until"])
    else:
        need("notice" not in result)
    status = prior.pixels(
        e["frames"][i],
        e["clock"],
        e["until"],
        result.get("submit") if verdict == "sent" else None,
        "AB"[j] + str(truth[j]["total"]),
    )
    return {
        "format": fmt,
        "policy": policy,
        "chosen": "AB"[int(j != idx)],
        "outcome": verdict,
        "screen": status,
        "wrongEstimate": d["projected"][j] != truth[j]["total"],
        "body": len(body),
        "leftMs": e["until"] - result["received"],
    }


def audit(data, name):
    prior.validate(data)
    idx = int(name == "repeat")
    tests = TESTS[::-1] if idx else TESTS + CONTROLS
    stats = [iter(s["metrics"]) for s in data["shops"]]
    paths = list(product(("html", "json"), CHOOSE if name == "choice" else PLAIN))
    episodes = []
    for k, (e, case) in enumerate(zip(data["events"], tests, strict=True)):
        rev = k + 1
        need(e["case"] == case)
        for key in ("sent", "responses", "requests", "reports", "frames", "order"):
            need(len(e[key]) == 10)
        for key in ("opening", "enrollment", "truth", "work", "views"):
            need(len(e[key]) == 2)
        order = [(rev + i) % 10 for i in range(10)][:: 1 - 2 * idx]
        same(e["order"], order, "rotation")
        early = data["events"][k - 1]["until"] if k else 1
        opened = [bill(96000, 4000), bill(96500, 4500)][:: 1 - 2 * idx]
        key = case if case in TESTS else "201" if case == "mapper" else "211"
        left = 95000 + int(key[0]) * 500
        amounts = [left, 192000 - left]
        current = [
            bill(p, 100000 - p - int(key[j + 1]) * 1000) for j, p in enumerate(amounts)
        ][:: 1 - 2 * idx]
        truth = current.copy()
        for j in (0, 1):
            x = e["enrollment"][j]
            view(x, SKUS[j], opened[j], early)
            need(cart(e["opening"][j], opened[j], stats[j], x["after"]) <= e["after"])
            v = e["views"][j]
            view(v, SKUS[j], current[j], e["after"], e["until"])
        start = max(v["after"] for v in e["views"])
        if case == "stale":
            truth[0] = bill(96000, 5000)
            view(e["edited"], SKUS[0], truth[0], start, e["until"])
            start = e["edited"]["after"]
        else:
            need(e["edited"] is None)
        stamps(e["finish"], e["clock"], e["until"] - 3000)
        sent = max(a["asked"] for a in e["requests"])
        if case == "off":
            stamps(sent, e["revoked"], min(q["ts"] for q in e["responses"]))
        else:
            need(e["revoked"] is None)
        if case == "late":
            need(all(q["ts"] >= e["until"] - 1200 for q in e["responses"]))
        shoppers = [{}, {}]
        for j in (0, 1):
            need(cart(e["truth"][j], truth[j], stats[j], start) <= e["finish"])
            earliest = max(sent, e["clock"] + 220)
            required = [i for i in order if e["requests"][i]["sku"] == SKUS[j]]
            for i, job in zip(required, e["work"][j], strict=True):
                earliest = cart(job, truth[j], stats[j], earliest)
                shoppers[j][i] = job
        need(sum(map(len, shoppers)) == len(paths))
        entries = []
        for i, (fmt, policy) in enumerate(paths):
            trace = data["sessions"][i]["activity"][2 + k * 4 : 6 + k * 4]
            entries.append(
                channel(
                    e, i, rev, idx, fmt, policy, shoppers, trace, opened, current, truth
                )
            )
        episodes.append(
            {
                "run": name,
                "case": case,
                "totals": [a["total"] for a in truth][:: 1 - 2 * idx],
                "paths": entries,
            }
        )
    need(all(next(s, None) is None for s in stats))
    return episodes


def summary(events, policies):
    regular = [e for e in events if e["case"] in TESTS]
    out = []
    for i, (fmt, policy) in enumerate(product(("html", "json"), policies)):
        totals = {
            "target": 0,
            "quiet": 0,
            "hits": 0,
            "false": 0,
            "unknown": 0,
            "A": 0,
            "B": 0,
            "wrongEstimate": 0,
            "body": 0,
        }
        for e in regular:
            row = e["paths"][i]
            need(row["policy"] == policy and row["format"] == fmt)
            target = min(e["totals"]) < 100000
            totals["target" if target else "quiet"] += 1
            totals["wrongEstimate"] += row["wrongEstimate"]
            totals["body"] += row["body"]
            if row["screen"] == "shown":
                totals["hits" if target else "false"] += 1
                totals[row["chosen"]] += 1
            elif row["screen"] != "empty":
                totals["unknown"] += 1
        out.append({"format": fmt, "policy": policy, **totals})
    return out


def payload():
    main = audit(read("first"), "first") + audit(read("repeat"), "repeat")
    side = audit(read("choice"), "choice")
    return {
        "source": PINS,
        "main": summary(main, PLAIN),
        "choice": summary(side, CHOOSE),
        "episodes": main + side,
    }


def main():
    d = payload()
    if sys.argv[1:] == ["--write"]:
        OUT.write_text(json.dumps(d, indent=2) + "\n")
    same(json.loads(OUT.read_bytes()), d, "verification failed")
    print(
        len(d["episodes"]),
        "paired episodes and screens verified",
        sha(OUT.read_bytes()),
    )


if __name__ == "__main__":
    main()
