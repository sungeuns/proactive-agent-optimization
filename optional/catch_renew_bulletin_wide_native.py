"""Reconstruct the measured 300-row, full catalog, and all-sale replies."""

import json
from hashlib import sha256

from . import catch_renew_bulletin_wide_native_trial as trial
from .catch_renew_bulletin_native import ROOT, base, need, regular, same, signature

RAW = ROOT / "results/measured/catch-renew-bulletin-wide-native.json"
OUT = RAW.parent.parent / RAW.name
PIN = "c07db09d19d797effb823cc992eb77902ce6f11db4628f4e078f51b4e533fa58"


def rows(ids, t, n):
    output = []
    for index, id_ in enumerate(ids):
        row = regular(index, id_)
        if index < n:
            group = sum(index >= lim for lim in [300, 301, 600])
            row[3] = 95000 - group
            row[6:] = [row[3], t - 600 + group, t + 7200]
        output.append(row)
    return output


def verify_stage(data, k, ids, t):
    n = [300, 301, 600, 1000][k]
    same([data["count"], data["emptySessions"]], [n, True])
    catalog = rows(ids, t, n)
    sales = catalog[:n]
    first = sorted(sorted(sales, key=lambda r: (-r[7], r[0]))[:300])
    plans = {
        "capped": [first, catalog] if n > 300 else [first],
        "catalog": [catalog],
        "wide": [sales],
    }
    result = {}
    arms = ["capped", "catalog", "wide"]
    need(len(data["traces"]) == 9)
    for i, record in enumerate(data["traces"]):
        client, j = divmod(i, 3)
        arm = arms[(client + j + k) % 3]
        same([record["client"], record["arm"]], [client, arm])
        stats = result.setdefault(
            arm,
            {
                "gets": 0,
                "bodyBytes": 0,
                "rows": 0,
                "phpCpuUs": 0,
                "sql": 0,
                "wallUs": 0,
            },
        )
        for z, (e, items) in enumerate(zip(record["events"], plans[arm], strict=True)):
            expect_more = n > 300 and arm == "capped" and z == 0
            path = "catalog" if z or arm == "catalog" else "bulletin"
            same(
                [e["digest"], e["rows"], e["path"]],
                [signature(items), len(items), path],
            )
            same(
                [e["code"], e["private"], e["more"], e["next"], e["noStore"], e["v"]],
                [200, 0, expect_more, None, True, 1],
            )
            need(t <= e["at"] < t + 7200 and type(e["at"]) is int)
            calls, start, sql, cpu = e["metrics"]
            need(
                all(
                    type(v) is int and v > 0
                    for v in [e["bytes"], e["us"], *e["metrics"]]
                )
            )
            need(calls == 1 and sql >= start)
            stats["gets"] += 1
            stats["bodyBytes"] += e["bytes"]
            stats["rows"] += len(items)
            stats["phpCpuUs"] += cpu
            stats["sql"] += sql
            stats["wallUs"] += e["us"]
    return {arm: result[arm] for arm in arms}


def derive(data):
    same(data["inputs"], trial.pins())
    same(data["packages"], base.runtime.PACKAGES)
    versions = data["versions"]
    same(
        [versions["wordpress"], versions["woocommerce"], versions["timezone"]],
        ["7.2", "11.4.1", "Asia/Seoul"],
    )
    ids = data["ids"]
    need(
        len(ids) == 1000
        and sorted(set(ids)) == ids
        and all(type(i) is int and i > 0 for i in ids)
    )
    need(len(data["stages"]) == 4)
    return {
        "source": PIN,
        "versions": versions,
        "products": 1000,
        "clients": 3,
        "cost": {
            str(stage["count"]): verify_stage(stage, k, ids, data["base"])
            for k, stage in enumerate(data["stages"])
        },
    }


def check():
    raw = RAW.read_bytes()
    need(sha256(raw).hexdigest() == PIN)
    obj = derive(json.loads(raw))
    same(obj, json.loads(OUT.read_bytes()))
    return obj


if __name__ == "__main__":
    summary = check()
    print("Bulletin direct sales vs. 300-row with fallback vs. catalog matched")
    print(
        "Body bytes",
        [
            (n, [v["bodyBytes"] for v in arms.values()])
            for n, arms in summary["cost"].items()
        ],
    )
