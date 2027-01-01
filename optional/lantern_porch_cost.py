"""Compare response bodies with the same coding. No HTTP or credentials for replay."""

from . import lantern_porch as study
from . import lantern_porch_cost_run as exp
from .lantern_wave import base, exact, fields, number, require, scale

NAME = "results/measured/lantern-porch-cost.json"
PIN = "90feeb46120a85436a81f43cbf486f81a90f3b7eaa65975fca5331e3e618a35d"
KEYS = ("cart", "page")


def load():
    return study.p.w.evidence(NAME, PIN)


def check_sizes(sizes):
    require(
        type(sizes) is list and len(sizes) == 4, "Expected plain and three gzip sizes"
    )
    require(all(0 < number(v) < number(sizes[0]) for v in sizes[1:]), "Invalid size")


def trial(row, i, kind, items, last, seen):
    fields(row, "kind stock source cap changed check reset drop pairs")
    exact(row["kind"], kind)
    last = study.inventory(row["stock"], items, last, "base", "base")
    offer = row["source"]
    code = offer["code"]
    last = base.coupon(offer, items, (study.p.w.CATALOG, 0), last, seen=seen)
    pairs = row["pairs"]
    require(type(pairs) is list and len(pairs) == 4, "Missing pair")
    for n, pair in enumerate(pairs):
        fields(pair, "first order opened")
        for name in ("first", "opened"):
            fields(pair[name], "cart page")
        exact(pair["order"], list(KEYS if (i + n) % 2 == 0 else reversed(KEYS)))
        for key in pair["order"]:
            last, total = scale.invoice(pair["first"][key], offer, study.p.w.PAIR, last)
            exact(total, 297700)
    if kind == "cap":
        last = base.coupon(
            row["cap"], items, (study.p.w.CATALOG, 2), last, original=offer
        )
    else:
        exact(row["cap"], None)
    last = study.inventory(
        row["changed"],
        items,
        last,
        kind if kind in ("rise", "fall", "one", "none") else "read",
        kind,
    )
    cart = study.values(kind, code, True)
    measurements = []
    for pair in pairs:
        record = pair["opened"]
        for key in pair["order"]:
            entry = record[key]
            check_sizes(entry["sizes"])
            obs = entry["response"]
            if key == "page":
                fields(entry, "sizes response")
                last = study.server(obs, last, kind, cart)
                exact(entry["sizes"][0], obs["bytes"])
            else:
                fields(entry, "sizes response destination")
                exact(entry["destination"], True)
                last = study.desk.snapshot(obs, items, last, code, kind, "cart")
                exact(obs["bill"]["calls"], 1)
        direct = record["cart"]["response"]
        call = record["page"]["response"]["calls"][1]
        exact(
            [int(call["total"]), int(call["shipping"]), call["errors"], call["lines"]],
            [
                direct["totals"][-1],
                direct["totals"][2],
                direct["errors"],
                [[line[1], line[2], str(line[-1])] for line in direct["lines"]],
            ],
        )
        measurements.append(
            (
                record["cart"]["sizes"],
                record["page"]["sizes"],
                direct["checked"] is not None and direct["checked"] <= 297700,
            )
        )
    last = study.inventory(row["check"], items, last, "read", kind)
    last = study.inventory(row["reset"], items, last, "base", "base")
    last = scale.control(row["drop"], "drop", last)
    require(last < offer["end"] * 1000, "Expired offer")
    return last, measurements


def check(doc):
    try:
        _, items, last = study.p.w.setup(doc, "porch-cost", exp.sources())
        exact(doc["guests"], 48)
        exact(doc["requests"], 3 + 48 * 3)
        seen = set()
        result = []
        for i, (row, kind) in enumerate(
            zip(doc["rows"], study.CASES[:-1], strict=True)
        ):
            last, pairs = trial(row, i, kind, items, last, seen)
            result.extend(pairs)
        return result
    except (
        KeyError,
        IndexError,
        TypeError,
        ValueError,
        AttributeError,
        OverflowError,
    ) as exc:
        raise RuntimeError("Malformed cost evidence") from exc


def summary(rows, index=2):
    cart = sum(d[index] for d, _, _ in rows)
    pages = sorted(h[index] for _, h, _ in rows)
    total = sum(pages)
    selected = sum(h[index] for _, h, ok in rows if ok)
    ratios = [h[index] / d[index] for d, h, _ in rows]
    return {
        "cart": cart,
        "page": total,
        "sorted": pages,
        "ratio": total / cart,
        "range": [min(ratios), max(ratios)],
        "qualified": sum(ok for _, _, ok in rows),
        "qualified_bytes": selected,
        "combined_ratio": total / (cart + selected),
        "always_adds_pct": 100 * cart / total,
    }


if __name__ == "__main__":
    rows = check(load())
    for i, label in enumerate(("plain", "gzip1", "gzip6", "gzip9")):
        print(label, {k: v for k, v in summary(rows, i).items() if k != "sorted"})
