"""Check FirstList billing against the pinned 145-day FirstKnock counters."""

import argparse
import json
from hashlib import sha256
from pathlib import Path

from . import catch_renew_firstknock_scale as prior
from . import catch_renew_firstlist_cost_pressure as pressure
from . import catch_renew_firstlist_cost_replay as sim

ROOT = prior.ROOT
OUT = ROOT / "results/catch-renew-firstlist-cost.json"
PIN = "1c59bfb40de082a3d8b31c0435d59651b7bd2e55d96958d8834eb23e0f728e91"
need = sim.need


def sources():
    plans = [
        ROOT / f"research/catch-renew-firstlist-cost-{p}.ko.md"
        for p in ("plan", "sensitivity")
    ]
    inputs = [
        *plans,
        Path(sim.__file__),
        Path(pressure.__file__),
        Path(prior.sim.__file__),
    ]
    return {
        str(p.relative_to(ROOT)): sha256(p.read_bytes()).hexdigest() for p in inputs
    }


def assemble(data, stress):
    return {
        "sources": sources(),
        "firstKnock": prior.PIN,
        "input": prior.sim.source.frozen()["sha256"],
        "observations": data,
        "pressure": stress,
        "model": {
            k: {
                group: {
                    label: sim.cost(row, n) for label, row in point["traffic"].items()
                }
                for group, n in (("pooled", 1), ("split", prior.sim.CLIENTS))
            }
            for k, point in data.items()
        },
    }


def build(path):
    events, _, _ = prior.sim.cosmetics(path)
    regular = {str(s): sim.replay(events, s, prior.sim.END) for s in prior.sim.STEPS}
    del events
    return assemble(regular, pressure.measure(path))


def validate_traffic(v, old):
    totals = v["traffic"]
    rows = old["both"]
    published = v["seller"]
    audit = v["audit"]
    need(audit["rounds"] == old["ticks"])
    need(audit["nonemptyShards"] == old["ticks"] * prior.sim.CLIENTS == old["full"][2])
    need(old["peakShard"] <= 100)
    for name, key in (
        ("changed", "rounds"),
        ("unique", "unique"),
        ("polledEvents", "records"),
    ):
        need(audit[name] == rows["traffic"][key])
    need(v["changesPerNonemptyPoll"]["p100"] == rows["traffic"]["peak"])
    need(
        published["records"]
        == old["audit"]["up"] + old["audit"]["down"]
        >= audit["polledEvents"]
    )
    need(
        published["distinctPages"]
        == (published["records"] + sim.WIDTH - 1) // sim.WIDTH
    )
    need(published["retainedPages"] == min(published["distinctPages"], sim.KEEP))
    need(set(totals) == set(sim.METHODS))
    for label, line in totals.items():
        need(min(line.values()) >= 0)
        need(line["signals"] == (0 if label == "baseline" else old["ticks"]))
        actual = [
            line[k] for k in ("productReads", "priceRequests", "splitPriceRequests")
        ]
        if label == "unsafeTail":
            need(
                all(
                    x <= y
                    for x, y in zip(actual, rows["priceReads"]["ids"], strict=True)
                )
            )
            continue
        gate = {"mod64": "mod64", "tailFull": "k64"}.get(label, "ids")
        need(
            actual == (old["full"] if label == "baseline" else rows["priceReads"][gate])
        )
        need(
            line["fullRepairs"]
            == (rows["overflow"]["64"][0] if label == "tailFull" else 0)
        )
    need(
        totals["tailFull"]["signalBytes"]
        == totals["tailPages"]["signalBytes"]
        == totals["unsafeTail"]["signalBytes"]
    )
    for field in ("pages", "pageBytes", "signalBytes"):
        sizes = [totals[k][field] for k in (sim.HEAD, *sim.INLINE, "tailPages")]
        need(sizes == sorted(sizes, reverse=field != "signalBytes"))


def validate_faults(v, old):
    hits = v["hits"]
    ref = old["both"]
    faults = v["faults"]
    for j, name in enumerate(("short", "long")):
        seq = [hits[f"{name}{i}"] for i in range(4)]
        need(seq == sorted(seq, reverse=True))
        need(seq[:2] == [row[j] for row in ref["hits"]])
        need(v["unsafeLoss"][name + "0"] == ref["missIfIgnoringOverflow"]["64"][j])
    need(set(faults) == {"lostHead", "staleHead", "wrongRunPage", "badPrice"})
    for case, phases in faults.items():
        need(len(phases) == sim.PHASES)
        for phase, line in enumerate(phases):
            need(min(line.values()) >= 0 and line["signalRequests"] == old["ticks"])
            need(
                line["requests"]
                == sum(
                    line[k] for k in ("signalRequests", "pageRequests", "priceRequests")
                )
            )
            need(
                line["bytesAt32"]
                == 32 * line["requests"]
                + 12 * line["productReads"]
                + line["markerAndPageBytes"]
            )
            for j, name in enumerate(("short", "long")):
                q = line[name + "0"]
                need(line[name + "3"] <= q <= hits[name + "0"])
                need(q == hits[name + "0"] - ref["lostWhenSkipped"][phase][j])
        if case != "badPrice":
            need(sum(p["held"] for p in phases) == v["audit"]["changed"])
            need(sum(p["pendingRecords"] for p in phases) == v["audit"]["polledEvents"])
    for a, b, c, d in zip(
        *[faults[key] for key in ("lostHead", "staleHead", "wrongRunPage", "badPrice")],
        strict=True,
    ):
        need(a["requests"] == b["requests"] <= c["requests"] <= d["requests"])
        need(a["bytesAt32"] <= b["bytesAt32"] <= c["bytesAt32"] <= d["bytesAt32"])
        need(d["held"] <= c["held"])


def validate(data):
    old = prior.frozen()["observations"]
    obs = data["observations"]
    need(set(obs) == set(map(str, prior.sim.STEPS)))
    need(data == assemble(obs, data["pressure"]))
    need(set(data["pressure"]) == set(obs))
    for key, v in obs.items():
        stress = data["pressure"][key]
        meter = stress["audit"]
        need(meter["records"] == prior.sim.source.frozen()["kinds"]["P"])
        need([meter["allReads"], meter["allPriceRequests"]] == old[key]["stress"][:2])
        lines = stress["pooled"]
        need(lines[sim.HEAD]["fullRepairs"] <= lines["tailFull"]["fullRepairs"])
        for row in lines.values():
            need(row["signalRequests"] == old[key]["ticks"])
            need(
                row["requests"]
                == old[key]["ticks"] + row["priceRequests"] + row["pageRequests"]
            )
            need(
                row["bytesAt32"]
                == row["markerAndPageBytes"]
                + 32 * row["requests"]
                + 12 * row["productReads"]
            )
        validate_traffic(v, old[key])
        validate_faults(v, old[key])
        for hours in sim.GAPS:
            row = v["reconnectHours"][str(hours)]
            need(row["samples"] == prior.sim.END // 3600 - hours == row["signals"])
            need(row["peakPagesRead"] <= min(sim.KEEP, row["peakPagesNeeded"]))
            need(row["idealReads"] <= row["productReads"] <= row["tailReads"])
            need(row["fullRepairs"] == row["fallbackAt64"] <= row["tailFullRepairs"])
            series = [row[f"fallbackAt{k}"] for k in (1, 4, 16, 32, 64, 128)]
            need(series == sorted(series, reverse=True))
    for field in ("seller", "reconnectHours"):
        need(obs["150"][field] == obs["300"][field])
    return data


def frozen():
    blob = OUT.read_bytes()
    need(sha256(blob).hexdigest() == PIN)
    return validate(json.loads(blob))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--local", action="store_true", help="Replay all events in the pinned trace."
    )
    parser.add_argument("--trace", type=Path, default=prior.sim.source.TRACE)
    args = parser.parse_args()
    data = frozen()
    if args.local:
        need(build(args.trace) == data)
    for s in prior.sim.STEPS:
        v = data["model"][str(s)]["pooled"][sim.HEAD]
        print(
            f"{s}s  {v['productReads']} price checks  {v['requests']} requests  {v['bytesAt32']} modeled bytes"
        )


if __name__ == "__main__":
    main()
