"""Recheck the fresh 16 negative controls in the opposite wording order."""

from . import lantern_limit as v
from . import lantern_limit_reverse_run as run
from .lantern_limit import exact, fields, lab, number, require

NAME = "results/measured/lantern-limit-reverse.json"
PIN = "17a3019f5734dfa36e2aba2bda59dd1a0c529396786e1bef8b18101df308318b"


def load():
    p = lab.ROOT / NAME
    require(v.v.e.sha(p) == PIN, "Unexpected reverse evidence")
    d = lab.read(p)
    require(lab.h.lab.canonical(d) == p.read_bytes(), "Noncanonical evidence")
    return d


def check(doc):
    try:
        fields(
            doc,
            "writer sources setup versions catalog pages vary rows orders requests guests warm",
        )
        require(
            doc["writer"] == "limit-reverse" and doc["sources"] == run.sources(),
            "Unbound reverse run",
        )
        fixture = dict(doc, writer="limit", sources=run.BASE_SOURCES(), withheld={})
        pages, items, last = v.setup(fixture, False)
        pos = 0
        texts = run.run.inputs()
        seen = set()
        rows = []
        for n in (0, 2):
            for i in range(8):
                case = ("rewrite", n, i + 8, n, i, i % 2)
                last, row = v.trial(
                    pos, doc["rows"][pos], case, texts, pages, items, seen, last, False
                )
                exact(row["expected"], None)
                rows.append(row)
                pos += 1
        require(len(doc["rows"]) == 16, "Incomplete mirror")
        arms = [a for row in rows for a in row["arms"].values()]
        require(
            number(doc["guests"]) == 32 + sum(a["carts"] for a in arms)
            and number(doc["requests"]) == 67 + sum(a["requests"] for a in arms),
            "Traffic totals",
        )
        return rows
    except (
        ValueError,
        KeyError,
        TypeError,
        IndexError,
        StopIteration,
        AttributeError,
        OverflowError,
    ) as exc:
        raise RuntimeError("Malformed reverse evidence") from exc


def main():
    doc = load()
    rows = check(doc)
    for mode in v.MODES:
        arms = [row["arms"][mode] for row in rows]
        print(
            mode,
            "stale (row, ms)",
            [(i + 1, a["ms"]) for i, a in enumerate(arms) if a["stale"]],
            {
                k: sum(a[k] for a in arms)
                for k in ("requests", "carts", "model", "different")
            },
        )
    print({k: doc[k] for k in ("guests", "orders", "requests")})


if __name__ == "__main__":
    main()
