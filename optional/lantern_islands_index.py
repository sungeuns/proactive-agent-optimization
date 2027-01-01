"""Compare the same SQLite watches across paired guest requests."""

import argparse

from . import lantern_islands_index_run as exp
from . import lantern_islands_many as m

NAME = "results/measured/lantern-islands-index.json"
PIN = "ed0df292dec2572c6041113e1d13c53952c792bf9798e37eb7295eb4dd68824a"


def load():
    file = m.lab.ROOT / NAME
    m.require(m.e.sha(file) == PIN, "Unexpected evidence")
    data = m.lab.read(file)
    m.require(m.lab.h.lab.canonical(data) == file.read_bytes(), "Noncanonical evidence")
    return data


def check(doc):
    runs = m.series(doc, "islands-index", exp.sources(), exp.CASES)
    for scores, row in zip(runs, doc["rows"], strict=True):
        if "indexed" not in scores:
            continue
        arms = row["arms"]
        a, b = arms["indexed"], arms["bulk"]
        m.require(
            a["reads"][0]["data"] == b["reads"][0]["data"]
            and a["outcomes"] == b["outcomes"]
            and a["repeat"] == b["repeat"],
            "Different responses or decisions",
        )
        for key in ("old", "static"):
            m.require(
                arms[key]["outcomes"] == a["outcomes"], "Wrong reference decisions"
            )
    return runs


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rerun", action="store_true")
    doc = exp.measure() if parser.parse_args().rerun else load()
    for (n, _), scores in zip(exp.CASES, check(doc), strict=True):
        print(
            n, {k: (v["elapsed"], v["requests"], v["wire"]) for k, v in scores.items()}
        )
    print(doc["requests"], "HTTP", doc["orders"], "orders")


if __name__ == "__main__":
    main()
