"""Build an offline merchant worksheet using only released aggregates and synthetic products."""

import argparse
import json
from pathlib import Path
from statistics import median

from optional import stow_clock as expiry
from optional import stow_demand as demand
from optional import stow_frontier as frontier
from optional import stow_screen as screen
from optional import stow_store as store
from optional import stow_transfer as transfer
from tools.sale_times import require

HERE = Path(__file__).resolve().parent
PAGE = HERE.parent / "docs/stow.ko.html"


def evidence():
    history = {}
    raw = demand.load()
    limits = frontier.load()
    clock = expiry.load()
    seller = {
        k: v["often"]["policies"]["all"]["posts"]
        for k, v in demand.anchor.load()["months"].items()
    }
    seller["all"] = sum(seller.values())
    for name in ["all", *raw["months"]]:
        base = demand.totals(raw) if name == "all" else raw["months"][name]
        fine = demand.totals(limits) if name == "all" else limits["months"][name]
        spans = expiry.totals(clock) if name == "all" else clock["months"][name]
        history[name] = {
            "d": base,
            "full": seller[name],
            "f": fine,
            "prepared": {k: sum(v[:4]) for k, v in spans["items"].items()},
        }
    visits = {}
    other = transfer.load()
    for activity in ("observed", "markdown"):
        counts, records = transfer.totals(other, activity, 10)
        visits[activity] = {
            r: transfer.costs(counts, records, r, True)
            for r in ("prior", "owner", "cart")
        }
        visits[activity].update({k: counts[k] for k in ("eligible", "again", "pairs")})
    labs = store.load()
    metrics = store.metrics(labs)
    for mode, row in metrics.items():
        row["median"] = round(
            median(
                r["ns"]
                for s in labs["shops"]
                for c in s["cases"]
                for r in c["paths"][mode]
            )
            / 1e6,
            2,
        )
    cases = [c for s in screen.load()["shops"] for c in s["cases"]]
    counts = {
        m: sum(
            key.startswith(m + ".") for c in cases for key, *_ in c["screen"]["runs"]
        )
        for m in screen.ROUTES
    }
    sample = json.loads((HERE.parent / "examples/stow/public.json").read_text())
    sample["items"].sort(key=lambda r: r["sku"])
    return {
        "history": history,
        "stores": visits,
        "metrics": metrics,
        "screen": counts,
        "sample": sample,
    }


def build():
    page = (HERE / "stow_ui.html").read_text()
    for key, value in {
        "MODEL": (HERE / "stow.cjs").read_text(),
        "JS": (HERE / "stow_ui.js").read_text(),
        "CSS": (HERE / "stow_ui.css").read_text(),
        "DATA": json.dumps(evidence(), separators=(",", ":"), allow_nan=False),
    }.items():
        tag = "{{" + key + "}}"
        require(
            page.count(tag) == 1
            and "</script" not in value.lower()
            and "</style" not in value.lower()
        )
        page = page.replace(tag, value)
    return page.encode()


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--check", action="store_true")
    args = p.parse_args()
    data = build()
    require(PAGE.resolve() == PAGE)
    if args.check:
        require(PAGE.read_bytes() == data, "Run python3 -B -m tools.stow_page")
    else:
        PAGE.write_bytes(data)
    print(PAGE.name, len(data), "bytes")


if __name__ == "__main__":
    main()
