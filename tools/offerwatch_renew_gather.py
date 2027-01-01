"""Offline first-arrival replay. Uses simulated times, no site or customer data."""

import argparse
import json
import re
import sys
from pathlib import Path

HEADER = "sku,arrival_ms,cutoff_ms,change_ms"
EXAMPLE = (
    HEADER
    + "\n"
    + "".join(f"OW-{i + 1:02d},{i * 900 // 63},1000,\n" for i in range(64))
)
METHODS = ("one", "drain", "wait", "board")
LIMIT = 65536


def need(check):
    if not check:
        raise ValueError("상품, 시각 또는 실행 조건을 확인하세요.")


def number(raw):
    need(re.fullmatch("0|[1-9][0-9]{0,4}", raw) and int(raw) <= 60000)
    return int(raw)


def parse(raw):
    need(type(raw) is bytes and 0 < len(raw) <= LIMIT)
    text = (
        raw.decode("utf-8-sig")
        .replace("\r\n", "\n")
        .replace("\r", "\n")
        .removesuffix("\n")
    )
    parts = [
        [v[1:-1] if len(v) > 1 and v[0] == v[-1] == '"' else v for v in line.split(",")]
        for line in text.split("\n")
    ]
    need(5 <= len(parts) <= 65 and parts[0] == HEADER.split(","))
    seen = set()
    rows = []
    for values in parts[1:]:
        need(len(values) == 4)
        sku, a, d, c = values
        need(
            re.fullmatch("[a-zA-Z0-9][a-zA-Z0-9._-]{0,63}", sku)
            and sku.lower() not in seen
        )
        seen.add(sku.lower())
        born, end = number(a), number(d)
        change = number(c) if c else None
        need(born < end and (change is None or 0 < change <= born))
        rows.append(
            {"sku": sku, "arrival_ms": born, "cutoff_ms": end, "change_ms": change}
        )
    return rows


def duration(n):
    return 25 + (n * 6 + 4) // 5


def run(rows, method, wait=60):
    """One server, exclusive time bounds. Never speculate on a future arrival."""
    need(method in METHODS and type(wait) is int and 0 <= wait <= 500)
    left = list(range(len(rows)))
    start = finish = correct = wrong = items = requests = 0
    eligible = sum(r["change_ms"] is None for r in rows)
    while left:
        if method == "board":
            keys = left.copy()
        else:
            oldest = min(rows[i]["arrival_ms"] for i in left)
            start = max(finish, oldest + (wait if method == "wait" else 0))
            left = [i for i in left if rows[i]["cutoff_ms"] > start]
            keys = [i for i in left if rows[i]["arrival_ms"] <= start]
            if not keys:
                continue
            if method == "one":
                keys = [
                    min(
                        keys,
                        key=lambda i: (rows[i]["cutoff_ms"], rows[i]["arrival_ms"], i),
                    )
                ]
        finish = start + duration(len(keys))
        requests += 1
        items += len(keys)
        for i in keys:
            left.remove(i)
            r = rows[i]
            if max(finish, r["arrival_ms"]) >= r["cutoff_ms"]:
                continue
            change = r["change_ms"]
            if change is None:
                correct += 1
            elif start < change:
                wrong += 1
        if method == "wait":
            left = [i for i in left if rows[i]["cutoff_ms"] > finish]
    return {
        "eligible": eligible,
        "correct": correct,
        "wrong": wrong,
        "missed": eligible - correct,
        "requests": requests,
        "items": items,
        "finish": finish,
    }


def main():
    p = argparse.ArgumentParser(allow_abbrev=False, description=__doc__)
    p.add_argument("csv", type=Path, nargs="?")
    p.add_argument("--wait-ms", type=int, default=60)
    p.add_argument("--example", action="store_true")
    a = p.parse_args()
    if bool(a.csv) == a.example:
        p.error("CSV 한 장 또는 --example을 지정하세요.")
    if a.example:
        sys.stdout.buffer.write(EXAMPLE.encode())
        return
    try:
        with a.csv.open("rb") as file:
            rows = parse(file.read(LIMIT + 1))
        print(json.dumps({m: run(rows, m, a.wait_ms) for m in METHODS}, indent=2))
    except (ValueError, OSError):
        p.error("CSV 상품 4~64개와 대기 시간 0~500ms를 확인하세요.")


if __name__ == "__main__":
    main()
