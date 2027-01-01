"""Fresh PHP processes, real Woo REST bodies, one 100-product synthetic catalog."""

import argparse
import hashlib
import json
import secrets
import statistics
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import patch

from tools import pack_woo

from . import url_woo
from .woo import runtime

REPORT = runtime.ROOT / "results/board-woo.json"
SAMPLE = REPORT.with_name("board-woo-sample.json")
SHIPPING = REPORT.with_name("board-woo-shipping.json")
PLUGIN_HASH = "f8be0f9588684fc0b1da5666ed15d8513672b14e683ac0a7b93d559594b91c8b"
PHASES = ("base", "sparse", "broad", "shipping", "stock", "closing", "expired")
WIDTHS = {"include100": 100, "include10": 10, "include1": 1, "single": 1}
FIELDS = "id,sku,permalink,type,prices,on_sale,is_purchasable,is_in_stock,is_on_backorder,extensions.offerwatch-delivery"
KEY = "offerwatch-delivery"
ENTRY = """
if (is_file($dir.'/delivery.json')) {
    define('OFFERWATCH_DELIVERY',json_decode(file_get_contents($dir.'/delivery.json'),true,8,JSON_THROW_ON_ERROR));
}
"""


def check(ok, why):
    if not ok:
        raise ValueError(why)


def now():
    return time.time_ns() // 1000000


@contextmanager
def shop():
    original = runtime.HERE
    text = (original / "bootstrap.php").read_text()
    role = "if ($role==='board') {require __DIR__.'/../board_woo.php';exit(1);}\nif ($role==='url_woo') {require __DIR__.'/../url_woo.php';ow_reply(uw_run($input));}\n"
    for marker, body in [
        ("if ($role==='store_return')", role),
        (
            "$_SERVER['REMOTE_ADDR']='127.0.0.1';",
            url_woo.ENTRY.replace("$role==='url_woo'", "$role==='board'") + ENTRY,
        ),
    ]:
        check(text.count(marker) == 1, "bootstrap changed")
        text = text.replace(marker, body + marker)
    text = text.replace("__DIR__", "'" + str(original).replace("'", "\\'") + "'")
    unpack = runtime.unpack

    def install(dest):
        unpack(dest)
        pack_woo._install(dest, pack_woo.DELIVERY_ZIP, pack_woo.DELIVERY_FILES)

    with (
        tempfile.TemporaryDirectory(dir="/tmp") as root,
        patch.object(runtime, "HERE", Path(root)),
        patch.object(runtime, "unpack", install),
    ):
        (Path(root) / "bootstrap.php").write_text(text)
        with runtime.store(zone="Asia/Seoul", bytecode=True) as ask:
            items = [
                {"sku": f"BOARD-{i:03}", "price": 111000 + i} for i in range(1, 101)
            ]
            mapping = ask("seed", items=items, cost=4000, threshold=100000)["ids"]
            ids = {item["sku"]: mapping[item["sku"]] for item in items}
            ask("url_woo", op="style", style="normal")
            approval = ask("board", op="install")
            check(approval["hash"] == PLUGIN_HASH, "wrong installed module")
            index = ask("url_woo", op="index", ids=ids)
            check(
                index["api"] == url_woo.HOST + "/wp-json/wc/store/v1/products",
                "wrong API",
            )
            yield ask, list(ids.values()), approval


def path(mode, ids, mark):
    root = "/wp-json/wc/store/v1/products"
    params = f"_fields={FIELDS}&offerwatch_check={mark}"
    if mode == "single":
        return f"{root}/{ids[0]}?{params}"
    return f"{root}?per_page=100&{params}&include=" + ",".join(map(str, ids))


def fingerprint(rows):
    values = []
    for raw in sorted(rows, key=lambda x: x["id"]):
        row = {k: v for k, v in raw.items() if k != "_links"}
        d = row["extensions"][KEY]
        if d:
            row["extensions"] = {
                KEY: {k: v for k, v in d.items() if k not in ("check", "read")}
            }
        values.append(row)
    return hashlib.sha256(
        json.dumps(values, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()


def scan(ask, ids, mode):
    width = WIDTHS[mode]
    rows = []
    calls = []
    first_mark = None
    for pos in range(0, 100, width):
        group = ids[pos : pos + width]
        mark = secrets.token_hex(16)
        uri = path(mode, group, mark)
        begin = now()
        origin = time.perf_counter_ns()
        result = ask("board", op="get", uri=uri)
        elapsed = (time.perf_counter_ns() - origin) // 1000
        end = now()
        check(result["bytes"] == len(result["body"].encode()), "truncated REST body")
        part = json.loads(result["body"])
        if mode == "single":
            part = [part]
        check(sorted(r["id"] for r in part) == sorted(group), "different ID set")
        quotes = [r["extensions"][KEY] for r in part if r["is_in_stock"]]
        check(
            all(
                d and d["check"] == mark and begin // 1000 <= d["read"] <= end // 1000
                for d in quotes
            ),
            "stale delivery",
        )
        check(
            all(not r["extensions"][KEY] for r in part if not r["is_in_stock"]),
            "unexpected stock",
        )
        rows.extend(part)
        if first_mark is None:
            first_mark = mark
        calls.append(
            [
                begin,
                end,
                elapsed,
                result["server_us"],
                result["queries"],
                len(uri),
                result["bytes"],
            ]
        )
    info = {
        "calls": calls,
        "signature": fingerprint(rows),
        "links": sum("_links" in x for x in rows),
    }
    print(
        mode,
        len(calls),
        sum(x[2] for x in calls) // 1000,
        sum(x[-1] for x in calls),
        info["signature"][:9],
        flush=True,
    )
    return info, rows, first_mark


def measure():
    with shop() as (ask, ids, installed), ThreadPoolExecutor(max_workers=4) as pool:
        report = {
            "limit": 100000,
            "ids": ids,
            "installed": installed,
            "versions": ask("versions"),
            "phases": {},
            "metrics": [
                "begin_ms",
                "end_ms",
                "wall_us",
                "server_us",
                "sql",
                "path_bytes",
                "body_bytes",
            ],
        }
        modes = list(WIDTHS)
        for phase in PHASES:
            print(phase, flush=True)
            row = {"scans": {}, "write": None}
            if phase == "expired":
                deadline = report["phases"]["closing"]["write"]["end"]
                time.sleep(max(0, deadline + 1.05 - time.time()))
            elif phase != "base":
                row["write"] = ask("board", op="change", phase=phase)
            for mode in ["include100"] if phase == "closing" else modes:
                info, rows, mark = scan(ask, ids, mode)
                row["scans"][mode] = info
                if mode == "include100":
                    row.update(
                        products=rows,
                        check=mark,
                        begin_ms=info["calls"][0][0],
                        end_ms=info["calls"][0][1],
                    )
            check(
                len({v["signature"] for v in row["scans"].values()}) == 1,
                "different product facts",
            )
            verify_ids = ids if phase != "closing" else row["write"]["saved"]
            row["cart_begin_ms"] = now()
            row["carts"] = list(pool.map(lambda pid: ask("rest", id=pid), verify_ids))
            row["cart_end_ms"] = now()
            check(
                phase != "closing" or row["cart_end_ms"] < row["write"]["end"] * 1000,
                "late cart",
            )
            report["phases"][phase] = row
            if phase != "closing":
                modes = modes[1:] + modes[:1]
        report["orders"] = ask("orders")["count"]
        return report


def check_scans(phase, row, ids):
    """Read calls in measurement order. The guest controls were run only afterward."""
    modes = {"include100"} if phase == "closing" else set(WIDTHS)
    check(set(row["scans"]) == modes, "incomplete scans")
    digest = fingerprint(row["products"])
    previous = 0
    result = {}
    for mode, scan_result in row["scans"].items():
        calls = scan_result["calls"]
        width = WIDTHS[mode]
        check(
            len(calls) * width == 100 and scan_result["signature"] == digest,
            "different public values",
        )
        check(
            scan_result["links"] == (100 if mode == "single" else 0), "unexpected links"
        )
        for i, call in enumerate(calls):
            start, end, wall, server, sql, length, size = call
            check(
                previous <= start < end and 0 < server <= wall and sql > 0 and size > 0,
                "timing or response gap",
            )
            check(abs((end - start) * 1000 - wall) <= 1100, "elapsed time diverged")
            group = ids[i * width : (i + 1) * width]
            check(
                length == len(path(mode, group, row["check"])),
                "different target length",
            )
            previous = end
        result[mode] = dict(
            zip(
                ("wall_us", "server_us", "sql", "path_bytes", "body_bytes"),
                map(sum, zip(*(c[2:] for c in calls), strict=True)),
                strict=True,
            )
        )
    check(
        previous <= row["cart_begin_ms"] <= row["cart_end_ms"],
        "overlapping cart measurements",
    )
    call = row["scans"]["include100"]["calls"][0]
    check(call[:2] == [row["begin_ms"], row["end_ms"]], "wrong sample interval")
    # Woo JSON escapes non-ASCII characters and slashes in the pinned REST output.
    payload = json.dumps(
        row["products"], ensure_ascii=True, separators=(",", ":")
    ).replace("/", chr(92) + "/")
    check(len(payload.encode()) == call[-1], "wrong byte count")
    check(
        all(
            result[k]["body_bytes"] == call[-1] + (100 // WIDTHS[k]) - 1
            for k in modes
            if k != "single"
        ),
        "different projected bytes",
    )
    return result


def expected_unit(n, phase):
    regular = 111000 + n
    if phase == "base" or (phase == "expired" and n in (2, 4, 6, 12)):
        return regular
    if n <= 3:
        return [95000, 96000, 97000][n - 1]
    if phase == "sparse":
        return regular
    return [94000, 96000, 96001, 96500, 97000, 97001, 98500, 99999, 100000, 100001][
        (n - 4) % 10
    ]


def check_row(item, n, phase, report):
    row = report["phases"][phase]
    pid = report["ids"][n - 1]
    sku = f"BOARD-{n:03}"
    approved = report["installed"]["approval"]
    stock = not (phase in ("stock", "closing", "expired") and n in (1, 3, 9))
    price = expected_unit(n, phase)
    active = price < 111000 + n
    check(
        item["type"] == "simple"
        and item["id"] == pid
        and approved["items"][str(pid)] == item["sku"] == sku,
        "wrong identity",
    )
    check(
        item["permalink"] == url_woo.HOST + f"/product/example-board-{n:03}/",
        "wrong link",
    )
    money = item["prices"]
    check(
        money["currency_code"] == "KRW"
        and money["currency_minor_unit"] == 0
        and money["price"] == str(price)
        and money["regular_price"] == str(111000 + n),
        "wrong unit",
    )
    check(
        item["on_sale"] is active
        and item["is_in_stock"] is stock
        and item["is_purchasable"]
        and not item["is_on_backorder"],
        "wrong availability",
    )
    quote = item["extensions"][KEY]
    if not stock:
        check(not quote, "quoted unavailable item")
        return None
    cost = 4000 if phase in ("base", "sparse", "broad") else 3000
    shipping = 0 if price >= 100000 else cost
    check(
        quote["check"] == row["check"]
        and quote["profile"] == approved["profile"] == "KR-single-no-extras-v1",
        "wrong scope",
    )
    check(quote["id"] == pid and quote["sku"] == sku, "misbound estimate")
    check(
        row["begin_ms"] // 1000 <= quote["read"] <= row["end_ms"] // 1000,
        "wrong observation time",
    )
    a = b = 0
    if active:
        write = report["phases"]["sparse" if n <= 3 else "broad"]["write"]
        a, b = write["from"], write["end"]
        if phase == "closing" and n in (2, 4, 6, 12):
            b = row["write"]["end"]
    check((a, b) == (quote["sale_from"], quote["sale_end"]), "schedule changed")
    check(quote["read"] < quote["until"] == (b or approved["until"]), "wrong expiry")
    check(
        (price, shipping, price + shipping)
        == (quote["unit"], quote["shipping"], quote["total"]),
        "invalid amount",
    )
    return quote


def cart_matches(quote, cart):
    if quote is None:
        check(
            cart["status"] == "unavailable" and cart["total"] is None,
            "unexpected stock",
        )
        return
    check(
        cart
        == {
            "status": "ready",
            "sku": quote["sku"],
            "currency": "KRW",
            "decimals": 0,
            "count": 1,
            "coupon_applied": False,
            "shipping": quote["shipping"],
            "discount": 0,
            "tax": 0,
            "total": quote["total"],
        },
        "wrong guest cart",
    )


def grade(report):
    ids = report["ids"]
    check(
        len(ids) == len(set(ids)) == 100 and ids == sorted(ids),
        "expected one full catalog",
    )
    check(
        report["installed"]["hash"] == PLUGIN_HASH
        and report["limit"] == 100000
        and report["orders"] == 0,
        "wrong fixture",
    )
    check(tuple(report["phases"]) == PHASES, "missing phases")
    totals = {k: [] for k in WIDTHS}
    summary = {}
    prior = {}
    last = 0
    check(
        len({r["check"] for r in report["phases"].values()}) == len(PHASES),
        "reused sample marker",
    )
    for phase, row in report["phases"].items():
        check(
            len(row["check"]) == 32 and len(bytes.fromhex(row["check"])) == 16,
            "invalid check",
        )
        metrics = check_scans(phase, row, ids)
        begin = next(iter(row["scans"].values()))["calls"][0][0]
        check(last < begin, "overlapping phases")
        saved = {
            "sparse": ids[:3],
            "broad": ids[3:],
            "shipping": [],
            "stock": [ids[i - 1] for i in (1, 3, 9)],
            "closing": [ids[i - 1] for i in (2, 4, 6, 12)],
        }
        if phase in saved:
            check(
                row["write"]["saved"] == saved[phase]
                and last // 1000 <= row["write"]["at"] <= begin // 1000,
                "unexpected edits",
            )
        else:
            check(row["write"] is None, "unexpected edit")
        last = row["cart_end_ms"]
        if phase != "closing":
            for k, values in metrics.items():
                totals[k].append(values)
        by_id = {x["id"]: x for x in row["products"]}
        check(
            len(row["products"]) == 100 and sorted(by_id) == ids, "incomplete products"
        )
        quotes = {
            pid: check_row(by_id[pid], n, phase, report) for n, pid in enumerate(ids, 1)
        }
        oracle = ids if phase != "closing" else row["write"]["saved"]
        for pid, cart in zip(oracle, row["carts"], strict=True):
            cart_matches(quotes[pid], cart)
        available = [x for x in quotes.values() if x]
        cheap = [x for x in available if x["total"] <= report["limit"]]
        changed = (
            sum(fingerprint([prior[i]]) != fingerprint([by_id[i]]) for i in ids)
            if prior
            else 0
        )
        summary[phase] = {
            "priced": len(available),
            "item_only": sum(x["unit"] <= report["limit"] for x in available),
            "at_limit": len(cheap),
            "over_60s": sum(x["until"] * 1000 - row["end_ms"] > 60000 for x in cheap),
            "changed": changed,
            "guest_checks": len(oracle),
            "ready_carts": sum(cart["status"] == "ready" for cart in row["carts"]),
        }
        prior = by_id
    closing = report["phases"]["closing"]
    after = report["phases"]["expired"]
    cutoff = closing["write"]["end"] * 1000
    check(
        closing["cart_end_ms"]
        < cutoff
        < next(iter(after["scans"].values()))["calls"][0][0],
        "crossed deadline in a scan",
    )
    medians = {
        k: {col: statistics.median(v[col] for v in values) for col in values[0]}
        for k, values in totals.items()
    }
    return {"phases": summary, "medians": medians}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--measure", action="store_true")
    args = parser.parse_args()
    if args.measure:
        data = measure()
        grade(data)
        for path_out, phase in ((SAMPLE, "base"), (SHIPPING, "shipping")):
            path_out.write_text(
                json.dumps(
                    data["phases"][phase]["products"],
                    ensure_ascii=False,
                    separators=(",", ":"),
                )
                + "\n"
            )
        REPORT.write_text(
            json.dumps(data, ensure_ascii=False, separators=(",", ":")) + "\n"
        )
    else:
        print(json.dumps(grade(json.loads(REPORT.read_text())), indent=2))


if __name__ == "__main__":
    main()
