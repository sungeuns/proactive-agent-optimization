"""Local-only, one-shop replay of a shipping-only event. No orders, I/O to peers or sends."""

import argparse
import csv
import io
import json
import re
import sys
import time
from pathlib import Path

if __package__:
    from . import offerwatch_renew_rateshift as rs
else:
    import offerwatch_renew_rateshift as rs

DEFAULT = Path(__file__).resolve().parent
if __package__:
    DEFAULT = DEFAULT.parent / "examples" / "renew-rateshift"

SHOP = "sku,unit"
WATCH = "store,area,sku,cap,allowed,seen_revision"
CART = "store,area,revision,sku,quantity,currency,unit,shipping,extra,total,at_ms"
FIELDS = {
    "scope",
    "store",
    "area",
    "revision",
    "from_ms",
    "until_ms",
    "fee",
    "old_free",
    "new_free",
    "rows",
}
STAMP = 1800000000000


def key(k):
    if type(k) is not str or not re.fullmatch(rs.KEY, k):
        raise ValueError("expected shop, region or SKU token")
    return k


def number(raw):
    if not re.fullmatch(r"0|[1-9][0-9]{0,13}", raw):
        raise ValueError("expected decimal integer")
    return int(raw)


def table(raw, header):
    rows = csv.reader(io.StringIO(raw.decode("utf-8-sig"), newline=""), strict=True)
    names = header.split(",")
    if next(rows, []) != names:
        raise ValueError("expected " + header)
    result = {}
    for row in rows:
        if len(row) != len(names):
            raise ValueError("column count")
        item = dict(zip(names, row, strict=True))
        sku = key(item["sku"])
        if sku in result:
            raise ValueError("one row per SKU")
        result[sku] = item
    if not result or len(result) > 50000:
        raise ValueError("expected 1 to 50000 rows")
    return result


def validate(d):
    if type(d) is not dict or set(d) != FIELDS or d["scope"] != rs.SCOPE:
        raise ValueError("unsupported shop notice")
    key(d["store"])
    key(d["area"])
    if not all(rs.number(d[k]) for k in ("fee", "old_free", "new_free", "revision")):
        raise ValueError("invalid terms")
    if not (
        0 < d["revision"]
        and 0 < d["fee"]
        and d["new_free"] < d["old_free"]
        and type(d["from_ms"]) is type(d["until_ms"]) is int
        and 0 < d["from_ms"] < d["until_ms"] < 10**14
    ):
        raise ValueError("expected lower threshold and valid window")
    if type(d["rows"]) is not dict or len(d["rows"]) > 50000:
        raise ValueError("rows")
    for k, v in d["rows"].items():
        key(k)
        if not rs.number(v) or not (d["new_free"] <= v < d["old_free"] and v > 0):
            raise ValueError("row outside changed band")
    return d


def publish(raw, store, area, revision, start, end, fee, old, new):
    d = validate(
        {
            "store": store,
            "area": area,
            "revision": revision,
            "from_ms": start,
            "until_ms": end,
            "fee": fee,
            "old_free": old,
            "new_free": new,
            "scope": rs.SCOPE,
            "rows": {},
        }
    )
    for sku, row in table(raw, SHOP).items():
        value = number(row["unit"])
        if not rs.number(value) or value == 0:
            raise ValueError("unit must be positive KRW")
        if new <= value < old:
            d["rows"][sku] = value
    return rs.canonical(d)


def inspect(notice, private, now, proofs=None):
    # Each file is a complete snapshot. Never merge with old band rows.
    data = notice.removesuffix(b"\n")
    d = validate(json.loads(data))
    if (
        data != rs.canonical(d)
        or type(now) is not int
        or not d["from_ms"] <= now < d["until_ms"]
    ):
        raise ValueError("noncanonical or inactive notice")
    watches = table(private, WATCH)
    bills = table(proofs, CART) if proofs is not None else {}
    for item in [*watches.values(), *bills.values()]:
        if (item["store"], item["area"]) != (d["store"], d["area"]):
            raise ValueError("store or area mismatch")
    if bills.keys() - watches.keys():
        raise ValueError("cart not authorized")
    out = {
        "revision": d["revision"],
        "until_ms": d["until_ms"],
        "check": [],
        "review": [],
        "hold": [],
        "sent": 0,
        "orders": 0,
    }
    for sku, w in watches.items():
        cap, seen = number(w["cap"]), number(w["seen_revision"])
        if w["allowed"] not in ("1", "0") or not rs.number(cap) or not rs.number(seen):
            raise ValueError("watch state")
        unit = d["rows"].get(sku)
        if w["allowed"] != "1" or seen >= d["revision"] or unit is None:
            continue
        # Is shipping alone sufficient? Reprice both options at the same current unit.
        common = (d["store"], d["area"])
        old = rs.Sheet(
            *common, d["revision"] - 1, d["fee"], d["old_free"], ((sku, unit),)
        )
        new = rs.Sheet(*common, d["revision"], d["fee"], d["new_free"], ((sku, unit),))
        if not rs.eligible(old, new, sku, cap):
            continue
        if sku not in bills:
            out["check"].append(sku)
            continue
        proof = bills[sku]
        if (
            proof["currency"] != "KRW"
            or proof["quantity"] != "1"
            or number(proof["revision"]) != d["revision"]
        ):
            raise ValueError("wrong quote scope")
        when = number(proof["at_ms"])
        if not (d["from_ms"] <= when <= now and now - when <= 30000):
            out["hold"].append([sku, "time"])
            continue
        bill = {k: number(proof[k]) for k in ("unit", "shipping", "total")}
        bill.update(status=201, fee=number(proof["extra"]))
        okay = rs.confirm(
            old, new, sku, cap, bill, now, d["until_ms"], consent=True, seen=False
        )
        if not okay or bill["unit"] != unit or bill["total"] != unit:
            out["hold"].append([sku, "changed"])
            continue
        out["review"].append([sku, bill["total"]])
    return out


def example():
    shop, watches, carts = [
        (DEFAULT / f"{s}.csv").read_bytes() for s in ("shop", "watch", "carts")
    ]
    msg = publish(shop, "demo", "63122", 5, STAMP, STAMP + 60000, 4000, 100000, 95000)
    upcoming = inspect(msg, watches, STAMP + 50)
    checked = inspect(msg, watches, STAMP + 50, carts)
    if (
        len(json.loads(msg)["rows"]) != 7
        or upcoming["check"] != list("BCDE")
        or checked["review"] != [["B", 96000], ["C", 95000], ["D", 97000]]
        or checked["hold"] != [["E", "changed"]]
    ):
        raise ValueError("sample changed")
    return checked


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--self-test", action="store_true")
    cmds = p.add_subparsers(dest="cmd")
    seller = cmds.add_parser("publish")
    seller.add_argument("price_file", type=Path)
    for name in (
        "store",
        "area",
        "revision",
        "from_ms",
        "until_ms",
        "fee",
        "old_free",
        "new_free",
    ):
        seller.add_argument(
            "--" + name.replace("_", "-"),
            type=str if name in ("store", "area") else number,
            required=True,
        )
    watch = cmds.add_parser("check")
    watch.add_argument("notice", type=Path)
    watch.add_argument("watch", type=Path)
    watch.add_argument("--carts", type=Path)
    watch.add_argument("--replay-ms", type=number)
    a = p.parse_args()
    try:
        if a.self_test and not a.cmd:
            result = example()
        elif a.cmd == "publish":
            sys.stdout.buffer.write(
                publish(
                    a.price_file.read_bytes(),
                    a.store,
                    a.area,
                    a.revision,
                    a.from_ms,
                    a.until_ms,
                    a.fee,
                    a.old_free,
                    a.new_free,
                )
                + b"\n"
            )
            return
        elif a.cmd == "check":
            result = inspect(
                a.notice.read_bytes(),
                a.watch.read_bytes(),
                a.replay_ms if a.replay_ms is not None else time.time_ns() // 10**6,
                a.carts.read_bytes() if a.carts else None,
            )
        else:
            p.error("choose publish, check or --self-test")
        print(json.dumps(result))
    except (ValueError, TypeError, csv.Error, OSError, RecursionError) as exc:
        p.error(str(exc))


if __name__ == "__main__":
    main()
