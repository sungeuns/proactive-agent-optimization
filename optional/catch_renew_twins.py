"""Verify each measured choice with the tariff, Store API, MCP messages and screen."""

import json
import sys
from itertools import product

from . import catch_renew_rival as prior
from . import catch_renew_twins_live as live
from . import catch_renew_twins_run as capture
from .catch_renew_dispatch import compact, need, sha, stamps
from .catch_renew_outbid import SKUS, bill, cart, view
from .catch_renew_shelfstart_woo import same

PINS = {
    "first": "cac8e9057b9630c7887135e823b729989fdae1841651558c23f051b1aeef7ca8",
    "repeat": "45ebbc6a247b664def27d3df3c287c929bbef792b3d8bc90fd6709b236846b7c",
}
OUT = capture.path("first").with_name("catch-renew-twins.json")
TESTS = ["".join(x) for x in product("01234", "01", "01")]
MIXED = ["left4", "left5", "right4", "right5", "edge"]
CONTROLS = ["off", "mismatch", "region", "late", "changed", "stale"]
PLAIN = ["unit", "free", "one", "rules", "current"]


def read(name):
    raw = capture.path(name).read_bytes()
    need(sha(raw) == PINS[name])
    d = json.loads(raw)
    need(d["mode"] == name)
    same(d["sources"], capture.sources(), "code drift")
    return d["data"]


def expectations(case):
    if case == "edge":
        terms = [(100000, 4000)] * 2
        return terms, terms, [99999, 100000]
    if case in MIXED:
        fee = 4000 if case.endswith("4") else 5000
        step = -1 if case.startswith("right") else 1
        terms = [(99000, fee), (100000, fee)][::step]
        return terms, terms, [99000, 95000][::step]
    a, b, c = map(int, case if case in TESTS else "211")
    items = [95000 + 500 * a, 97000 - 500 * a]
    terms = [(100000, 5000 - 500 * a - 1000 * b), (100000, 3000 + 500 * a - 1000 * c)]
    return terms, [(100000, 5000), terms[1]] if case == "changed" else terms, items


def rule(row, terms, write):
    same(
        [row[k] for k in ("minimum", "paid", "write")],
        [*terms, write],
        "tariff mismatch",
    )


def decision(policy, idx, current, case):
    units = [x["unit"] for x in current]
    costs = [None, None]
    if policy == "unit":
        costs = units.copy()
    for j, charge in enumerate(current):
        if (
            policy == "current"
            or (policy == "free" and not charge["shipping"])
            or (
                (policy == "rules" or policy == "one" and j == idx)
                and (case != "changed" or j != 0)
            )
        ):
            costs[j] = charge["total"]
    known = [j for j in (idx, 1 - idx) if costs[j] is not None]
    if not known:
        pick = idx if units[idx] <= units[1 - idx] else 1 - idx
    elif len(known) == 1:
        j = known[0]
        pick = j if costs[j] < 100000 else 1 - j
    else:
        pick = min(known, key=lambda j: costs[j])
    return {"pick": pick, "projected": costs, "goal": 100000}


def channel(e, i, rev, idx, fmt, policy, shoppers, trace, current, truth):
    case = e["case"]
    request = e["requests"][i]
    d = decision(policy, idx, current, case)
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
    tables = [
        live.document(v, fmt)
        if policy == "rules" or policy == "one" and j == idx
        else None
        for j, v in enumerate(e["enrollment"])
    ]
    same(e["tables"][i], tables, "registration terms")
    need(sha(compact(tables).encode()) == result["cache"])
    payload = live.page(fmt, policy, rev, e["views"], case, bool(idx))
    body = payload["raw"].encode()
    meta = compact(payload["meta"]).encode()
    need(sha(body) == result["hash"] and len(body) == result["bytes"])
    same(
        doc[1:],
        ["read", rev, sha(body), sha(meta)],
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
        "estimate": d["projected"][j],
        "total": truth[j]["total"],
        "tableBytes": sum(len(t.encode()) for t in tables if t),
        "metaBytes": len(meta),
        "body": len(body),
        "leftMs": e["until"] - result["received"],
    }


def audit(data, name):
    prior.validate(data)
    idx = int(name == "repeat")
    tests = (TESTS + MIXED)[::-1] if idx else TESTS + MIXED + CONTROLS
    stats = [iter(s["metrics"]) for s in data["shops"]]
    paths = list(product(("html", "json"), PLAIN))
    episodes = []
    for k, (e, case) in enumerate(zip(data["events"], tests, strict=True)):
        rev = k + 1
        need(e["case"] == case)
        for key in (
            "sent",
            "tables",
            "responses",
            "requests",
            "reports",
            "frames",
            "order",
        ):
            need(len(e[key]) == 10)
        for key in ("opening", "enrollment", "truth", "work", "views"):
            need(len(e[key]) == 2)
        order = [(rev + i) % 10 for i in range(10)][:: 1 - 2 * idx]
        same(e["order"], order, "rotation")
        early = data["events"][k - 1]["until"] if k else 1
        initial, changes, items = expectations(case)
        initial = initial[:: 1 - 2 * idx]
        changes = changes[:: 1 - 2 * idx]
        items = items[:: 1 - 2 * idx]
        opened = [bill(100000, 0), bill(101000, 0)][:: 1 - 2 * idx]
        current = [
            bill(p, 0 if p >= m else c)
            for p, (m, c) in zip(items, changes, strict=True)
        ]
        truth = current.copy()
        for j in (0, 1):
            x = e["enrollment"][j]
            view(x, SKUS[j], opened[j], early)
            rule(x, initial[j], True)
            need(cart(e["opening"][j], opened[j], stats[j], x["after"]) <= e["after"])
            v = e["views"][j]
            view(v, SKUS[j], current[j], e["after"], e["until"])
            rule(v, changes[j], case == "changed" and j == 0)
        start = max(v["after"] for v in e["views"])
        if case == "stale":
            truth[0] = bill(96000, 5000)
            view(e["edited"], SKUS[0], truth[0], start, e["until"])
            rule(e["edited"], (100000, 5000), True)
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
                channel(e, i, rev, idx, fmt, policy, shoppers, trace, current, truth)
            )
        episodes.append(
            {
                "run": name,
                "case": case,
                "totals": [a["total"] for a in truth][:: 1 - 2 * idx],
                "paths": entries,
                "units": items[:: 1 - 2 * idx],
                "initial": [list(t) for t in initial[:: 1 - 2 * idx]],
            }
        )
    need(all(next(s, None) is None for s in stats))
    return episodes


def summary(events, subset):
    regular = [e for e in events if e["case"] in subset]
    out = []
    for i, (fmt, policy) in enumerate(product(("html", "json"), PLAIN)):
        totals = {
            "target": 0,
            "quiet": 0,
            "hits": 0,
            "false": 0,
            "unknown": 0,
            "A": 0,
            "B": 0,
            "body": 0,
            "tableBytes": 0,
            "metaBytes": 0,
        }
        for e in regular:
            row = e["paths"][i]
            need(row["policy"] == policy and row["format"] == fmt)
            target = min(e["totals"]) < 100000
            totals["target" if target else "quiet"] += 1
            for key in ("tableBytes", "body", "metaBytes"):
                totals[key] += row[key]
            if row["screen"] == "shown":
                totals["hits" if target else "false"] += 1
                totals[row["chosen"]] += 1
            elif row["screen"] != "empty":
                totals["unknown"] += 1
        out.append({"format": fmt, "policy": policy, **totals})
    return out


def payload():
    main = audit(read("first"), "first") + audit(read("repeat"), "repeat")
    return {
        "source": PINS,
        "main": summary(main, TESTS),
        "boundary": summary(main, MIXED),
        "episodes": main,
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
