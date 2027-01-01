"""Audit the private-interest public-marker replay. No source files needed by default."""

import argparse
import json
from hashlib import sha256
from pathlib import Path

from . import catch_renew_firstbadge_keep as hk
from . import catch_renew_firstknock_scale_cost as costs
from . import catch_renew_firstwire_extra as extra

sim = costs.sim
ROOT = sim.ROOT
OUT = ROOT / "results/catch-renew-firstknock-scale.json"
EXT = ROOT / "research/catch-renew-firstknock-scale-vector.ko.md"
PIN = "928252ab945e0258134a1d22df2ab3297306a242222b72be30f5dd812687a91a"
need = sim.need


def sources():
    paths = [sim.PLAN, EXT]
    paths += [
        Path(m.__file__) for m in (costs, sim, sim.source, sim.panel, sim.panel.hk)
    ]
    return {str(p.relative_to(ROOT)): sha256(p.read_bytes()).hexdigest() for p in paths}


def build(trace, folder):
    events, pressure, audit = sim.cosmetics(trace)
    entries = {}
    for step in sim.STEPS:
        entries[str(step)] = {
            "audit": audit,
            **sim.replay(events, step, sim.END, pressure[step]),
        }
    del events
    for year in sim.panel.YEARS:
        events, audit = sim.hongkong(folder, year)
        entries[str(year)] = {"audit": audit, **sim.replay(events, 1, sim.panel.N)}
    return {
        "sources": sources(),
        "input": {"cosmetics": sim.source.frozen()["sha256"], "hk": sim.panel.hk.PINS},
        "references": [sim.source.PIN, extra.PIN, hk.PIN],
        "observations": entries,
        "model": {name: costs.summary(data) for name, data in entries.items()},
    }


def validate_mode(v, mode):
    d = v[mode]
    f = v["full"]
    traffic = d["traffic"]
    reads = d["priceReads"]
    g = reads["global"]
    exact = reads["ids"]
    need(0 < traffic["rounds"] <= v["ticks"])
    need(0 <= traffic["onlyOutside"] <= traffic["rounds"])
    need(traffic["records"] >= traffic["unique"] >= traffic["rounds"])
    need(traffic["unique"] >= exact[0])
    need(
        0
        <= traffic["multi"]
        <= traffic["nonempty"]
        <= traffic["records"] - traffic["multi"]
    )
    need(g[2] == traffic["shardRounds"])
    for ix in range(3):
        need(0 <= exact[ix] <= reads["mod64"][ix] <= g[ix] <= f[ix])
        for names in (
            [f"g{b}" for b in sim.GROUPS],
            [f"k{tail}" for tail in sim.TAILS],
        ):
            counts = [g[ix], *(reads[n][ix] for n in names), exact[ix]]
            need(counts == sorted(counts, reverse=True))
    for rows, calls, shard in reads.values():
        need(0 < shard <= rows and 0 < calls <= rows <= 100 * calls)
    need(len(d["lostWhenSkipped"]) == len(d["restore"]) == len(d["overwritten"]) == 10)
    for missed, (r, n, surplus) in zip(d["overwritten"], d["restore"], strict=True):
        need(0 <= missed <= n and 0 <= surplus <= r)
        need(not surplus or missed > 0)
    need(sum(x[1] for x in d["restore"]) in (traffic["rounds"], traffic["rounds"] - 1))
    for i, hits in enumerate(d["hits"][0]):
        need(0 <= d["hits"][1][i] <= hits <= d["opportunities"])
        need(0 <= d["toggleMiss"][i] <= d["multipleWrites"][i] <= hits)
        need(sum(x[i] for x in d["lostWhenSkipped"]) <= hits)
        overflow = d["overflow"]
        bound = traffic["rounds"]
        lost = hits
        for k in map(str, sim.TAILS):
            n, shards, changed = overflow[k]
            need(
                0 <= n <= bound
                and n <= shards <= g[2]
                and n <= changed <= traffic["unique"]
            )
            bound = n
            lost_now = d["missIfIgnoringOverflow"][k][i]
            need(0 <= lost_now <= lost and (n > 0 or not lost_now))
            lost = lost_now
    need(d["hits"][0][0] <= d["hits"][0][1])


def validate(doc):
    ref = sim.source.frozen()
    second = hk.frozen()
    prior = extra.frozen()["runs"][0]
    need(doc["sources"] == sources())
    need(doc["input"] == {"cosmetics": ref["sha256"], "hk": second["raw"]})
    need(doc["references"] == [sim.source.PIN, extra.PIN, hk.PIN])
    items = doc["observations"]
    need(
        set(items) == set(map(str, (*sim.STEPS, *sim.panel.YEARS))) == set(doc["model"])
    )
    for key, v in items.items():
        need(v["peakShard"] <= 100)
        for k in sim.MODES:
            validate_mode(v, k)
        a, b = v["both"], v["down"]
        for field in ("hits", "opportunities", "lostWhenSkipped"):
            need(a[field] == b[field])
        for gate, rows in b["priceReads"].items():
            need(all(l <= r for l, r in zip(rows, a["priceReads"][gate], strict=True)))
        need(doc["model"][key] == costs.summary(v))
        if int(key) in sim.STEPS:
            need(v["ticks"] == sim.END // int(key))
            need(v["audit"]["down"] == ref["kinds"]["D"])
            need(
                v["audit"]["observedDown"] + v["audit"]["boundary"] == ref["kinds"]["D"]
            )
            need(b["opportunities"] == ref["kinds"]["W"])
            need(0 <= b["traffic"]["records"] <= v["audit"]["down"])
            need(all(i <= j for i, j in zip(v["stress"], v["full"], strict=True)))
            if key == "300":
                need(
                    v["full"][:2]
                    == [ref["pressure"]["reads"], ref["pressure"]["requests"]]
                )
                need(
                    b["hits"][0]
                    == [ref["hits"]["poll" + name] for name in ("Short", "Long")]
                )
            else:
                need(b["hits"][0] == [prior["short"], prior["long"]])
                need(b["priceReads"]["ids"][0] == prior["products"])
        else:
            old = second["years"][key]
            n = old["meta"]["registered"]
            need(
                v["ticks"] == 60
                and v["full"][0] == 60 * n == 60 * v["audit"]["products"]
            )
            need(b["hits"][0] == [old["scores"]["95"]["1"]["entries"]] * 2)
            need(b["opportunities"] == b["hits"][0][0])
            need(a["traffic"]["records"] == v["audit"]["up"] + v["audit"]["down"])
            need(b["traffic"]["records"] == v["audit"]["down"])
    return doc


def frozen():
    raw = OUT.read_bytes()
    need(sha256(raw).hexdigest() == PIN)
    return validate(json.loads(raw))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--local",
        action="store_true",
        help="Read pinned 145-day trace and all nine Hong Kong archives again.",
    )
    parser.add_argument("--trace", type=Path, default=sim.source.TRACE)
    parser.add_argument("--hong-kong", type=Path, default=sim.panel.hk.DATA)
    args = parser.parse_args()
    data = frozen()
    if args.local:
        need(build(args.trace, args.hong_kong) == data)
    v = data["observations"]["300"]
    print(
        "145 days and 3 yearly replays, read counts:",
        v["full"][0],
        *(v["both"]["priceReads"][name][0] for name in ("global", "mod64", "ids")),
    )


if __name__ == "__main__":
    main()
