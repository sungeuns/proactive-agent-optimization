"""Validate headless Chromium text after local WooCommerce guest confirmation."""

import argparse
import hashlib
import json

from tools.sale_times import require, unique

from . import tray_wire as wire

lab = wire.lab
OUT = wire.OUT.with_name("tray-display.json")
PLAN = wire.PLAN.with_name("tray-display-plan.ko.md")
PIN = "3e0710769084114181540c4badf31c94c3020e3c7a10b49dd80eb978cb7fa997"
PANELS = {
    "single": (1, None),
    "five": (5, None),
    "all": (25, None),
    "lead": (25, 5),
    "changed": (25, 5),
}
CUTS = (350, 1000, 3000, 6000, 14000)


def capture(reverse):
    with lab.store() as (ask, ids, cli):
        numbers = [ids[k] for k in lab.SKUS]
        initial = cli(numbers)
        lab.set_sale(ask)
        current = cli(numbers)
        report = {"versions": ask("versions"), "reverse": reverse, "cases": {}}
        for key in reversed(PANELS) if reverse else PANELS:
            cap, lead = PANELS[key]
            stale = key == "changed"
            lab.set_sale(ask, fee=6000 if stale else 3000)
            row = wire.run(
                ask, initial, current, 25, cap, stale, screen=True, lead=lead
            )
            report["cases"][key] = row
            print(reverse, key, *profile(row), flush=True)
        report["orders"] = ask("orders")["count"]
    return report


def profile(r):
    stamps = sorted(v[-1] for v in r["screen"]["stamps"].values())
    return (
        stamps[0] if stamps else None,
        stamps[-1] if stamps else None,
        [sum(t < cut for t in stamps) for cut in CUTS],
        r["total"],
    )


def check(data):
    require(data["plan"] == hashlib.sha256(PLAN.read_bytes()).hexdigest())
    reference = {}
    for reverse, shop in zip([False, True], data["stores"], strict=True):
        require(shop["orders"] == 0 and shop["reverse"] is reverse)
        require(
            list(shop["cases"]) == (list(reversed(PANELS)) if reverse else list(PANELS))
        )
        for k, r in shop["cases"].items():
            cap, lead = PANELS[k]
            stale = k == "changed"
            require(r["batchSize"] == cap and r["cartCount"] == 25)
            parts = []
            for i, sku in enumerate(lab.SKUS):
                if not parts or len(parts[-1][1]) == (
                    lead if len(parts) == 1 and lead else cap
                ):
                    parts.append([1, []])
                parts[-1][1].append(sku)
            require(r["checks"] == parts and len(r["wire"]) == len(parts))
            expected = [
                [1, k, str(p + 3000)] for k, p in zip(lab.SKUS, lab.PRICES, strict=True)
            ]
            require(r["reports"] == ([] if stale else expected))
            wire.transfer(r, stale)
            screen = r["screen"]
            spent = 0
            for (_, items), ms in zip(parts, r["timing"]["storeMs"], strict=True):
                spent += ms
                if not stale:
                    for sku in items:
                        require(
                            sku in screen["stamps"]
                            and spent <= screen["stamps"][sku][1] + 1
                        )
            require(
                screen["cleared"] == 0
                and set(screen["stamps"]) == set(() if stale else lab.SKUS)
            )
            for (_, sku, total), (item, value, visible) in zip(
                expected, screen["entries"], strict=True
            ):
                target = "" if stale else f"{int(total):,}원"
                require(item == sku and value == target and visible is True)
                if not stale:
                    doc, t0, t1 = screen["stamps"][sku]
                    require(
                        doc == value
                        and type(t0) is int
                        and type(t1) is int
                        and 0 <= t0 <= t1 < 14000
                    )
            require(
                r["privateBytes"]
                == sum(m["request"] + m["response"] for m in r["wire"])
            )
            require(
                r["total"]
                == r["privateBytes"] + r["publicRequest"] + r["publicResponse"]
            )
            require(reference.setdefault(k, r["total"]) == r["total"])
    return data


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--capture", action="store_true")
    args = p.parse_args()
    if args.capture:
        require(not OUT.exists())
        data = check(
            {
                "plan": hashlib.sha256(PLAN.read_bytes()).hexdigest(),
                "stores": [capture(i) for i in (False, True)],
            }
        )
        with OUT.open("x") as f:
            json.dump(data, f, separators=(",", ":"), ensure_ascii=False)
            f.write("\n")
    raw = OUT.read_bytes()
    checksum = hashlib.sha256(raw).hexdigest()
    require(args.capture or checksum == PIN)
    data = check(json.loads(raw, object_pairs_hook=unique))
    for shop in data["stores"]:
        for key, r in shop["cases"].items():
            print(key, *profile(r))
    print(checksum)


if __name__ == "__main__":
    main()
