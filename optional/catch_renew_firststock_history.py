"""Check FirstStock's historical panels, page policy and serialized deltas offline."""

import argparse
import json
from pathlib import Path

from . import catch_renew_firststock_history_codes as codec
from . import catch_renew_firststock_history_source as source

ROOT = source.ROOT
OUT = ROOT / "results/catch-renew-firststock-history.json"
RAW = OUT.parent / "measured" / OUT.name
CODES = RAW.with_name("catch-renew-firststock-history-codes.json")
PIN = "da7639bf7a5304d3362377a4051ddec589fb84c11c1afc75acbd98c7dbfbb096"
EXTRA = "1332bd5f69fe6ed156b73b1c6c7da27756bec4b748bcf5bd046db19e3e0ac297"
need = source.need


def positive_tree(value):
    if type(value) is dict:
        for v in value.values():
            positive_tree(v)
    elif type(value) is list:
        need(len(value) == 4)
        for item in value:
            need(type(item) is int and item >= 0)
    else:
        need(type(value) is int and value >= 0)


def ratio(a, b):
    return round(100 * a / b, 4) if b else None


def summarize_gap(row, check, total):
    obs = row["observed"]
    n = sum(obs)
    detail = row["detail"]
    need(set(detail) == set(source.DETAILS))
    need(n + row["overLimit"] <= total and sum(row["spans"].values()) == n)
    need(all(int(v) > 0 for v in row["spans"]))
    for i, count in enumerate(obs):
        need(row["complete"][i] + detail["unknownSpan"][i] == count)
        need(row["same"][i] + detail["earlierPriceHigher"][i] == count)
        need(all(v[i] <= count for v in detail.values()))
        need(detail["assumedReturn"][i] == (0 if i >= 2 else detail["unknownSpan"][i]))
        a, b, c = (detail[k][i] for k in ("soldHigh", "unknownHigh", "eitherHigh"))
        need(max(a, b) <= c <= a + b and b <= detail["unknownSpan"][i])
        if i != 2:
            need(a == 0)
        if i % 2:
            need(c == 0)
        else:
            need(detail["delayedDiscount"][i] == 0)
        if i < 2:
            need(detail["delayedReturn"][i] == 0)
    latest = row["latestOnly"]
    need(sum(latest) == n and latest[3] == 0)
    need(sum(obs[2:]) == latest[2] + sum(detail["delayedReturn"]))
    need(obs[1] + obs[3] == latest[1] + sum(detail["delayedDiscount"]))
    need(check["explicit"] == check["marked"] == obs)
    x, y = detail["assumedReturn"][:2]
    need(check["assume"] == [obs[0] - x, obs[1] - y, obs[2] + x, obs[3] + y])
    need(set(row["pages"]) == set(map(str, source.SIZES)))
    opened = obs
    by_size = {}
    for size in source.SIZES:
        values = row["pages"][str(size)]
        need(set(values) == set(source.BLOCK))
        need([sum(v[i] for v in values.values()) for i in range(4)] == obs)
        need(all(a <= b for a, b in zip(values["open"], opened, strict=True)))
        opened = values["open"]
        by_size[str(size)] = sum(opened[1:])
    hits = sum(obs[1:])
    need(by_size["1"] == hits)
    return {
        "windows": n,
        "opportunities": hits,
        "discountOnly": obs[1],
        "returnOnly": obs[2],
        "both": obs[3],
        "samePriceOpportunities": sum(row["same"][1:]),
        "completeWindows": sum(row["complete"]),
        "completeHits": sum(row["complete"][1:]),
        "wholePageUpperBound": by_size,
        "filteredWithHistory": hits,
        "priceHistoryDiscount": obs[1] + obs[3],
        "priceHistoryMissingReturn": obs[2] + obs[3],
        "assumedReturnUnsupported": x + y,
        "unsupportedOnly": x,
        "offPriceFalseDiscount": sum(detail["soldHigh"]),
        "lastOnlyAny": sum(latest[1:]),
        "lastOnlyReturn": latest[2],
        "lastOnlyDiscount": latest[1],
    }


def summarize_shop(shop, other, base):
    positive_tree(shop)
    positive_tree(other)
    a = shop["counts"]
    need(set(a) == set(source.COUNTERS))
    audits = base["audits"]
    need(shop["input"] == base["input"] and a["products"] == audits["products"])
    need(
        a["slots"]
        == a["out"] + a["unknown"] + a["ready"]
        == audits["seen"] + audits["missing"]
    )
    need(a["slots"] <= a["panels"] * a["products"])
    need(
        a["out"] == audits["unavailable"]
        and a["ready"] == audits["available"] - audits["onNoPrice"]
    )
    need(
        a["explicitOffPrice"] == audits["offPriced"]
        and a["missing"] == audits["missing"]
    )
    need(
        a["again"] == base["events"]["returns"]
        and a["priceUnchangedOnReturn"] == base["events"]["sameOffPrice"]
    )
    opened = a["ready"]
    sizes = {}
    need(set(shop["sizes"]) == set(map(str, source.SIZES)))
    for size in source.SIZES:
        page = shop["sizes"][str(size)]
        ready = page["ready"]
        need(sum(ready) == a["ready"] and ready[0] <= opened)
        need(all(x <= y * size for x, y in zip(ready, page["pages"], strict=True)))
        need(sum(page["pages"]) * size >= a["slots"])
        if size == 1:
            need(page["pages"] == [a["ready"], a["out"], a["unknown"], 0])
        opened = ready[0]
        sizes[str(size)] = {
            "open": opened,
            "onlyOut": ready[1],
            "onlyUnknown": ready[2],
            "bothCauses": ready[3],
            "blockedPct": ratio(a["ready"] - opened, a["ready"]),
        }
    cost = other["sizes"]
    need(set(cost) == set(codec.MODES))
    full, updates, states, marked = (cost[k] for k in codec.MODES)
    need(full["rows"] == a["ready"])
    need(updates["rows"] == marked["rows"] == a["availableEdits"] + a["removals"])
    need(
        states["rows"]
        == updates["rows"] + a["initialUnavailable"] + a["otherTransitions"]
        <= a["slots"]
    )
    need(
        full["marks"] == updates["marks"] == states["marks"] == 0
        and marked["marks"] <= a["availableEdits"]
    )
    need(marked["bytes"] == updates["bytes"] + 2 * marked["marks"])
    need(all(v["bytes"] > 0 and v["gzip"] > 0 for v in cost.values()))
    need(set(shop["gaps"]) == set(other["gaps"]) == set(map(str, source.GAPS)))
    return {
        "slots": a["slots"],
        "ready": a["ready"],
        "bySize": sizes,
        "wire": cost,
        "tagExtraPct": ratio(marked["bytes"] - updates["bytes"], updates["bytes"]),
        "stateExtraPct": ratio(states["bytes"] - updates["bytes"], updates["bytes"]),
        "gaps": {
            gap: summarize_gap(rec, other["gaps"][gap], a["ready"])
            for gap, rec in shop["gaps"].items()
        },
    }


def summarize(raw, codes):
    base = source.data.read()["retail"]
    need(source.sources() == raw["sources"])
    need(
        source.sha(codec.PLAN) == codes["plan"]
        and source.sha(Path(codec.__file__)) == codes["source"]
    )
    need(set(raw["markets"]) == set(codes["markets"]) == set(base))
    rows = 0
    groups = {}
    for market, reference in base.items():
        values = raw["markets"][market]
        need(values["lines"] == reference["lines"])
        rows += values["lines"]
        stores = values["stores"]
        checks = codes["markets"][market]
        need(set(stores) == set(checks) == set(reference["stores"]))
        for k, shop in stores.items():
            need(shop["counts"]["panels"] == reference["panels"])
            groups[market + "-" + k] = summarize_shop(
                shop, checks[k], reference["stores"][k]
            )
    return {
        "source": PIN,
        "codeTrial": EXTRA,
        "sourceRows": rows,
        "pairsCompared": sum(
            r["windows"] for v in groups.values() for r in v["gaps"].values()
        ),
        "scope": "Overlapping observation windows with synthetic budgets and fixed item groups. No user alerts.",
        "groups": groups,
    }


def frozen():
    need(source.sha(RAW) == PIN and source.sha(CODES) == EXTRA)
    return json.loads(RAW.read_bytes()), json.loads(CODES.read_bytes())


def check():
    result = summarize(*frozen())
    need(result == json.loads(OUT.read_bytes()))
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--raw", type=Path, metavar="ARCHIVE_ROOT")
    args = parser.parse_args()
    summary = check()
    if args.raw:
        a, b = frozen()
        need(source.capture(args.raw) == a)
        need(codec.capture(args.raw) == b)
    print(
        summary["sourceRows"],
        "source rows,",
        summary["pairsCompared"],
        "window classifications",
    )
    for name, item in summary["groups"].items():
        gap = item["gaps"]["8"]
        print(
            name,
            gap["opportunities"],
            gap["wholePageUpperBound"]["10"],
            gap["assumedReturnUnsupported"],
            item["tagExtraPct"],
        )


if __name__ == "__main__":
    main()
