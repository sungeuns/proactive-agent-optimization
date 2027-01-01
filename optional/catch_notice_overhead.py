"""Does an installed field cost CPU even when the consumer omits it?"""

import json
import sys
from pathlib import Path
from statistics import median

from . import catch_notice_shop as lab

need, exact, digest = lab.need, lab.exact, lab.digest
PLAN = lab.ROOT / "research/catch-notice-overhead-plan.ko.md"
FILE = lab.ROOT / "results/measured/catch-notice-overhead.json"
ORDER = [
    (n, mode) for order in ("ABCD", "BADC", "ABCD") for n in (1, 100) for mode in order
]


def copies():
    replace = lab.lab.ledger.fixture.replace
    helper = lab.HELPER.read_bytes()
    key = b"'data_callback' => static function ($product) use ($approved): array {"
    probe = replace(helper, key, key + b"\n                $GLOBALS['ow_calls']++;")
    fixture = replace(
        lab.PHP.read_bytes(),
        b"$start=ow_l_now();",
        b"$GLOBALS['ow_calls']=0; $start=ow_l_now();",
    )
    fixture = replace(
        fixture,
        b"return compact('start','stop','elapsed_us','cpu_us');",
        b"return compact('start','stop','elapsed_us','cpu_us')+['calls'=>$GLOBALS['ow_calls']];",
    )
    return helper, probe, fixture


def pins():
    return {
        "base": lab.sources(),
        "runner": digest(Path(__file__).read_bytes()),
        "plan": digest(PLAN.read_bytes()),
        "copies": [digest(p) for p in copies()],
    }


def measure():
    saved = pins()
    helper, probe, fixture = copies()
    bodies, rows = {}, []
    with lab.store() as site:
        seed = site.seed_products()
        approved = {v: k for k, v in seed["ids"].items()}
        (site.lab / "approved.json").write_bytes(lab.lab.ledger.encode(approved))
        (site.lab / "view.php").write_bytes(fixture)
        for n, mode in ORDER:
            (site.lab / "notice.php").write_bytes(probe if mode in "CD" else helper)
            query = lab.lab.query(lab.SKUS[:n])
            if mode == "D":
                query += b"%2Cextensions.offerwatch_notice"
            (site.lab / "current.query").write_bytes(query)
            row = site.read("native" if mode == "A" else "notice", bodies)
            rows.append({"n": n, "mode": mode, "row": row})
    return {
        "pins": saved,
        "seed": seed,
        "bodies": bodies,
        "rows": rows,
        "versions": site.versions,
        "before": site.before,
        "after": site.after,
    }


def verify(doc):
    exact(doc["pins"], pins())
    exact(doc["before"], doc["after"])
    need(doc["before"]["orders"] == 0)
    values = {n: {mode: [] for mode in "ABCD"} for n in (1, 100)}
    seen = set()
    previous = doc["seed"]["base"] * 1000
    for (n, mode), event in zip(ORDER, doc["rows"], strict=True):
        exact((event["n"], event["mode"]), (n, mode))
        row = event["row"]
        raw = lab.body(doc, row)
        seen.add(row["body"])
        lab.check_list(raw, lab.SKUS[:n], doc["seed"], "C" if mode == "D" else "B")
        need(
            previous <= row["start"] <= row["stop"] < (doc["seed"]["base"] + 900) * 1000
        )
        previous = row["stop"]
        need(0 < row["elapsed_us"] <= row["host_us"] and row["cpu_us"] > 0)
        need(type(row["calls"]) is int)
        if mode in "AB":
            need(row["calls"] == 0)
        elif mode == "D":
            need(row["calls"] == n)
        else:
            need(0 <= row["calls"] <= n)
        values[n][mode].append(row)
    need(seen == set(doc["bodies"]))
    result = {}
    for n, modes in values.items():
        need(len({r["body"] for m in "ABC" for r in modes[m]}) == 1)
        result[n] = {
            k: {
                f: median(r[f] for r in rows)
                for f in ("calls", "host_us", "elapsed_us", "cpu_us", "bytes", "gzip")
            }
            for k, rows in modes.items()
        }
    return result


def main():
    args = sys.argv[1:]
    need(args in ([], ["--measure"], ["--replay"]))
    if args:
        need(args == ["--replay"] or not FILE.exists())
        doc = measure()
        if args == ["--measure"]:
            with FILE.open("xb") as out:
                out.write(lab.lab.ledger.encode(doc) + b"\n")
    else:
        doc = json.loads(FILE.read_bytes())
    print(verify(doc))


if __name__ == "__main__":
    main()
