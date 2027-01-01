"""Static newest-first offer pages. Advance only after covering the previous cursor."""

import argparse
import itertools
import json
import re
import sys
from pathlib import Path

if __package__:
    from . import offerwatch_renew_firstgrid_read as reader
elif __file__.endswith("offerwatch_renew_firstgrid_latest.py"):
    import offerwatch_renew_firstgrid_read as reader
else:
    import Read as reader

sell = reader.sell
need = sell.need
TAG = re.compile(
    r"<p>공개 기록 ([a-z0-9_-]{1,40}) · 갱신 (\d+) · 끝 (\d+) · 다음 (\d+) · 폭 (\d+) · 쪽 (\d+) · 순번 ([0-9,]+)</p>\n"
)


def number(n):
    return type(n) is int and 0 <= n < 10**15


def name(run, end, index):
    return f"{run}-{end}-{index}.html" if index else "latest.html"


def encode(rows, mode, run, at, end, remaining, width, index, seq):
    note = f"<p>공개 기록 {run} · 갱신 {at} · 끝 {end} · 다음 {remaining} · 폭 {width} · 쪽 {index} · 순번 {','.join(map(str, seq))}</p>\n"
    return sell.render(rows, mode).replace(sell.HEADER, sell.HEADER + note, 1)


def publish(doc, width=100, mode="linked"):
    need(type(doc) is dict and set(doc) == {"run", "asof", "floor", "public"})
    run, at, floor, events = doc["run"], doc["asof"], doc["floor"], doc["public"]
    need(type(run) is str and re.fullmatch("[a-z0-9_-]{1,40}", run))
    need(
        number(at)
        and at > 0
        and number(floor)
        and type(events) is list
        and 1 <= len(events) <= 4096
    )
    need(type(width) is int and width in (24, 100) and number(floor + len(events)))
    latest = {}
    by_sku = {}
    for seq, r in enumerate(events, floor + 1):
        sell.checked([r])
        pid = r["id"]
        need(by_sku.setdefault(r["sku"], pid) == pid)
        need(pid not in latest or r["sku"] == latest[pid][1]["sku"])
        latest[pid] = (seq, r)
    ordered = sorted(latest.values(), key=lambda pair: -pair[0])
    out = {}
    for start in range(0, len(ordered), width):
        part = ordered[start : start + width]
        following = start + width
        left = ordered[following][0] if following < len(ordered) else floor
        rows = [r for _, r in part]
        seqs = [i for i, _ in part]
        out[name(run, seq, start // width)] = encode(
            rows, mode, run, at, seq, left, width, start // width, seqs
        )
    return out


def decode(page, mode):
    need(
        type(page) is str
        and len(page.encode()) <= reader.LIMIT
        and page.startswith(sell.HEADER)
    )
    m = TAG.match(page, len(sell.HEADER))
    need(m)
    run = m[1]
    at, end, left, width, index = map(int, m.group(2, 3, 4, 5, 6))
    seq = list(map(int, m[7].split(",")))
    rows = reader.read(page, "both" if mode == "linked" else "plain")
    need(
        number(at)
        and at > 0
        and number(end)
        and width in (24, 100)
        and 0 <= index < 171
    )
    need(
        len(seq) == len(rows) <= width
        and end >= seq[0]
        and all(a > b for a, b in itertools.pairwise(seq))
        and seq[-1] > left >= 0
    )
    need(encode(rows, mode, run, at, end, left, width, index, seq) == page)
    return (run, at, end, width), index, left, seq, rows


def collect(read, prior, now, budget=1, mode="linked"):
    need(type(prior) is dict and set(prior) == {"run", "end"} and number(prior["end"]))
    need(
        type(budget) is int
        and 0 < budget <= 171
        and mode in ("linked", "plain")
        and number(now)
    )
    expected = None
    found = []
    ids = set()
    skus = set()
    path = "latest.html"
    for i in range(budget):
        head, index, left, seq, rows = decode(read(path), mode)
        run, at, end, width = head
        if i == 0:
            initial = head
            expected = end
        need(initial == head and i == index and expected == seq[0])
        if not 0 <= now - at <= 300 or prior["run"] != run or prior["end"] > end:
            return {
                "action": "refresh_all",
                "reads": i + 1,
                "rows": [],
                "checkpoint": None,
            }
        for pos, row in zip(seq, rows, strict=True):
            need(row["id"] not in ids and row["sku"] not in skus)
            ids.add(row["id"])
            skus.add(row["sku"])
            if pos > prior["end"]:
                found.append(row)
        if left <= prior["end"]:
            return {
                "action": "covered",
                "reads": i + 1,
                "rows": found,
                "checkpoint": {"run": run, "end": end},
            }
        if len(rows) < width:
            return {
                "action": "refresh_all",
                "reads": i + 1,
                "rows": [],
                "checkpoint": None,
            }
        expected = left
        path = name(run, end, i + 1)
    return {"action": "partial", "reads": budget, "rows": found, "checkpoint": None}


def safe(read, prior, now, budget=1, mode="linked"):
    try:
        return collect(read, prior, now, budget, mode)
    except (
        KeyError,
        TypeError,
        AttributeError,
        IndexError,
        OverflowError,
        RecursionError,
        ValueError,
        OSError,
    ):
        return {"action": "refresh_all", "rows": [], "checkpoint": None}


def demo():
    base = 1893456000
    rows = [
        {
            "id": i,
            "sku": f"B{i}",
            "name": f"배낭 {i}호",
            "start": base,
            "stop": base + 600,
            "stock": True,
            "price": 105000 if i == 1 else 118000,
        }
        for i in range(1, 254)
    ]
    out = publish({"run": "trial", "asof": base, "floor": 1200, "public": rows})
    results = []
    for n in (1, 2, 3):
        result = collect(out.__getitem__, {"run": "trial", "end": 1200}, base, n)
        results.append(
            {
                "action": result["action"],
                "reads": result["reads"],
                "products": len(result["rows"]),
                "reachedFirst": any(r["id"] == 1 for r in result["rows"]),
            }
        )
    return results


def main():
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="action", required=True)
    sub.add_parser("demo")
    p = sub.add_parser("publish")
    p.add_argument("folder", type=Path)
    p.add_argument("--width", type=int, choices=(24, 100), default=100)
    p.add_argument("--mode", choices=("linked", "plain"), default="linked")
    args = parser.parse_args()
    if args.action == "demo":
        print(json.dumps(demo()))
    else:
        raw = sys.stdin.buffer.read(8_000_001)
        need(len(raw) <= 8_000_000)
        pages = publish(
            json.loads(raw, object_pairs_hook=reader.unique), args.width, args.mode
        )
        args.folder.mkdir(mode=0o700)
        for key, data in pages.items():
            with (args.folder / key).open("xb") as f:
                f.write(data.encode())
        print(json.dumps({"pages": len(pages)}))


if __name__ == "__main__":
    main()
