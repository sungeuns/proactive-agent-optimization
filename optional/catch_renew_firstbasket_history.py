"""Audit the fixed basket windows, joint-price bounds, and time-symbol sensitivity."""

import argparse
import json
from datetime import date
from pathlib import Path

from . import catch_renew_firstbasket_history_mask as mask
from . import catch_renew_firstbasket_history_transfer as wire
from . import catch_renew_firstdesk_history as desk
from . import catch_renew_firstrelay_history as relay

prior, sim, ROOT, need = mask.prior, mask.sim, mask.ROOT, mask.need
OUT = ROOT / "results/catch-renew-firstbasket-history.json"
RAW = OUT.parent / "measured" / OUT.name
BOUNDS = RAW.with_name("catch-renew-firstbasket-history-bounds.json")
TIMING = RAW.with_name("catch-renew-firstbasket-history-mask.json")
WIRE = RAW.with_name("catch-renew-firstbasket-history-transfer.json")
PINS = (
    "0438e78e9e0d4bdca972bc553c2fcbc1b987e525eff55ab0938d39cf3cede27a",
    "4859af8cd589b902bb2b32e9a120b96a150b415a4e53e67a6854d13a59659996",
    "9bddf971f6e9df75051a5f19dc6c24d51b494deab81c76e4aa014b9f879c107a",
    "45d28602652d9a6b5ab20c63d36529d9d129c4304f45e962d95aacf10e436031",
)


def add(rows):
    if type(rows[0]) is dict:
        need(all(row.keys() == rows[0].keys() for row in rows))
        return {key: add([row[key] for row in rows]) for key in rows[0]}
    if type(rows[0]) is list:
        return [add(col) for col in zip(*rows, strict=True)]
    need(all(type(v) is int and v >= 0 for v in rows))
    return sum(rows)


def details(matrix, truth):
    need(len(matrix) == 4 and all(len(row) == 4 for row in matrix))
    need(all(type(v) is int and v >= 0 for row in matrix for v in row))
    need([sum(row) for row in matrix] == truth)
    exact = sum(matrix[i][i] for i in range(1, 4))
    missed = sum(row[0] for row in matrix[1:])
    wrong = sum(truth[1:]) - exact - missed
    extra = sum(matrix[0][1:])
    return {"exact": exact, "missed": missed, "extra": extra, "different": wrong}


def outcomes(record):
    truth = record["truth"]
    counts = record["counts"]
    need(sum(truth) == counts["starts"])
    return {
        "counts": counts,
        "truth": truth,
        "eligibleReasons": sum(truth[1:]),
        "methods": {k: details(v, truth) for k, v in record["matrix"].items()},
    }


def bound_summary(part):
    rec = part | {"truth": [sum(row) for row in part["matrix"]["single"]]}
    need(set(part["matrix"]) == set(prior.CHECKS))
    m = part["counts"]
    need(m["eligible"] <= m["starts"] and m["proofError"] == 0)
    need(m["eligible"] == sum(m[x] for x in prior.FATES))
    need(
        m["replayHigh"] <= m["replay"]
        and m["over"] == m["replayHigh"] + m["oneOver"] + m["allOver"]
    )
    need(m["over"] == rec["truth"][1] + rec["truth"][3])
    need(m["maxBelowFree"] == sum(part["matrix"]["itemMax"][i][i - 1] for i in (1, 3)))
    info = outcomes(rec)
    need(info["methods"]["certified"]["exact"] == info["eligibleReasons"])
    return info


def check_size(w, row, parts, symbols, starts):
    need(set(row["matrix"]) == set(sim.METHODS))
    need(
        set(row["unknown"]) == set(sim.UNSURE)
        and add(list(row["unknown"].values())) == row["truth"]
    )
    need(set(parts) == set(prior.COHORTS))
    need(set(symbols) == set(mask.fresh()))
    need(set(row["otherThresholds"]) == {"2500", "0"})
    cnt = row["counts"]
    need(set(cnt) == set(sim.COUNTERS.split()))
    n = sum(length // w for length, _ in starts)
    need(
        cnt["starts"] == n
        and cnt["emptyInside"] == sum(length // w for length, empty in starts if empty)
    )
    need(sum(row["unknown"]["empty"]) == cnt["emptyInside"])
    need(n == sum(cnt[x + "Final"] for x in ("off", "unknown", "over", "ready")))
    need(0 <= cnt["cheaperButOver"] <= cnt["loseFree"])
    need(0 <= cnt["dearerButWithin"] <= cnt["crossedFree"])
    need(0 <= row["changedRows"] <= n * w * sim.GAP)
    info = outcomes(row)
    methods = info["methods"]
    need(info["eligibleReasons"] <= cnt["readyFinal"])
    need(
        methods["changed"]["exact"]
        == info["eligibleReasons"]
        == methods["ends"]["missed"]
    )
    need(
        methods["single"]["extra"] - methods["singleChecked"]["extra"]
        == cnt["soloFinalMissing"] + cnt["soloFinalOver"]
    )
    for x in ("single", "fixedFee"):
        a, b = (
            row["matrix"][x],
            row["matrix"][x + "Checked" if x == "single" else "fixedChecked"],
        )
        need(a[1:] == b[1:])
    need(row["matrix"]["fixedFee"] == row["otherThresholds"]["0"])
    for matrix in row["otherThresholds"].values():
        details(matrix, row["truth"])
    for x in ("ends", "stride2", "stride4"):
        need(
            all(
                not v or (j & i) == j
                for i, line in enumerate(row["matrix"][x])
                for j, v in enumerate(line)
            )
        )
    for part in parts.values():
        bound_summary(part)
    together = add(list(parts.values()))
    need(together["matrix"]["single"] == row["matrix"]["single"])
    need(together["matrix"]["singleChecked"] == row["matrix"]["singleChecked"])
    need(together["counts"]["eligible"] == cnt["readyFinal"] == symbols["eligible"])
    need(together["counts"]["replay"] == symbols["tested"])
    need(together["counts"]["replayHigh"] == symbols["high"])
    pending = symbols["tested"]
    high = symbols["high"]
    for key in mask.MODES:
        p, h = symbols[key + "Replay"], symbols[key + "High"]
        need(0 <= p <= pending and 0 <= h <= min(high, p) and p - h <= pending - high)
        pending, high = p, h


def stats(records):
    raw = add([row for row, _, _ in records])
    pooled = add([x for _, parts, _ in records for x in parts.values()])
    timing = add([t for _, _, t in records])
    return outcomes(raw) | {
        "bounds": bound_summary(pooled),
        "timing": timing,
        "changedRows": raw["changedRows"],
        "sensitivity": {
            tag: [sum(col) for col in zip(*matrix, strict=True)]
            for tag, matrix in raw["otherThresholds"].items()
        },
    }


def download(record):
    common = record["common"]
    base = common["initial"] + common["current"]
    listing = {
        "full": base + common["full"],
        "changes": base + common["changes"],
        "online": common["initial"] + common["online"],
    }
    cases = {}
    for w, row in record["cases"].items():
        cases[w] = {}
        for case, data in row.items():
            cases[w][case] = data | {
                "allPublic": base + common["symbols"] + data["publicExtra"],
                "lookup": base + common["symbols"] + data["privateExtra"],
                "directFull": data["privateStart"] + data["privateAll"],
                "directChanges": data["privateStart"] + data["privateChanges"],
            }
    return {"common": common, "total": listing, "width": cases}


def validate_cost(record, starts, reference):
    a = record["common"]
    need(
        set(a) == set(wire.COMMON.split())
        and set(record["cases"]) == set(map(str, sim.WIDTHS))
    )
    need(a["products"] == sum(n for n, _ in starts))
    need(a["runs"] == sum(n > 0 for n, _ in starts))
    for width, cases in record["cases"].items():
        w = int(width)
        need(set(cases) == set(wire.CASES))
        for case, d in cases.items():
            need(set(d) == set(wire.COUNTS.split()))
            need(d["supported"] == sum(n >= w for n, _ in starts))
            need(d["affected"] <= d["supported"] <= d["watches"])
            need(d["affected"] <= d["fallback"] <= d["watches"])
            need(
                bool(d["privateExtra"]) == bool(d["publicExtra"]) == bool(d["fallback"])
            )
            need(d["publicExtra"] <= a["changes"])
            if case == "all":
                need(d["fallback"] == reference[width]["edgesReplay"])
                need(d["watches"] == sum(n // w for n, _ in starts))
            else:
                need(d["affected"] == d["fallback"] and d["watches"] == d["supported"])
                need(d["affected"] <= cases["all"]["affected"])


def summarize(raw, bounds, timing, costs):
    need(costs["sources"] == wire.pins())
    transmissions = {}
    need(
        raw["sources"] == sim.pins()
        and bounds["sources"] == prior.pins()
        and timing["sources"] == mask.pins()
    )
    ref = relay.frozen()[0]["markets"]
    earlier = desk.frozen()[0]["markets"]
    manifests = sim.data.files()
    need(all(set(r["markets"]) == set(ref) for r in (raw, bounds, timing, costs)))
    groups = {}
    widths = {w: [] for w in sim.WIDTHS}
    everything = []
    files = lines = 0
    spans = []
    for k, mkt in raw["markets"].items():
        base = ref[k]
        second = bounds["markets"][k]
        third = timing["markets"][k]
        need(mkt["files"] == base["files"] == second["files"])
        need(mkt["lines"] == base["lines"] == second["lines"])
        need(
            mkt["stores"].keys()
            == second["stores"].keys()
            == third.keys()
            == costs["markets"][k].keys()
            == base["stores"].keys()
        )
        days = [date.fromisoformat(m["day"]).toordinal() for m in manifests[k]]
        need(
            mkt["span"]
            == [days[j + sim.GAP] - days[j] for j in range(len(days) - sim.GAP)]
        )
        spans.extend(mkt["span"])
        files += mkt["files"]
        lines += mkt["lines"]
        for name, book in mkt["stores"].items():
            values = base["stores"][name]
            plates = values["plates"]
            need(book["rows"] == sum(x["full"]["rows"] for x in plates))
            need(book["roster"] == values["labels"]["100"]["discovered"])
            starts = book["starts"]
            need(len(starts) == len(mkt["span"]))
            need(
                sum(n for n, _ in starts)
                == earlier[k]["stores"][name]["windows"]["8"]["end"]["starts"]
            )
            for j, (n, gap) in enumerate(starts):
                need(0 <= n <= plates[j]["full"]["rows"])
                need(
                    gap
                    == int(
                        any(not x["full"]["rows"] for x in plates[j + 1 : j + sim.GAP])
                    )
                )
            values = costs["markets"][k][name]
            validate_cost(values, starts, third[name])
            transmissions[k + "-" + name] = values
            records = []
            need(
                set(book["sizes"])
                == set(map(str, sim.WIDTHS))
                == set(second["stores"][name])
                == set(third[name])
            )
            for w in sim.WIDTHS:
                one = (
                    book["sizes"][str(w)],
                    second["stores"][name][str(w)],
                    third[name][str(w)],
                )
                check_size(w, *one, starts)
                records.append(one)
                widths[w].append(one)
                everything.append(one)
            groups[k + "-" + name] = stats(records)
    need(files == 119 and lines == 4710986)
    return {
        "sources": list(PINS),
        "files": files,
        "lines": lines,
        "days": [min(spans), max(spans)],
        "groups": groups,
        "transfer": download(add(list(transmissions.values()))),
        "width": {str(w): stats(items) for w, items in widths.items()},
        "overall": stats(everything),
        "cohorts": {
            k: bound_summary(add([p[k] for _, p, _ in everything]))
            for k in prior.COHORTS
        },
        "scope": "Partial public listings. Fixed synthetic baskets and fees. Overlapping windows, no real carts, shopper choices, alert receipts or observed network costs.",
    }


def frozen():
    values = []
    for path, digest in zip((RAW, BOUNDS, TIMING, WIRE), PINS, strict=True):
        need(sim.SHA(path) == digest)
        values.append(json.loads(path.read_bytes()))
    return values


def check():
    result = summarize(*frozen())
    need(result == json.loads(OUT.read_bytes()))
    return result


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--raw", type=Path, metavar="ARCHIVES")
    args = p.parse_args()
    result = check()
    if args.raw:
        for capture, truth in zip(
            (sim.capture, prior.capture, mask.capture, wire.capture),
            frozen(),
            strict=True,
        ):
            need(capture(args.raw) == truth)
    print("FirstBasket", result["files"], result["lines"])
    for name, d in result["width"].items():
        print(name, d["counts"]["starts"], d["eligibleReasons"], d["timing"])


if __name__ == "__main__":
    main()
