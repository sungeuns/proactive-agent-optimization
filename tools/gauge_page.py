"""Build a private merchant replay with no fetches or third-party scripts."""

import argparse
import json
from pathlib import Path

from optional import basis, basis_delivery, basis_demand
from optional import gauge_fit as edge
from optional import gauge_screen as screen
from optional import gauge_store as store
from tools.sale_times import require

HERE = Path(__file__).resolve().parent
PAGE = HERE.parent / "docs/gauge.ko.html"
SAMPLE = HERE.parent / "examples/gauge/woocommerce.json"


def compact(data):
    return json.dumps(data, ensure_ascii=False, separators=(",", ":"))


def fixture():
    stores = store.load()["shops"]
    # Treat each shop × destination as a distinct anonymous stratum.
    frames = []
    for name in ["same", *store.SCENES]:
        frame = []
        for shop in stores:
            for code in store.CODES:
                methods = shop["cases"][name]
                frame.append(
                    [
                        [
                            methods["api"]["rows"][code][sku][2],
                            methods["total"]["rows"][code][sku][2],
                            int(i % 2 == int(shop["swap"])),
                        ]
                        for i, sku in enumerate(store.SKUS)
                    ]
                )
        frames.append(frame)
    return compact({"frames": frames})


def screens():
    result = []
    for shop in screen.load()["shops"]:
        row = {a: [0, 0, 0, 0] for a in screen.ARMS}
        first = {}
        for t, c in enumerate(shop["cases"]):
            for sku, (_, _, total) in c["truth"].items():
                if total <= 10000:
                    first.setdefault(sku, t)
            for arm, keys in c["requests"]["want"].items():
                row[arm][0] += len(keys)
            for slot, _, a, b, _ in c["response"]["screen"]["runs"]:
                arm, sku = slot.split(".")
                row[arm][1] += 1
                if b - a >= 500:
                    row[arm][2] += int(t == first[sku])
                    row[arm][3] += 1
        require(len(first) == 48)
        result.append(row)
    return compact(result)


def boundaries():
    prices = []
    counts = {str(b): {m: 0 for m in edge.MODES} for b in edge.CAPS}
    for shop in edge.load()["shops"]:
        for i, sku in enumerate(store.SKUS):
            x = [c["truth"][sku][2] for c in shop["cases"]]
            prices.append([10001 + i, x])
            for b in edge.CAPS:
                if 10001 + i <= b:
                    continue
                t = next(j for j, v in enumerate(x) if v <= b)
                for slot, _, a, end, _ in shop["cases"][t]["response"]["screen"][
                    "runs"
                ]:
                    if slot.endswith(str(b) + "." + sku) and end - a >= 500:
                        counts[str(b)][slot.split(".")[0][: -len(str(b))]] += 1
    return compact([prices, counts])


def timeline():
    records = []
    for shop, reference in zip(
        basis.load()["shops"], screen.load()["shops"], strict=True
    ):
        first = set()
        for trial, ref in zip(shop["cases"], reference["cases"], strict=True):
            active = {k for k, (_, _, total) in ref["truth"].items() if total <= 10000}
            new = active - first
            first.update(active)
            calls = {
                path: len(rows) for path, (_, _, rows, _) in trial["calls"].items()
            }
            display = []
            for label, _, t, end, _ in trial["screen"]["runs"]:
                path, sku = label.split(".")
                if sku in new and end - t >= 500:
                    display.append([path, t + 500])
            records.append([calls, display])
        require(len(first) == 48)
    return compact(records)


def transport():
    evidence = basis_delivery.load()
    data = basis_demand.load()
    modes = {}
    for key in basis_delivery.MODES:
        totals = basis_demand.compare(data, key)
        counts, _ = basis_demand.aggregate(data, "waiver", key)
        modes[key] = {
            "hist": basis_delivery.aggregate(evidence, key),
            "fixed": 3 * counts["pairs"] + totals["seller"],
            "direct": totals["poll"],
            "events": totals["records"],
            "eligible": counts["hits"],
        }
    return compact(modes)


def build():
    demo = fixture()
    text = (HERE / "gauge_ui.html").read_text()
    for tag, data in (
        ("CSS", (HERE / "gauge_ui.css").read_text()),
        ("CORE", (HERE / "gauge.cjs").read_text()),
        ("JS", (HERE / "gauge_ui.js").read_text()),
        ("AUDIT", (HERE / "basis.cjs").read_text()),
        ("TRIAL", timeline()),
        ("TRANSPORT", transport()),
        ("SAMPLE", demo),
        ("SCREEN", screens()),
        ("BOUNDARIES", boundaries()),
        ("SMALL", (SAMPLE.parent / "quotes.json").read_text().strip()),
    ):
        key = "{{" + tag + "}}"
        require(
            text.count(key) == 1
            and "</script" not in data.lower()
            and "</style" not in data.lower()
        )
        text = text.replace(key, data)
    return [(PAGE, text.encode()), (SAMPLE, (demo + "\n").encode())]


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--check", action="store_true")
    args = p.parse_args()
    for path, data in build():
        require(path.resolve() == path)
        if args.check:
            require(
                path.read_bytes() == data, "Rebuild with python3 -B -m tools.gauge_page"
            )
        else:
            path.write_bytes(data)
        print(path.name, len(data), "bytes")


if __name__ == "__main__":
    main()
