"""Measure the transfer cost of actual API projections with and without fee disclosure."""

import argparse
import json
import tempfile
import time
from pathlib import Path

from tools import bouquet as previous
from tools import packing as current
from tools.sale_times import require

from . import bouquet_live as lab
from . import packing_store as seller

REPORT = lab.kit.ROOT / "results/packing-fields.json"
FEES = {
    "free": [0, 0, 0],
    "first": [2200, 0, 0],
    "two": [2200, 1, 0],
    "all": [2200, 1, 2200],
}
QUERY = "include=10,11,12&per_page=3&_fields=id,sku,on_sale,prices,extensions"


def measure(publish):
    with (
        tempfile.TemporaryDirectory(dir="/tmp") as tmp,
        seller.store(publish=publish) as (call, change, read, assign),
        seller.base.guard.server(Path(tmp), call) as private,
        lab.collection(Path(tmp) / "products", lambda: read(QUERY), QUERY) as public,
    ):
        start = int(time.time())
        policy = lab.grant(start * 1000, "plain")
        policy.update(times=[start + 6], until=start + 160, lead=15)
        clients = {"ordinary": previous}
        if publish:
            clients["packing"] = current

        def home(case, method):
            return Path(tmp) / (case + "-" + method)

        def network(origin):
            return previous.Lab(origin, public + private)

        change([[i, None, None, None] for i in lab.KEYS])
        for case in FEES:
            for key, client in clients.items():
                client.begin(home(case, key), policy)
        lab.wait((start + 3) * 1000)
        change([[i, start + 3, start + 155, 97500] for i in lab.KEYS])
        lab.wait((start + 6) * 1000)
        result = {}
        for name, fees in FEES.items():
            require(assign(fees) == fees)
            products = read(QUERY)
            require(len(products) == 3)
            for product in products:
                require(
                    set(product) == {"id", "sku", "on_sale", "prices", "extensions"}
                )
                ext = product["extensions"]
                require((current.FIELD in ext) == publish)
                if publish:
                    require(ext[current.FIELD] == {"packing": fees[product["id"] - 10]})
            entry = result[name] = {
                "actual": [call(f"cart:{i}")["total"] for i in lab.KEYS]
            }
            for key, client in clients.items():
                result_tick = client.tick(home(name, key), network)
                require(client.tick(home(name, key), network)["state"] == "done")
                entry[key] = {
                    "outcome": result_tick["state"],
                    "shown": [a["sku"] for a in result_tick["alerts"]],
                    "body": [r[3] for r in result_tick["traffic"]],
                    "status": [r[2] for r in result_tick["traffic"]],
                }
        return result


def check(data):
    require(set(data) == {"off", "on"})
    summary = {}
    for env, methods in [("off", ("ordinary",)), ("on", ("ordinary", "packing"))]:
        require(set(data[env]) == set(FEES))
        for key in methods:
            counts = {
                "http": 0,
                "bytes": 0,
                "selected": 0,
                "carts": 0,
                "product_bytes": 0,
            }
            for name, fees in FEES.items():
                row = data[env][name]
                require(set(row) == {"actual", *methods})
                require(row["actual"] == [100000 + f for f in fees])
                rec = row[key]
                require(set(rec) == {"outcome", "shown", "body", "status"})
                i = (
                    0
                    if key == "ordinary"
                    else next((i for i, f in enumerate(fees) if f == 0), None)
                )
                ok = i is not None and fees[i] == 0
                expected = [200, 200, 200]
                if i is not None:
                    expected.append(201)
                if ok:
                    expected.append(200)
                require(
                    rec["status"] == expected
                    and rec["outcome"]
                    == ("checked" if ok else "empty" if i is None else "above")
                )
                require(rec["shown"] == (["LEAD-" + "ABC"[i]] if ok else []))
                require(
                    len(rec["body"]) == len(expected)
                    and all(
                        type(v) is int and 0 < v <= lab.c.LIMIT for v in rec["body"]
                    )
                )
                if env == "on":
                    require(
                        rec["body"][0]
                        == row["ordinary"]["body"][0]
                        > data["off"][name]["ordinary"]["body"][0]
                    )
                    if key == "ordinary":
                        require(
                            all(
                                a > b
                                for a, b in zip(
                                    rec["body"],
                                    data["off"][name][key]["body"],
                                    strict=True,
                                )
                            )
                        )
                counts["http"] += len(expected)
                counts["bytes"] += sum(rec["body"])
                counts["product_bytes"] += rec["body"][0]
                counts["carts"] += 1
                counts["selected"] += int(ok)
            summary[env + "-" + key] = counts
    return summary


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--measure", action="store_true")
    fresh = cli.parse_args().measure
    data = (
        {"off": measure(False), "on": measure(True)}
        if fresh
        else json.loads(REPORT.read_bytes())
    )
    print(check(data))
    if fresh:
        require(REPORT.resolve() == REPORT)
        REPORT.write_bytes(lab.c.compact(data) + b"\n")
