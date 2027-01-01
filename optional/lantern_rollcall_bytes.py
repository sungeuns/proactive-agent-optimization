"""Post hoc sensitivity to compressing each response independently; no header estimate from the lab."""

import gzip
import zlib

from . import lantern_rollcall_trial as trial


def totals(bodies):
    raw = gz = smaller = 0
    for body in bodies:
        size = len(body)
        compressed = len(gzip.compress(body, compresslevel=6, mtime=0))
        raw += size
        gz += compressed
        smaller += min(size, compressed)
    return {
        "count": len(bodies),
        "raw": raw,
        "gzip": gz,
        "smaller": smaller,
        "plus256": smaller + 256 * len(bodies),
    }


def report():
    doc = trial.load(again=True)
    scores = trial.verify(doc, True)
    case = doc["cases"][0]
    report = {}
    for mode, score in scores.items():
        if mode in trial.MODES[:2]:
            boards = [trial.canonical(m[1][mode]["rows"])[:-1] for m in case["bulk"]]
        elif mode in trial.MODES[3:]:
            boards = [s["receipts"][mode][1].encode() for s in case["stages"]]
        else:
            boards = []
        products = []
        for group in case["reads"][1:]:
            by_sku = {p["sku"]: p for p in group["pages"][1]}
            for user in group["users"]:
                arm, sku = user["db"]["key"].split("-")
                if arm == mode:
                    products.append(trial.run.build(by_sku[sku]))
        listing = totals(boards)
        combined = totals(boards + products)
        trial.exact(
            [listing["raw"], combined["raw"], len(products), len(boards)],
            [score["list_body"], score["body"], score["products"], score["boards"]],
        )
        report[mode] = {"listing": listing, "combined": combined}
    return report


if __name__ == "__main__":
    print("zlib", zlib.ZLIB_RUNTIME_VERSION)
    for mode, summary in report().items():
        print(mode, summary)
