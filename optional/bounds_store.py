"""Public WooCommerce Store API snapshots and independent guest carts in a CLI lab."""

import argparse
import json
import re
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from hashlib import sha256
from pathlib import Path
from unittest.mock import patch

from tools.sale_times import require

from . import frontier_live as source
from . import voucher_store as lab

OUT = source.OUT.with_name("bounds-store.json")
PIN = "f6820351011ba24c143ee5dfa8ebcd521c62ad031f6e9fe4f17c3c722dbcf95c"
PANELS = ("A", "B")


def clock():
    return time.time_ns() // 1_000_000


@contextmanager
def isolated():
    hooks = ""
    for role, name in (
        ("pwindow", "pricewindow_live.php"),
        ("bounds", "bounds_store.php"),
    ):
        file = json.dumps(str(Path(__file__).with_name(name)))
        hooks += f"if ($role==='{role}') {{ require {file}; exit(1); }}\n"
    with patch.object(lab, "HOOK", hooks + lab.HOOK), lab.lab() as ask:
        items = [row for key in PANELS for row in source.items(key, 0)]
        ids = ask("seed", items=items, cost=3000, threshold=100000)["ids"]
        yield ask, ids


def capture():
    with isolated() as (ask, ids), ThreadPoolExecutor(5) as pool:
        result = {"versions": ask("versions"), "scenes": {}}
        for panel in PANELS:
            frames = result["scenes"][panel] = []
            for step, fee in enumerate(source.RATES[panel]):
                items = source.items(panel, step)
                begin = clock()
                terms = ask("terms", cost=fee, threshold=100000)
                require(ask("pwindow", items=items, write=True) == {"saved": 5})
                frame = ask("bounds", panel=panel)
                observed = clock()
                until = observed + 2000
                pending = {
                    x["sku"]: pool.submit(ask, "rest", id=ids[x["sku"]]) for x in items
                }
                carts = {sku: job.result() for sku, job in pending.items()}
                finished = clock()
                require(finished < until)
                frames.append(
                    {
                        "step": step,
                        "begin": begin,
                        "observedAt": observed,
                        "validUntil": until,
                        **frame,
                        "terms": terms,
                        "carts": carts,
                        "cartMs": finished,
                    }
                )
                print(panel, step, frame["bytes"], finished - observed, flush=True)
                time.sleep(max(0, (until + 5 - clock()) / 1000))
        result["orders"] = ask("orders")["count"]
        return result


def check_item(panel, index, item, row, html, cart, fee):
    sku, price, stock = item["sku"], item["price"], item["stock"]
    sale = price < 110000
    require(
        set(row)
        == {
            "id",
            "type",
            "sku",
            "prices",
            "is_in_stock",
            "is_purchasable",
            "is_on_backorder",
            "has_options",
            "on_sale",
        }
    )
    require(row["sku"] == sku and row["id"] == 10 + PANELS.index(panel) * 5 + index)
    require(
        row["type"] == "simple"
        and row["is_in_stock"] is stock
        and row["on_sale"] is sale
    )
    require(
        row["has_options"] is False
        and row["is_on_backorder"] is False
        and row["is_purchasable"] is True
    )
    require(
        row["prices"]
        == {
            "price": str(price),
            "regular_price": "110000",
            "sale_price": str(price),
            "price_range": None,
            "currency_code": "KRW",
            "currency_symbol": "₩",
            "currency_minor_unit": 0,
            "currency_decimal_separator": ".",
            "currency_thousand_separator": ",",
            "currency_prefix": "",
            "currency_suffix": "₩",
        }
    )
    amounts = re.findall(r"<bdi>([0-9,]+)<span ", html)
    require(amounts == (["110,000"] if sale else []) + [f"{price:,}"])
    require(("<ins " in html) == sale and ("<del " in html) == sale)
    shipping = fee if price < 100000 else 0
    require(
        cart
        == {
            "status": "ready" if stock else "unavailable",
            "sku": sku if stock else None,
            "currency": "KRW" if stock else None,
            "decimals": 0 if stock else None,
            "count": int(stock),
            "coupon_applied": False,
            "shipping": shipping if stock else None,
            "discount": 0 if stock else None,
            "tax": 0 if stock else None,
            "total": price + shipping if stock else None,
        }
    )


def verify(data):
    require(data["orders"] == 0 and tuple(data["scenes"]) == PANELS)
    require(
        data["versions"]["wordpress"] == "7.2"
        and data["versions"]["woocommerce"] == "11.4.1"
    )
    sizes, latencies, stock, previous = [], [], 0, 0
    for panel in PANELS:
        series = data["scenes"][panel]
        require(len(series) == 12)
        for i, frame in enumerate(series):
            fee = source.RATES[panel][i]
            require(
                frame["step"] == i
                and previous
                <= frame["begin"]
                <= frame["observedAt"]
                <= frame["cartMs"]
                < frame["validUntil"]
            )
            require(frame["validUntil"] == frame["observedAt"] + 2000)
            previous = frame["validUntil"]
            require((frame["status"], frame["pages"], frame["total"]) == (200, 1, 5))
            require(
                frame["terms"]
                == {"fee": fee, "minimum": 100000, "before_coupon": False}
            )
            rows = frame["products"]
            require(
                len(rows) == 5
                and frame["bytes"] == len(json.dumps(rows, separators=(",", ":")))
            )
            expected = source.items(panel, i)
            require(
                frame["html"].keys()
                == frame["carts"].keys()
                == {x["sku"] for x in expected}
            )
            for j, item in enumerate(expected):
                sku = item["sku"]
                check_item(
                    panel,
                    j,
                    item,
                    rows[j],
                    frame["html"][sku],
                    frame["carts"][sku],
                    fee,
                )
                stock += int(item["stock"])
            sizes.append(frame["bytes"])
            latencies.append(frame["cartMs"] - frame["observedAt"])
    return {
        "responses": len(sizes),
        "bytes": sum(sizes),
        "available": stock,
        "unavailable": 5 * len(sizes) - stock,
        "slowestBatchMs": max(latencies),
    }


def series(data):
    # Two isolated stores will have different clocks. Compare every
    # non-clock field, including the rendered HTML and guest receipts.
    verify(data)
    times = {"begin", "observedAt", "validUntil", "cartMs"}
    return [
        {k: v for k, v in frame.items() if k not in times}
        for panel in PANELS
        for frame in data["scenes"][panel]
    ]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--capture", action="store_true")
    mode.add_argument("--repeat", action="store_true")
    args = parser.parse_args()
    if args.capture:
        require(not OUT.exists())
        result = capture()
        print(verify(result))
        with OUT.open("x", encoding="utf-8") as stream:
            json.dump(result, stream, ensure_ascii=False, separators=(",", ":"))
            stream.write("\n")
        print(sha256(OUT.read_bytes()).hexdigest())
        return
    raw = OUT.read_bytes()
    require(sha256(raw).hexdigest() == PIN)
    saved = json.loads(raw)
    print(verify(saved))
    if args.repeat:
        other = capture()
        require(other["versions"] == saved["versions"])
        require(series(other) == series(saved))
        print("Independent repeat matches", verify(other))


if __name__ == "__main__":
    main()
