"""Paired trial of native catalog exports vs the actual anonymous Store API cart."""

import argparse
import csv
import hashlib
import io
import json
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from unittest.mock import patch
from zoneinfo import ZoneInfo

from tools.sale_times import require

from .woo import runtime

REPORT = runtime.ROOT / "results/lead-woo.json"
BEFORE = REPORT.with_name("lead-woo-before.csv")
SALE = REPORT.with_name("lead-woo-sale.csv")
SMALL = REPORT.with_name("lead-woo-small.csv")
PRICES = {
    "LEAD-A": 111000,
    "LEAD-B": 111000,
    "LEAD-C": 102000,
    "LEAD-D": 97000,
    "LEAD-E": 100000,
    "LEAD-FUTURE": 111000,
    "LEAD-EXPIRED": 111000,
    "LEAD-OUT": 112000,
    "LEAD-BACK": 96000,
    "LEAD-TAX": 96000,
    "LEAD-HIDDEN": 95000,
    "LEAD-DRAFT": 95000,
    "LEAD-PRIV": 95000,
    "LEAD-PASS": 95000,
    "LEAD-MISS": 95000,
    "LEAD-QTY": 96000,
    "LEAD-VIRT": 95000,
    "LEAD-EDGE": 111000,
    "000719": 96000,
    "LEAD-OPEN": 111000,
    "LEAD-END": 111000,
    "LEAD-START": 111000,
    "LEAD-NAME": 97000,
    "LEAD-SWAP": 97000,
}
ROLE = """
if (is_file($dir.'/lead-fee.flag')) {
    add_action('woocommerce_cart_calculate_fees',static function($cart){
        $cart->add_fee('Synthetic packing',2200,false);
    });
}
if ($role==='lead_woo') {require __DIR__.'/../lead_woo.php';exit(1);}
"""


@contextmanager
def shop():
    original = runtime.HERE
    source = (original / "bootstrap.php").read_text()
    marker = "if ($role==='store_return')"
    require(source.count(marker) == 1)
    source = source.replace(marker, ROLE + marker).replace(
        "__DIR__", "'" + str(original).replace("'", "\\'") + "'"
    )
    with (
        tempfile.TemporaryDirectory(dir="/tmp") as tmp,
        patch.object(runtime, "HERE", Path(tmp)),
    ):
        (Path(tmp) / "bootstrap.php").write_text(source)
        with runtime.store(zone="Asia/Seoul", bytecode=True) as ask:
            items = [
                {
                    "sku": k,
                    "price": price,
                    "taxable": k == "LEAD-TAX",
                    "virtual": k == "LEAD-VIRT",
                }
                for k, price in PRICES.items()
            ]
            ids = ask("seed", items=items, cost=4000, threshold=100000)["ids"]
            actor = ask("lead_woo", op="prepare")
            yield ask, ids, actor


def export(ask, path=None, small=False, *, edge=False):
    reply = ask("lead_woo", op="export", small=small)
    raw = reply.pop("csv").encode()
    require(
        len(raw) == reply["bytes"]
        and hashlib.sha256(raw).hexdigest() == reply["sha256"]
    )
    if path:
        path.write_bytes(raw)
    if edge:
        catalog = csv.DictReader(
            io.StringIO(raw.decode("utf-8-sig"), newline=""), strict=True
        )
        target = next(row for row in catalog if row["ID"] == "27")
        reply["row"] = {key: target[key] for key in SELECTED}
    return reply


def now():
    return time.time_ns() // 1000000


def measure():
    with shop() as (ask, ids, actor), ThreadPoolExecutor(max_workers=4) as pool:
        require(list(ids.values()) == list(range(10, 38)))
        phases = {}
        data = {
            "versions": ask("versions"),
            "ids": ids,
            "actor": actor,
            "phases": phases,
        }

        def cart(pid):
            start = now()
            result = ask("lead_woo", op="cart", id=pid)
            return {"start": start, "finish": now(), "cart": result}

        def phase(name, path=None):
            print(name, flush=True)
            record = phases[name] = {
                "export": export(ask, path),
                "guest": ask("lead_woo", op="guest"),
            }
            if name in ("before", "sale"):
                record["stored"] = ask("lead_woo", op="stored")
            record["carts"] = {
                str(pid): check
                for pid, check in zip(
                    ids.values(), pool.map(cart, ids.values()), strict=True
                )
            }
            for pid in (10, 11, 12, 13, 14, 15, 16, 19, 23, 36):
                print(pid, record["carts"][str(pid)]["cart"].get("total"), end=" ")
            print(record["export"], flush=True)

        phase("before", BEFORE)
        data["sale"] = ask("lead_woo", op="sale")
        phase("sale", SALE)
        data["small"] = export(ask, SMALL, True)
        data["shipping"] = ask("terms", cost=2500, threshold=100000)
        phase("shipping")
        data["fee"] = ask("lead_woo", op="fee-on")
        phase("fee")
        require(ask("lead_woo", op="fee-off")["fee"] == 0)
        data["controls"] = {}
        for action in ("unlock", "jpy"):
            ask("lead_woo", op=action)
            d = data["controls"][action] = {
                "export": export(ask),
                "guest": ask("lead_woo", op="guest"),
                "cart": cart(23 if action == "unlock" else 10),
            }
            print(action, d["export"], d["cart"], flush=True)
        ask("lead_woo", op="krw")
        data["window"] = ask("lead_woo", op="edge")
        data["edge"] = {}
        for label, due in (
            ("before", 0),
            ("during", data["window"]["start"] + 0.1),
            ("end_second", data["window"]["end"] + 0.1),
            ("after", data["window"]["end"] + 1.25),
        ):
            time.sleep(max(0, due - time.time()))
            c = pool.submit(cart, 27)
            sample = pool.submit(export, ask, edge=True)
            live = ask("lead_woo", op="guest")
            obs = data["edge"][label] = {
                "export": sample.result(),
                "guest": live["items"]["27"],
                **c.result(),
            }
            print(label, obs, flush=True)
        data["orders"] = ask("orders")["count"]
        return data


# Explicit synthetic consent excludes private, backordered, virtual, variable,
# taxable and re-keyed rows. No guess about publication from the CSV alone.
APPROVED = (*range(10, 17), 25, *range(27, 33))
LIMIT = 100000
PHASES = ("before", "sale", "shipping", "fee")
SELECTED = (
    "ID",
    "Type",
    "SKU",
    "Published",
    "Visibility in catalog",
    "Date sale price starts",
    "Date sale price ends",
    "Tax status",
    "In stock?",
    "Stock",
    "Backorders allowed?",
    "Sale price",
    "Regular price",
    "Shipping class",
    "Parent",
)


def rows(path, proof):
    raw = path.read_bytes()
    require(raw.startswith(b"\xef\xbb\xbf") and len(raw) == proof["bytes"])
    require(hashlib.sha256(raw).hexdigest() == proof["sha256"])
    reader = csv.DictReader(
        io.StringIO(raw.decode("utf-8-sig"), newline=""), strict=True
    )
    fields = reader.fieldnames
    require(len(fields) == len(set(fields)) and set(SELECTED) <= set(fields))
    catalog = {}
    for row in reader:
        require(None not in row and None not in row.values())
        require(row["ID"] not in catalog)
        catalog[row["ID"]] = row
    return catalog


def epoch(cell):
    if not cell:
        return None
    return int(
        datetime.strptime(cell, "%Y-%m-%d %H:%M:%S")
        .replace(tzinfo=ZoneInfo("Asia/Seoul"))
        .timestamp()
    )


def verify_rows(catalog, stored):
    require(set(catalog) == set(stored) == {str(i) for i in range(10, 38)})
    for key, row in catalog.items():
        p = stored[key]
        require(row["Type"].split(",")[0] == p["type"] and row["SKU"] == p["sku"])
        require(
            row["Parent"] == (stored[str(p["parent"])]["sku"] if p["parent"] else "")
        )
        require(row["Regular price"] == p["regular"] and row["Sale price"] == p["sale"])
        require(epoch(row["Date sale price starts"]) == p["from"])
        require(epoch(row["Date sale price ends"]) == p["to"])
        require(
            row["Published"]
            == {"publish": "1", "draft": "-1", "private": "0"}[p["status"]]
        )
        require(
            row["In stock?"]
            == {"instock": "1", "outofstock": "0", "onbackorder": "backorder"}[
                p["stock_status"]
            ]
        )
        require(row["Stock"] == ("" if p["stock"] is None else str(p["stock"])))


def predictions(row, at, phase):
    """Ablate information one field group at a time. Only fixture-specific KR terms."""
    require(row["Type"] == "simple" and row["Published"] == "1" and row["SKU"])
    require(row["Tax status"] == "none" and row["Visibility in catalog"] == "visible")
    require(
        row["In stock?"] == "1"
        and row["Stock"] in ("", "1")
        and row["Backorders allowed?"] == "0"
    )
    regular = int(row["Regular price"])
    advertised = int(row["Sale price"] or regular)
    start, end = (
        epoch(row["Date sale price starts"]),
        epoch(row["Date sale price ends"]),
    )
    require(not end or abs(at - end) > 60)
    price = regular if ((start and at < start) or (end and at >= end)) else advertised
    tariff = 4000 if phase in ("before", "sale") else 2500
    plus_rate = price + (tariff if price < LIMIT else 0)
    return {
        "sale_cell": advertised,
        "window": price,
        "original_rate": price + (4000 if price < LIMIT else 0),
        "current_rate": plus_rate,
        "all_known": plus_rate + (2200 if phase == "fee" else 0),
    }


def grade(data):
    phases = data["phases"]
    require(data["orders"] == 0 and data["versions"]["timezone"] == "Asia/Seoul")
    require(
        data["actor"]
        == {
            "role": ["shop_manager"],
            "locale": "en_US",
            "export": True,
            "edit_products": True,
        }
    )
    require(list(phases) == list(PHASES))
    catalogs = {}
    for phase, path in (("before", BEFORE), ("sale", SALE)):
        catalog = rows(path, phases[phase]["export"])
        verify_rows(catalog, phases[phase]["stored"])
        catalogs[phase] = catalog
    sale = catalogs["sale"]
    selected = rows(SMALL, data["small"])
    require(list(selected) == [str(i) for i in range(10, 15)])
    for key, row in selected.items():
        require(tuple(row) == SELECTED and row == {k: sale[key][k] for k in SELECTED})
    require(sale["28"]["SKU"] == "000719" and not sale["24"]["SKU"])
    require(sale["33"]["SKU"] != catalogs["before"]["33"]["SKU"])
    require(
        sale["23"]["Published"] == "1"
        and sale["23"]["Visibility in catalog"] == "visible"
    )
    require(sale["18"]["Backorders allowed?"] == "notify")
    require(data["fee"]["fee"] == 2200 and data["shipping"]["fee"] == 2500)
    require(data["shipping"]["minimum"] == LIMIT)
    require(
        all(
            row["export"]["sha256"] == phases["sale"]["export"]["sha256"]
            for row in [phases["shipping"], phases["fee"], *data["controls"].values()]
        )
    )
    stats = {}
    counts = {"added": 0, "rejected": 0}
    previous = {}
    for phase, record in phases.items():
        catalog = catalogs.get(phase, sale)
        public = record["guest"]
        require(
            public["code"] == 200
            and public["currency"] == "KRW"
            and public["requires_password"]
        )
        require(set(record["carts"]) == set(catalog))
        for key, result in record["carts"].items():
            pid = int(key)
            cart = result["cart"]
            counts[cart["status"]] += 1
            require(result["start"] <= result["finish"])
            if pid in (17, 21, 22, 23, 34, 37):
                require(cart["status"] == "rejected" and cart["code"] == 400)
                continue
            require(cart["status"] == "added" and cart["id"] == pid)
            require(cart["currency"] == "KRW" and cart["decimals"] == 0)
            require(cart["sku"] == catalog[key]["SKU"])
            require(
                sum(cart[k] for k in ("unit", "shipping", "fee", "tax"))
                == cart["total"]
            )
            require(cart["fee"] == (2200 if phase == "fee" else 0))
            if pid not in APPROVED:
                continue
            require(catalog[key]["SKU"] == catalogs["before"][key]["SKU"])
            candidates = predictions(catalog[key], record["export"]["at"], phase)
            require(
                candidates["window"]
                == int(public["items"][key]["price"])
                == cart["unit"]
            )
            require(candidates["all_known"] == cart["total"])
            actual = cart["total"] <= LIMIT
            for name, amount in candidates.items():
                row = stats.setdefault(
                    name,
                    {
                        "exact": 0,
                        "above_to_target": 0,
                        "missed": 0,
                        "extra": 0,
                        "false_low": 0,
                        "false_high": 0,
                    },
                )
                hits = amount <= LIMIT
                row["exact"] += int(amount == cart["total"])
                row["false_low"] += int(hits and not actual)
                row["false_high"] += int(not hits and actual)
                old = previous.get((pid, name))
                if old is not None:
                    real_cross = not old[0] and actual
                    assumed_cross = not old[1] and hits
                    row["above_to_target"] += int(real_cross)
                    row["missed"] += int(real_cross and not assumed_cross)
                    row["extra"] += int(assumed_cross and not real_cross)
                previous[pid, name] = (actual, hits)
    unlocked = data["controls"]["unlock"]
    require(
        not unlocked["guest"]["requires_password"]
        and unlocked["cart"]["cart"]["total"] == 97500
    )
    require(
        data["controls"]["jpy"]["guest"]["currency"]
        == data["controls"]["jpy"]["cart"]["cart"]["currency"]
        == "JPY"
    )
    edge = data["edge"]
    require(len({v["export"]["sha256"] for v in edge.values()}) == 1)
    sample = edge["before"]["export"]["row"]
    require(all(v["export"]["row"] == sample for v in edge.values()))
    require(sample["ID"] == "27" and sample["Sale price"] == "95400")
    require(epoch(sample["Date sale price starts"]) == data["window"]["start"])
    require(epoch(sample["Date sale price ends"]) == data["window"]["end"])
    start, end = (data["window"][k] * 1000 for k in ("start", "end"))
    require(
        edge["before"]["finish"]
        < start
        <= edge["during"]["start"]
        < edge["during"]["finish"]
        < end
    )
    require(end <= edge["end_second"]["start"] < edge["after"]["start"])
    require(edge["after"]["start"] >= end + 1000)
    for timing, r in edge.items():
        if timing == "end_second" and r["finish"] >= end + 1000:
            require(r["cart"]["total"] in (97900, 111000))
            continue
        on = timing in ("during", "end_second")
        require(r["cart"]["total"] == (97900 if on else 111000))
        require(
            r["guest"]["on_sale"] == on
            and int(r["guest"]["price"]) == r["cart"]["unit"]
        )
    return {
        "paired": counts,
        "approved_items": len(APPROVED),
        "scored": len(PHASES) * len(APPROVED),
        "scores": stats,
    }


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--measure", action="store_true")
    fresh = cli.parse_args().measure
    data = measure() if fresh else json.loads(REPORT.read_bytes())
    print(json.dumps(grade(data), indent=2))
    if fresh:
        REPORT.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n")
