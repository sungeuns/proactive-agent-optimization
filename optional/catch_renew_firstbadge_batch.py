"""Verify the two WooCommerce experiments offline. No response body is retained."""

import argparse
import hashlib
import inspect
import json
from pathlib import Path

from . import catch_renew_firstbadge_batch_subset_live as extra

trial = extra.trial
auto = trial.auto
need = trial.need
N = trial.N
ROOT = trial.runtime.ROOT
RESULT = ROOT / "results/catch-renew-firstbadge-batch.json"
PIN = "da5e94ef3a7e7adc45157f5871f7b007309f489c4d5ee80f521d70015164735a"


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def sources():
    paths = [Path(x.__file__) for x in (extra, trial, auto, auto.manual, trial.runtime)]
    paths += [auto.PLUGIN, trial.runtime.HERE / "bootstrap.php"]
    paths += [
        auto.HERE / f"catch_renew_firstbadge_{k}.php"
        for k in ("manual", "auto", "batch")
    ]
    paths += [
        ROOT / f"research/catch-renew-firstbadge-batch-{tag}.ko.md"
        for tag in ("plan", "subset")
    ]
    files = {str(p.relative_to(ROOT)): digest(p.read_bytes()) for p in paths}
    fmt = trial.fmt
    files["badge_functions"] = digest(
        "".join(
            inspect.getsource(f)
            for f in (
                fmt.check,
                fmt.record,
                fmt.read,
                fmt.Reader,
                fmt.label,
                fmt.status,
                fmt.need,
                fmt.positive,
                fmt.decode,
            )
        ).encode()
    )
    return {"files": files, "packages": trial.runtime.PACKAGES}


def verify_count(row, calls, products, history):
    need(set(row) == set(trial.stats()))
    need(all(type(v) is int and v >= 0 for v in row.values()))
    need(
        row["calls"] == calls
        and row["products"] == products
        and row["history"] == history
    )
    need(row["check"] == history // 2 and row["quiet"] == history - history // 2)
    need(0 < row["gzip"] < row["raw"] and row["microseconds"] > 0)


def repeat(rows, calls, n, history):
    need(type(rows) is list and len(rows) == 3)
    for row in rows:
        verify_count(row, calls, n, history)
        need(row["raw"] == rows[0]["raw"])


def validate(doc):
    need(set(doc) == {"catalog", "subset", "sources"} and doc["sources"] == sources())
    cat, sub = doc["catalog"], doc["subset"]
    need(
        set(cat) == {"runs", "versions", "theme"}
        and set(sub) == {"versions", "theme", "all", "selected", "separate"}
    )
    need(cat["versions"] == sub["versions"] and cat["theme"] == sub["theme"])
    need(
        cat["versions"]["wordpress"] == "7.2"
        and cat["versions"]["woocommerce"] == "11.4.1"
    )
    groups = cat["runs"]
    need(len(groups) == 12 and N == 24)
    for tag, retained in (("plain", 0), ("enabled", 24), ("mixed", 22)):
        for ending, calls in (("full", 1), ("thin", 1), ("6", 4)):
            repeat(groups[tag + "_" + ending], calls, N, retained)
        need(groups[tag + "_6"][0]["raw"] == groups[tag + "_full"][0]["raw"] + 3)
        need(groups[tag + "_thin"][0]["raw"] < groups[tag + "_full"][0]["raw"])
    for tag in ("single", "single_thin", "html"):
        need(len(groups[tag]) == 1)
        verify_count(groups[tag][0], N, N, N)
    repeat(sub["all"], 1, N, N)
    keys = set(map(str, extra.DEPTHS))
    need(set(sub["selected"]) == set(sub["separate"]) == keys)
    prior = (0, 0, 0)
    for d in extra.DEPTHS:
        series = sub["selected"][str(d)]
        single = sub["separate"][str(d)]
        verify_count(single, d, d, d)
        repeat(series, 1, d, d)
        vals = tuple(single[k] for k in ("raw", "gzip", "microseconds"))
        need(all(a < b for a, b in zip(prior, vals, strict=True)))
        prior = vals
    need(sub["selected"]["24"][0]["raw"] == sub["all"][0]["raw"])
    return doc


def summarize(doc):
    r = doc["catalog"]["runs"]
    sub = doc["subset"]
    return {
        "calls": {
            k: r[k][0]["calls"] for k in ("html", "single", "enabled_6", "enabled_full")
        },
        "extra_bytes": {
            tag: {
                k: r["enabled_" + tag][0][k] - r["plain_" + tag][0][k]
                for k in ("raw", "gzip")
            }
            for tag in ("full", "thin")
        },
        "subset_gzip": {
            str(d): {
                "single_sum": sub["separate"][str(d)]["gzip"],
                "include": sub["selected"][str(d)][0]["gzip"],
                "all": sub["all"][0]["gzip"],
            }
            for d in extra.DEPTHS
        },
    }


def frozen():
    raw = RESULT.read_bytes()
    need(digest(raw) == PIN)
    return validate(json.loads(raw))


def check_paths(a, b):
    return validate(
        {
            "catalog": json.loads(a.read_bytes()),
            "subset": json.loads(b.read_bytes()),
            "sources": sources(),
        }
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repeat", type=Path, nargs=2, metavar=("CATALOG", "SUBSET"))
    options = parser.parse_args()
    data = check_paths(*options.repeat) if options.repeat else frozen()
    print(json.dumps(summarize(data), indent=2))
