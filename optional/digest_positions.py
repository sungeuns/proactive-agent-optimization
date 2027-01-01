"""Walk every target position and priority under the frozen bulletin conditions."""

import json
from collections import Counter

from pao.core import require
from tools import digest

from .digest_panel import KEYS, ROOT, SKU, choose, group, layout, publication

OUT = ROOT / "results/digest-positions.json"


def run(size, caps):
    results = {str(cap): {k: Counter() for k in KEYS} for cap in caps}
    for pos in range(size):
        cases = [("walk", size, 0, pos, i) for i in range(4)]
        doc = publication(cases[0], 1896932400)
        views = [group(case)[1] for case in cases]
        rendered = {k: digest.render(doc, k) for k in digest.FORMATS}
        for cap in caps:
            bins = results[str(cap)]
            parsed = {k: digest.inspect(body, k, cap) for k, body in rendered.items()}
            for k in KEYS:
                visible = parsed[layout(k)]
                if k == "direct":
                    visible = {}
                if k == "local":
                    visible = dict(doc["offers"])
                for watch in views:
                    candidate = choose(k, visible, watch)
                    bins[k]["cases"] += 1
                    bins[k]["target_visible"] += int(SKU in visible)
                    bins[k]["picked"] += int(candidate == SKU)
                    bins[k]["other"] += int(candidate is not None and candidate != SKU)
                    bins[k]["idle"] += int(candidate is None)
    for r in results.values():
        for item in r.values():
            require(
                item["cases"]
                == 4 * size
                == item["picked"] + item["other"] + item["idle"]
            )
    return results


def study():
    return {str(size): run(size, [4000, 20000, 200000]) for size in [48, 384]}


if __name__ == "__main__":
    all_cases = study()
    for size, rows in all_cases.items():
        for cap, methods in rows.items():
            print(size, cap, {k: v["picked"] for k, v in methods.items()})
    OUT.write_text(json.dumps(all_cases, indent=2) + "\n")
