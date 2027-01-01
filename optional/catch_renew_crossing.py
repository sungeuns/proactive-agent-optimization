"""A small trial with a real browser and one isolated HTTPS origin."""

import json

from . import catch_renew_finishline as app

ref, need, sha = app.ref, app.need, app.sha
ROOT = app.ROOT
PATH = ROOT / "results/measured/catch-renew-crossing.json"
METHODS = (
    "current-html",
    "current-json",
    "history-html",
    "history-json",
    "after",
    "parallel",
    "joined-html",
    "joined-json",
)


def packet(frames, g, zone, method):
    p = g["public"]
    head = ["OfferWatch1", "Lab", zone, 3, p["at"], p["at"] + 25000]
    prices = []
    if not method.startswith("current"):
        prices += app.rows(frames[1], zone, 2)
    prices += app.rows(g, zone, 3)
    table = [head, *[["P", r[1], *r[3:]] for r in prices]]
    quotes = [head]
    for k, bill in g["bills"].items():
        quotes.append(["Q", k, bill["status"], bill.get("total", 0), bill["finished"]])
    if method.startswith("joined-"):
        table.extend(quotes[1:])
    doc = json.dumps(table, separators=(",", ":"))
    if method.endswith("html"):
        doc = (
            "<table>"
            + "".join(
                "<tr>" + "".join(f"<td>{x}</td>" for x in row) + "</tr>"
                for row in table
            )
            + "</table>"
        )
    return (
        head,
        doc,
        json.dumps(quotes, separators=(",", ":")),
        app.HEADER + "\n" + app.csv(prices),
    )


def answer(oracle, sku, c):
    app.cart_equal(c, oracle[sku])
    need(c["started"] <= c["finished"])


def verify_wire(row, head, doc, quotes, fail, method):
    trips = row["page"]["trips"]
    wire = row["wire"]
    need(len(trips) == len(wire))
    need(len({(x["route"], x["code"]) for x in trips}) == len(trips))
    routes = {("/offers", 200)}
    if fail:
        routes.add(("/offers", 503))
    if method in ("after", "parallel"):
        routes.add(("/group", 200))
    routes.update(("/cart/" + k, 200) for k in row["live"])
    need(routes == {(x["route"], x["code"]) for x in trips})
    need(routes == {(x["route"], x["code"]) for x in wire})
    logs = {}
    p = row["page"]
    for req in trips:
        route, status = req["route"], req["code"]
        record = next(x for x in wire if (x["route"], x["code"]) == (route, status))
        logs[(route, status)] = req
        need(record["tls"] == "TLSv1.3")
        need(p["start"] <= req["start"] <= record["begin"] + 2)
        need(record["begin"] + 175 <= record["end"] <= req["end"] + 2)
        need(req["end"] <= max(p["finished"], p["end"]))
        if route == "/offers":
            body = doc if status == 200 else ""
        elif route == "/group":
            body = quotes
        else:
            k = route.split("/")[-1]
            a, c, b = row["live"][k]
            need(
                record["begin"] + 85
                <= a
                <= c["started"]
                <= c["finished"]
                <= b
                <= record["end"] - 85
            )
            body = json.dumps(
                [head, ["Q", k, c["status"], c.get("total", 0), c["finished"]]],
                separators=(",", ":"),
            )
        need(record["sha"] == sha(body.encode()) and record["bytes"] == len(body))
    last = logs["/offers", 200]
    if fail:
        need(logs["/offers", 503]["end"] <= last["start"])
    need(last["end"] <= p["parsed"])
    if method == "after":
        need(row["returned"] <= logs["/group", 200]["start"] + 2)
    if method == "parallel":
        need(logs["/group", 200]["start"] < trips[1]["end"])
    return logs


def verify_one(row, m, frames, g, z, previous):
    need(row["method"] == m)
    head, doc, group, _ = packet(frames, g, z, m)
    p = row["page"]
    start = p["start"]
    need(previous <= start <= p["parsed"] <= row["inspect"] + 2)
    need(row["inspect"] <= row["returned"] <= p["ready"] + 2)
    need(
        p["ready"] <= p["finished"] and p["end"] >= start + 1708 and p["blank"] is True
    )
    need(start + 1750 <= head[-1])
    targets = app.truth(frames, z)
    oracle = frames[2]["carts"][z]
    price = g["public"]
    past = frames[: 1 if m.startswith("current") else 2]
    candidates = []
    for k in ref.SKU:
        total = price["items"][k][1] + price["rates"][z]
        if (
            price["items"][k][2]
            and total <= ref.CAP
            and any(x["carts"][z][k].get("total", 0) > ref.CAP for x in past)
        ):
            candidates.append(
                {"sku": k, "revision": 3, "until": start + 1750, "total": total}
            )
    ref.same(row["checked"], {"status": "check", "items": candidates}, "private result")
    keys = [item["sku"] for item in candidates]
    calls = p["calls"]
    need(sorted(x[0] for x in calls) == keys[: len(calls)])
    direct = m.startswith(("current", "history"))
    need(set(row["live"]) == ({c[0] for c in calls} if direct else set()))
    logs = verify_wire(row, head, doc, group, g["fail"], m)
    for k, b, e, status, value in calls:
        need(p["ready"] <= b <= e <= p["finished"] and b < start + 750)
        expected = oracle[k]
        # A rejected Q row is always encoded as status 400 and a zero sentinel.
        need((status, value) == (expected["status"], expected.get("total", 0)))
        if direct:
            req = logs["/cart/" + k, 200]
            need(b <= req["start"] <= req["end"] <= e)
            answer(oracle, k, row["live"][k][1])
        elif m in ("parallel", "after"):
            need(logs["/group", 200]["end"] <= e)
    need(p["result"] == [[k, "drawn" if k in p["draw"] else "hold"] for k in keys])
    for k, t in p["draw"].items():
        need(any(x[0] == k and x[2] <= t and x[3] == 201 for x in calls))
        need(t < start + 750)
    correct = []
    wrong = 0
    short = 0
    seen = set()
    observed = []
    for line, runs in p["visible"].items():
        sku, s = line.split(" · ")
        amount = int(s.removesuffix("원"))
        need(line == f"{sku} · {amount}원" and sku in p["draw"] and sku not in seen)
        need(
            len(runs) == 1
            and p["draw"][sku] - start <= runs[0][0] <= runs[0][-1] <= p["end"] - start
        )
        seen.add(sku)
        ms = app.longest(runs, 1750)
        if targets.get(sku) != amount:
            wrong += 1
        elif ms >= 1000:
            correct.append(sku)
        else:
            short += 1
        observed.append(runs[0][0])
    need(set(p["draw"]) == seen)
    need(
        {s for _, lines in p["events"] for s in lines.split(",") if s}
        == set(p["visible"])
    )
    score = {
        "eligible": len(targets),
        "correct": len(correct),
        "brief": short,
        "wrong": wrong,
        "requests": len(logs),
        "bytes": sum(x["bytes"] for x in row["wire"]),
        "device_requests": len(row["live"]),
        "prechecked": 0 if direct else len(g["bills"]),
        "done": p["finished"] - start,
        "first": min(observed, default=None),
        "ready": p["ready"] - start,
        "late": int(p["end"] >= start + 1750),
        "hits": sorted(correct),
        "candidates": len(keys),
        "offers": logs["/offers", 200]["end"] - start,
    }
    return max(p["end"], p["finished"]), score


def verify_group(w, z, g, rep, i, j, name, previous, smoke=False):
    oracle = w["frames"][2]
    expected = bool((ref.WORLD.index(name) + ref.ZONE.index(z) + rep) % 2)
    need(g["fail"] is (True if smoke else expected))
    need(previous <= g["public"]["at"] <= g["start"] < g["end"])
    ref.same(
        g["public"], {**oracle["public"], "at": g["public"]["at"]}, "public revision"
    )
    need(list(g["bills"]) == list(ref.SKU))
    for k, b in g["bills"].items():
        need(g["start"] <= b["started"] <= b["finished"] <= g["end"])
        answer(oracle["carts"][z], k, b)
    previous = g["end"]
    offset = (i * 2 + j + 4 * rep) % 8
    order = (
        ("history-html", "joined-json", "parallel")
        if smoke
        else METHODS[offset:] + METHODS[:offset]
    )
    results = {}
    for r, m in zip(g["records"], order, strict=True):
        previous, s = verify_one(r, m, w["frames"], g, z, previous)
        results[m] = {
            **s,
            "rep": rep,
            "name": name,
            "zone": z,
            "fail": g["fail"],
            "prepare": g["end"] - g["start"],
        }
    return previous, results


def validate(doc):
    need(doc["browser"] == "153.0.8010.12" and len(doc["runs"]) == 2)
    out = {k: [] for k in METHODS}
    previous = 0
    for rep, run in enumerate(doc["runs"]):
        ref.same(run["versions"], ref.VERSIONS, "versions")
        ref.same(run["ids"], ref.IDS, "SKU ids")
        need(run["end"] == [0, 0, 0])
        direction = -1 if rep else 1
        need(tuple(run["worlds"]) == ref.WORLD[::direction])
        for i, (name, w) in enumerate(run["worlds"].items()):
            previous = app.reference(w["frames"], name, previous)
            need(tuple(w["groups"]) == ref.ZONE[::direction])
            for j, (z, g) in enumerate(w["groups"].items()):
                previous, result = verify_group(w, z, g, rep, i, j, name, previous)
                for m in METHODS:
                    out[m].append(result[m])
    return out


def stats(data):
    from statistics import median

    out = {}
    for method, rows in data.items():
        summary = {}
        for k in (
            "eligible",
            "correct",
            "brief",
            "wrong",
            "requests",
            "bytes",
            "prechecked",
            "device_requests",
            "late",
            "candidates",
        ):
            summary[k] = sum(r[k] for r in rows)
        for k in ("offers", "ready", "first", "done", "prepare"):
            samples = [r[k] for r in rows if r[k] is not None]
            summary[k] = median(samples) if samples else None
        summary["groups"] = [
            sum(r["correct"] for r in rows if r["fail"] == flag)
            for flag in (False, True)
        ]
        out[method] = summary
    return out


def verified():
    from .catch_renew_roster_kit import guarded

    raw = PATH.read_bytes()
    need(sha(raw) == "a27c51948d20c06ba9e235785f4c6859daf99d8fbc0f8aa3f189ad3bb8a94bf9")
    need(
        sha((ROOT / "research/catch-renew-crossing-plan.ko.md").read_bytes())
        == "8fee2a88986e148d36abebde5df467b0ab996afc029c4abecfd089e1074370f4"
    )
    doc = json.loads(raw)
    harness = [
        "optional/catch_renew_crossing_browser.cjs",
        "tools/offerwatch_renew_crossing.js",
        "optional/catch_renew_finishline_live.py",
        "optional/catch_renew_shelfstart_woo.php",
        "optional/catch_renew_shelfstart_woo_live.py",
        "tools/offerwatch_renew_finishline.js",
        "optional/catch_renew_crossing_live.py",
        "optional/woo/bootstrap.php",
    ]
    expected = {(ROOT / n).name: sha((ROOT / n).read_bytes()) for n in harness}
    expected[app.APP] = sha(guarded())
    need(doc["hashes"] == expected)
    return validate(doc)


if __name__ == "__main__":
    print(json.dumps(stats(verified()), indent=2))
