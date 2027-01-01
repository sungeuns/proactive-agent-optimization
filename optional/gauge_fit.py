"""Repeat the complete price boundary trial with visible test cards."""

import argparse
import json
from pathlib import Path

from tools.sale_times import require, unique

from . import gauge_edges as edge
from .fold import digest

PLAN = edge.PLAN.with_name("gauge-fit-plan.ko.md")
OUT = edge.OUT.with_name("gauge-fit.json")
PIN = "9abebd228bc8beefbbaec0a15956964eb231e2231c274d952d76a4896d73119e"
MODES, CAPS = edge.MODES, edge.CAPS


def sources():
    return {
        **edge.sources(),
        **{
            p.name: digest(p)
            for p in (PLAN, edge.OUT, Path(__file__).with_suffix(".cjs"))
        },
    }


def check(data):
    require(data["sources"] == sources())
    edge.check({"sources": edge.sources(), "shops": data["shops"]})
    for shop, old in zip(data["shops"], edge.load()["shops"], strict=True):
        require(shop["browser"] == old["browser"])
        for trial, base in zip(shop["cases"], old["cases"], strict=True):
            for key in ("want", "bytes"):
                require(trial["requests"][key] == base["requests"][key])
            require(
                trial["response"]["layout"]
                == {"width": 2048, "height": 1600, "cards": 429, "outside": 0}
            )
            q = trial["requests"]
            screen = trial["response"]["screen"]
            require(q["start"] + screen["cleared"] < q["at"] + edge.DURATION)
            wanted = {f"{k}.{i}" for k, items in q["want"].items() for i in items}
            writes = screen["writes"]
            require(len(writes) == len(wanted) and {r[0] for r in writes} == wanted)


def load():
    require(digest(OUT) == PIN)
    data = json.loads(OUT.read_bytes(), object_pairs_hook=unique)
    check(data)
    return data


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--measure", action="store_true")
    if p.parse_args().measure:
        data = {
            "sources": sources(),
            "shops": [edge.session(x, fit=True) for x in (False, True)],
        }
        check(data)
        if not OUT.exists():
            with OUT.open("x") as f:
                json.dump(data, f, ensure_ascii=False, separators=(",", ":"))
        print(digest(OUT))
    else:
        print(sum(len(s["cases"]) for s in load()["shops"]), "fit trials")


if __name__ == "__main__":
    main()
