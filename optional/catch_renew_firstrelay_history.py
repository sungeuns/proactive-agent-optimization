"""Check public-first discovery, empty-edition recovery, and fully charged shared reads."""

import argparse
import json
from pathlib import Path

from . import catch_renew_firstdesk_history as desk
from . import catch_renew_firstrelay_history_positions as pos
from . import catch_renew_firstrelay_history_source as sim

ROOT, need = sim.ROOT, sim.need
OUT = ROOT / "results/catch-renew-firstrelay-history.json"
RAW = OUT.parent / "measured" / OUT.name
PIN = "81b3b6aca2e1bac8eccc462c1c2086fc9b064137cd0d6a4b49d3fa7216bbf297"
EXTRA = RAW.with_name("catch-renew-firstrelay-history-positions.json")
MORE = "98aee7907d360cf7e6fb510e6ab5e8ebb04a8aec95235d242f0dad200338df6f"
SIZES = (1, 10, 100, 1000)


def check_cost(v, public=True):
    desk.group_counts(v, sim.COST)
    need(v["requests"] == max(int(public), sim.source.ceildiv(v["rows"], sim.WIDTH)))
    need(v["gzip"] >= v["requests"] * 20 and (v["requests"] > 0 or v["gzip"] == 0))


def add(rows):
    total = sim.data.tally(sim.COST)
    for r in rows:
        total.update(r)
    return dict(total)


def ratio(a, b):
    return round(a / b, 5) if b else None


def economics(full, client):
    # Seller re-reads every page once. All agents then read the SAME shared stream.
    result = {}
    for metric in ("requests", "gzip"):
        f, w = full[metric], client[metric]
        result[metric] = {
            "clientRatio": ratio(f, w),
            "minimumSubscribers": f // (f - w) + 1 if w < f else None,
            "charged": {
                str(n): {
                    "before": n * f,
                    "after": f + n * w,
                    "ratio": ratio(n * f, f + n * w),
                }
                for n in SIZES
            },
        }
    return result


def summary(sample, baseline, prior):
    plates = sample["plates"]
    need(len(plates) == baseline["churn"]["adjacent"] + 1)
    anchor = 0
    size = 0
    found = 0
    old = 0
    last_given = dict.fromkeys(sim.SHARES, 0)
    for tick, r in enumerate(plates, 1):
        for m in [*sim.METHODS, "resumedDelta"]:
            check_cost(r[m])
        n, d, h = (r[k]["rows"] for k in ("full", "delta", "resumedDelta"))
        need(abs(n - old) <= d <= n + old)
        need(abs(n - size) <= h <= n + size)
        if tick == 1:
            need(r["delta"] == r["full"])
        if anchor == tick - 1:
            need(r["resumedDelta"] == r["delta"])
        if not anchor:
            need(r["resumedDelta"] == r["full"])
        reset = not anchor or not n or sim.cheaper(r["full"], r["resumedDelta"])
        need(r["reset"] is reset)
        need(r["choice"] == r["full" if reset else "resumedDelta"])
        need(set(r["watch"]) == set(sim.SHARES))
        for s in sim.SHARES:
            pair = r["watch"][s]
            need(set(pair) == {"direct", "prior"})
            for cost in pair.values():
                check_cost(cost, False)
            direct = pair["direct"]["rows"]
            known = pair["prior"]["rows"]
            need(last_given[s] <= direct <= last_given[s] + n)
            need(last_given[s] <= known <= found)
            if s == "100":
                need(known == found)
            elif tick > 1:
                need(plates[tick - 2]["watch"][s]["prior"]["rows"] <= known)
            last_given[s] = direct
        fresh = r["new"]["rows"]
        need(max(0, n - found) <= fresh <= min(n, d, h))
        found += fresh
        old = n
        if n:
            anchor = tick
            size = n
    totals = {m: add(r[m] for r in plates) for m in sim.METHODS}
    full = totals["full"]
    need(full["rows"] == baseline["churn"]["seen"])
    need(totals["new"]["rows"] == found == baseline["churn"]["union"])
    need(plates[0]["full"]["rows"] == baseline["churn"]["start"])
    need(plates[-1]["full"]["rows"] == baseline["churn"]["end"])
    empty = [i for i, r in enumerate(plates) if not r["full"]["rows"]]
    need(len(empty) == prior["input"]["empty"])
    after = [
        i + 1 for i in empty if i + 1 < len(plates) and plates[i + 1]["full"]["rows"]
    ]
    phases = {"startup": [0], "empty": empty, "resume": after}
    groups = {
        name: {
            "ticks": len(indices),
            **{m: add(plates[i][m] for i in indices) for m in sim.METHODS},
        }
        for name, indices in phases.items()
    }
    retry = add(r["choice"] for r in plates[sim.STRIDE :: sim.STRIDE])
    totals["retryChoice"] = add([totals["choice"], retry])
    watch = sample["labels"]
    need(set(watch) == set(sim.SHARES))
    for share in sim.SHARES:
        prior_read = add(r["watch"][share]["prior"] for r in plates)
        totals["newAndKnown" + share] = add([totals["new"], prior_read])
    computed = {
        k: economics(full, v) for k, v in totals.items() if k not in ("full", "new")
    }
    interests = {}
    for s in sim.SHARES:
        discovery = baseline["discovery"][s]
        enrollment = baseline["enrollment"][s]
        truth = watch[s]["reasons"]
        need(len(truth) == 4 and all(type(x) is int and x >= 0 for x in truth))
        need(sum(truth[1:]) == discovery["possible"])
        need(watch[s]["ready"] == discovery["ready"])
        need(discovery["every"]["1"]["requests"] == full["requests"])
        direct = add(r["watch"][s]["direct"] for r in plates)
        need(direct["requests"] == enrollment["modes"]["registered"]["requests"])
        need(direct["rows"] >= watch[s]["ready"])
        need(watch[s]["registered"] == last_given[s] <= watch[s]["discovered"] <= found)
        if s == "100":
            need(watch[s]["discovered"] == found)
            need(truth == prior["windows"]["8"]["cohorts"]["all"])
        interests[s] = {
            **watch[s],
            "knownAtFirstReady": direct,
            "bestFixedReads": enrollment["cheapestLosslessFixed"],
            "oracleReads": enrollment["modes"]["signal"]["requests"],
        }
    return {
        "ticks": len(plates),
        "reset": sum(r["reset"] for r in plates),
        "cost": totals,
        "phase": groups,
        "interest": interests,
        "sharing": computed,
        "retry": retry,
    }


def packet_totals(plates):
    return {
        mode: {k: sum(p[mode][k] for p in plates) for k in ("requests", "gzip")}
        for mode in pos.MODES
    }


def restore(plates):
    """Post hoc stress test: recover the full archive before each ninth, seventeenth, ... tick."""
    stream = []
    for index, r in enumerate(plates):
        if index and index % sim.STRIDE == 0:
            stream.extend(plates[:index])
        stream.append(r)
    return packet_totals(stream)


def check_packets(record, previous):
    plates = record["plates"]
    need(record["reasons"] == previous["labels"]["100"]["reasons"])
    counts = 0
    anchor = 0
    for i, (p, r) in enumerate(zip(plates, previous["plates"], strict=True), 1):
        counts += r["new"]["rows"]
        need(p["keys"] == counts)
        need(p["base"] == anchor)
        need(
            p["edits"] == r["resumedDelta"]["rows"]
            if r["full"]["rows"]
            else not p["edits"]
        )
        if not anchor or not r["full"]["rows"]:
            need(p["sparse"] == p["dense"])
        for method in pos.MODES:
            m = p[method]
            desk.group_counts(m, "requests gzip")
            need(m["requests"] == sim.source.ceildiv(m["gzip"], pos.LIMIT) > 0)
        need(p["smaller"] == min((p["dense"], p["sparse"]), key=lambda c: c["gzip"]))
        if r["full"]["rows"]:
            anchor = i
    totals = packet_totals(plates)
    empty = [i for i, r in enumerate(previous["plates"]) if not r["full"]["rows"]]
    resume = [i + 1 for i in empty if i + 1 < len(plates) and i + 1 not in empty]
    return {
        "cost": totals,
        "lostState": restore(plates),
        "first": packet_totals(plates[:1]),
        "empty": packet_totals([plates[i] for i in empty]),
        "resume": packet_totals([plates[i] for i in resume]),
        "denseWins": sum(p["dense"]["gzip"] < p["sparse"]["gzip"] for p in plates),
        "sharing": {m: economics(totals["full"], totals[m]) for m in pos.MODES[1:]},
    }


def summarize(raw, extra):
    need(
        extra["sources"] == pos.pins() and set(extra["markets"]) == set(raw["markets"])
    )

    previous = desk.check()
    prior = desk.frozen()[0]["markets"]
    need(raw["sources"] == sim.pins())
    need(set(raw["markets"]) == set(prior))
    groups = {}
    lines = 0
    files = 0
    for name, market in raw["markets"].items():
        need(market["lines"] == prior[name]["lines"])
        need(market["files"] == len(sim.data.files()[name]))
        need(set(market["stores"]) == set(prior[name]["stores"]))
        need(set(extra["markets"][name]) == set(market["stores"]))
        lines += market["lines"]
        files += market["files"]
        for key, sample in market["stores"].items():
            g = name + "-" + key
            result = summary(sample, previous["groups"][g], prior[name]["stores"][key])
            need(result["ticks"] == market["files"])
            result["positions"] = check_packets(extra["markets"][name][key], sample)
            groups[g] = result
    need(lines == previous["sourceRows"] and files == 119)
    totals = {
        k: add(row["cost"][k] for row in groups.values())
        for k in next(iter(groups.values()))["cost"]
    }
    packet = packet_totals([g["positions"]["cost"] for g in groups.values()])
    return {
        "positions": {
            "cost": packet,
            "lostState": packet_totals(
                [g["positions"]["lostState"] for g in groups.values()]
            ),
            "limit": pos.LIMIT,
            "pin": MORE,
            "sharing": {m: economics(packet["full"], packet[m]) for m in pos.MODES[1:]},
        },
        "files": files,
        "sourceRows": lines,
        "pin": PIN,
        "groups": groups,
        "aggregate": totals,
        "sharing": {
            k: economics(totals["full"], v)
            for k, v in totals.items()
            if k not in ("full", "new")
        },
        "scope": "Partial public archives. Modelled requests and encoded gzip response bodies. No observed network, actual alerts or carrier delivery.",
    }


def frozen():
    need(sim.source.previous.sha(RAW) == PIN)
    need(sim.source.previous.sha(EXTRA) == MORE)
    return json.loads(RAW.read_bytes()), json.loads(EXTRA.read_bytes())


def check():
    result = summarize(*frozen())
    need(result == json.loads(OUT.read_bytes()))
    return result


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--raw", type=Path, metavar="ARCHIVE_ROOT")
    args = p.parse_args()
    r = check()
    if args.raw:
        before, extra = frozen()
        need(sim.capture(args.raw) == before)
        need(pos.capture(args.raw) == extra)
    print("FirstRelay", r["sourceRows"], "rows,", r["files"], "partial extracts")
    print("group full delta choice retryChoice newAndKnown1")
    for g, v in r["groups"].items():
        print(
            g,
            *(
                v["cost"][k]["requests"]
                for k in ("full", "delta", "choice", "retryChoice", "newAndKnown1")
            ),
        )


if __name__ == "__main__":
    main()
