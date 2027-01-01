"""Rebuild the expected public rows and audit sanitized HTTP and database metrics offline."""

import json
from hashlib import sha256

from . import catch_renew_bulletin_native_trial as trial
from .catch_renew_bulletin_native_live import ROOT, base, need

OUT = ROOT / "results/catch-renew-bulletin-native.json"
RAW = OUT.parent / "measured" / OUT.name
PIN = "268dfc7b05b30345bd357f4282356330c5a61b7782af17f8c9e9997abe29a031"


def same(a, b):
    need(
        json.dumps(a, sort_keys=True, allow_nan=False)
        == json.dumps(b, sort_keys=True, allow_nan=False)
    )


def regular(i, pid, fee=5000):
    return [pid, f"CL-{i + 1:02d}", 120000, 120000, fee, True, None, None, None]


def product(p, id, price, stock=True):
    q = p["prices"]
    same([p["id"], p["sku"], p["is_in_stock"]], [id, "CL-01", stock])
    same(
        [
            q["price"],
            q["regular_price"],
            q["sale_price"],
            q["currency_code"],
            q["currency_minor_unit"],
        ],
        [str(price), "120000", str(price), "KRW", 0],
    )


def check_edge(data):
    t, pids = data["at"], data["ids"]
    need(len(pids) == 4 and sorted(set(pids)) == pids)
    first = pids[0]
    rows = [regular(i, pid) for i, pid in enumerate(pids)]
    result = []
    for step, check in zip([-2, 0, 1, 3, 6, 8], data["steps"], strict=True):
        sec = t + step
        same(step, check["step"])
        need(sec * 1000 + 34 <= check["begin"] < (sec + 1) * 1000)
        prev = check["begin"]
        for ts, size, _ in check["rows"]:
            need(prev <= ts < (sec + 1) * 1000 and size > 0)
            prev = ts
        active = step in {0, 1, 3}
        settled = step in {1, 3}
        price = 95000 if active else 120000
        same(check["stored"], 95000 if settled else 120000)
        detail, filtered, notice, catalog = (r[-1] for r in check["rows"])
        product(detail, first, price)
        same(len(filtered), int(settled))
        if settled:
            product(filtered[0], first, price)
        head = (
            [first, "CL-01", 120000, 95000, 5000, True, 95000, t, t + 5]
            if active
            else rows[0]
        )
        public = {"v": 1, "at": sec, "next": t if step < 0 else None, "more": False}
        same(catalog, public | {"items": [head, *rows[1:]]})
        same(notice, public | {"items": [head] if active else []})
        result.append(
            {
                "step": step,
                "stored": check["stored"],
                "product": price,
                "productSale": int(detail["prices"]["sale_price"]),
                "filteredRows": len(filtered),
                "bulletinRows": len(notice["items"]),
                "next": notice["next"],
                "doneMs": [r[0] - sec * 1000 for r in check["rows"]],
            }
        )
    notice, catalog, wide, narrow = data["after"]
    same(wide, narrow)
    same(len(wide), 1)
    product(wide[0], first, 95000, False)
    updated = [first, "CL-01", 120000, 95000, 5001, False, 95000, t, t + 300]
    for doc, items in (
        (notice, [updated]),
        (catalog, [updated, regular(2, pids[2], 5001), regular(3, pids[3], 5001)]),
    ):
        need(t + 8 <= doc["at"] < t + 120)
        same(
            doc,
            {"v": 1, "at": doc["at"], "next": t + 120, "more": False, "items": items},
        )
    return result


def expected_rows(t, pids, count):
    rows = []
    for i, pid in enumerate(pids):
        row = regular(i, pid)
        if i < count:
            stage = next(j for j, n in enumerate([0, 3, 100, 300, 301, 600]) if i < n)
            row[3] = 95000 - stage
            row[6:] = [row[3], t - 600 + stage, t + 7200]
        rows.append(row)
    return rows


def signature(rows):
    return sha256(
        json.dumps(rows, separators=(",", ":"), allow_nan=False).encode()
    ).hexdigest()


def check_cost(cost):
    ids = cost["ids"]
    need(
        len(ids) == 1000
        and sorted(set(ids)) == ids
        and all(type(pid) is int and pid > 0 for pid in ids)
    )
    same(cost["guards"], [404, 404])
    t = cost["base"]
    report = {}
    arms = ["all", "filtered", "catalog", "bulletin"]
    for j, (stage, n) in enumerate(
        zip(cost["stages"], [0, 3, 100, 300, 301, 600], strict=True)
    ):
        same([stage["count"], stage["emptySessions"]], [n, True])
        rows = expected_rows(t, ids, n)
        active = rows[:n]
        chosen = sorted(sorted(active, key=lambda r: (-r[7], r[0]))[:300])
        native = [r[:4] + [r[5]] for r in rows]
        expected = {
            "all": [native[k : k + 100] for k in range(0, 1000, 100)],
            "filtered": [native[:n][k : k + 100] for k in range(0, n, 100)] or [[]],
            "catalog": [rows],
            "bulletin": [chosen, rows] if n > 300 else [chosen],
        }
        need(len(stage["traces"]) == 12)
        totals = {
            arm: {
                "gets": 0,
                "bodyBytes": 0,
                "sql": 0,
                "phpCpuUs": 0,
                "wallUs": 0,
                "privateHeaders": 0,
            }
            for arm in arms
        }
        for idx, sample in enumerate(stage["traces"]):
            client, pos = divmod(idx, 4)
            arm = arms[(client + pos + j) % 4]
            same([sample["arm"], sample["client"]], [arm, client])
            for k, (e, actual) in enumerate(
                zip(sample["events"], expected[arm], strict=True)
            ):
                same([e["rows"], e["digest"]], [len(actual), signature(actual)])
                same([e["code"], e["private"]], [200, 0])
                if arm in ("all", "filtered"):
                    same(e["path"], "store")
                    need(
                        e["pages"] == len(expected[arm])
                        or (n == 0 and arm == "filtered" and e["pages"] == 0)
                    )
                    if actual:
                        need(
                            set(e["priceFields"])
                            >= {"price", "regular_price", "sale_price"}
                        )
                else:
                    need(type(e["at"]) is int and t <= e["at"] < t + 1800)
                    short = arm == "bulletin" and k == 0
                    same(
                        [e["v"], e["path"], e["next"], e["more"], e["noStore"]],
                        [
                            1,
                            "bulletin" if short else "catalog",
                            t + 1800,
                            short and n > 300,
                            True,
                        ],
                    )
                calls, bootstrap, queries, cpu = e["metrics"]
                need(
                    all(
                        type(x) is int and x > 0
                        for x in [e["us"], e["bytes"], *e["metrics"]]
                    )
                )
                need(calls == 1 and queries >= bootstrap)
                total = totals[arm]
                total["gets"] += 1
                total["bodyBytes"] += e["bytes"]
                total["sql"] += queries
                total["phpCpuUs"] += cpu
                total["wallUs"] += e["us"]
        report[str(n)] = totals
    return report


def derive(data):
    same(data["inputs"], trial.pins())
    same(data["packages"], base.runtime.PACKAGES)
    versions = data["cost"]["versions"]
    same(
        [versions["wordpress"], versions["woocommerce"], versions["timezone"]],
        ["7.2", "11.4.1", "Asia/Seoul"],
    )
    return {
        "source": PIN,
        "versions": versions,
        "products": 1000,
        "clients": 3,
        "edge": check_edge(data["edge"]),
        "cost": check_cost(data["cost"]),
    }


def check():
    raw = RAW.read_bytes()
    need(sha256(raw).hexdigest() == PIN)
    summary = derive(json.loads(raw))
    same(summary, json.loads(OUT.read_bytes()))
    return summary


if __name__ == "__main__":
    summary = check()
    print(
        "Bulletin HTTP: four routes, 1000 products, 3 passes, 6 sale counts, 6 boundary samples"
    )
    print(
        "Body bytes",
        [
            (n, [arm["bodyBytes"] for arm in arms.values()])
            for n, arms in summary["cost"].items()
        ],
    )
