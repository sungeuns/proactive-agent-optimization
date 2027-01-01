"""Replay three cart checks on four locally saved price watches. No network."""

import argparse
import csv
import io
import json
import re
from pathlib import Path

HEADER = "sku,start,cap,minimum,unit,shipping,posted_fee,actual_fee,available,end_s"
EXAMPLE = (
    HEADER
    + """
OW-A,100000,100000,1000,95000,4000,0,0,1,6
OW-B,100000,100000,1000,95000,4000,0,0,1,6
OW-C,100000,100000,1000,95000,4000,0,0,1,4
OW-F,100000,100000,1000,95000,4000,1,1,1,2
"""
)
METHODS = ("listed", "recheck", "posted", "both")
LIMIT = 65536
MAX = 999999999
ERROR = "UTF-8 CSV 한 장의 머리글, 상품 네 개, 원화 금액과 남은 초를 확인하세요."


def require(ok):
    if not ok:
        raise ValueError(ERROR)


def money(n):
    return type(n) is int and 1 <= n <= MAX


def threshold(start, cap, minimum):
    """Largest acceptable delivered price. Values below 1 leave no opportunity."""
    require(all(money(n) for n in (start, cap, minimum)))
    return min(cap, start - minimum)


def permitted(start, cap, minimum, estimated, total, method):
    """Price gate only. The host also checks consent, identity, stock and time."""
    require(method in METHODS and money(estimated) and money(total))
    ceiling = threshold(start, cap, minimum)
    return max(estimated, total) <= ceiling and (
        estimated == total or method in ("recheck", "both")
    )


def parse(raw):
    require(type(raw) is bytes and 0 < len(raw) <= LIMIT)
    reader = csv.reader(io.StringIO(raw.decode("utf-8-sig"), newline=""), strict=True)
    names = HEADER.split(",")
    require(next(reader, None) == names)
    rows = []
    seen = set()
    for values in reader:
        require(len(rows) < 4 and len(values) == len(names))
        sku = values[0]
        require(
            re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}", sku)
            and sku.lower() not in seen
        )
        seen.add(sku.lower())
        require(all(re.fullmatch(r"0|[1-9][0-9]{0,8}", v) for v in values[1:]))
        item = dict(zip(names[1:], map(int, values[1:]), strict=True))
        item["sku"] = sku
        require(item["available"] in (0, 1) and 1 <= item["end_s"] <= 86400)
        item["limit"] = threshold(item["start"], item["cap"], item["minimum"])
        require(money(item["unit"]))
        item["base"] = item["unit"] + item["shipping"]
        item["total"] = item["base"] + item["actual_fee"]
        require(money(item["total"]) and money(item["base"] + item["posted_fee"]))
        rows.append(item)
    require(len(rows) == 4)
    return sorted(rows, key=lambda row: (row["end_s"], row["sku"]))


def audit(raw):
    rows = parse(raw)
    eligible = sum(
        r["available"] == 1 and r["end_s"] > 1 and r["total"] <= r["limit"]
        for r in rows
    )
    results = {"eligible": eligible}
    for method in METHODS:
        checks = confirmed = revised = 0
        for row in rows:
            if checks == 3:
                break
            estimate = row["base"] + (
                row["posted_fee"] if method in ("posted", "both") else 0
            )
            if row["end_s"] <= 2 * checks + 1 or estimate > row["limit"]:
                continue
            # A failed cart still consumes a slot. No lookahead into actual fees or stock.
            checks += 1
            if row["available"] and permitted(
                row["start"], row["cap"], row["minimum"], estimate, row["total"], method
            ):
                confirmed += 1
                revised += int(estimate != row["total"])
        results[method] = {
            "checks": checks,
            "confirmed": confirmed,
            "revised": revised,
            "rejected": checks - confirmed,
            "missed": eligible - confirmed,
        }
    return results


class Parser(argparse.ArgumentParser):
    def error(self, message):
        self.exit(2, ERROR + "\n")


def main():
    parser = Parser(description=__doc__, allow_abbrev=False)
    parser.add_argument("file", nargs="?", type=Path)
    parser.add_argument("--example", action="store_true")
    args = parser.parse_args()
    if args.example:
        if args.file is not None:
            parser.error(ERROR)
        print(EXAMPLE, end="")
        return
    try:
        require(args.file and args.file.is_file())
        with args.file.open("rb") as f:
            result = audit(f.read(LIMIT + 1))
    except (ValueError, OSError, csv.Error, OverflowError):
        parser.error(ERROR)
    print(json.dumps(result, separators=(",", ":")))


if __name__ == "__main__":
    main()
