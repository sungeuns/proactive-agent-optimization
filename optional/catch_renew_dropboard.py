"""Matched offline Chromium experiment on captured merchant reports and cart replies."""

import json
import random
import subprocess
import sys
from collections import Counter
from hashlib import sha256
from pathlib import Path

from tools import offerwatch_renew_dropboard as board

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "results/measured/catch-renew-dropboard.json"
WOO = DATA.with_name("catch-renew-dropboard-woo.json")
JS = Path(__file__).with_name("catch_renew_dropboard_screen.cjs")
PLAN = ROOT / "research/catch-renew-dropboard-plan.ko.md"
PIN = "1cbea4a258aa35f0fd87f36084f3e5274ccda16580f1436ce963dc7dca00eb82"
need = board.need
LIMITS = (100000, 110000, 115000)
MODES = (*board.PUBLIC, "adjacent", "woo.html")
SKUS = ["OW-" + letter for letter in "ABCDEFGH"]


def sources():
    return {
        p.name: sha256(p.read_bytes()).hexdigest()
        for p in (WOO, Path(board.__file__), JS, PLAN)
    }


def prices(frame):
    return {
        sku: int(v["result"]["total_price"])
        for sku, v in frame["carts"].items()
        if v["status"] == 201
    }


def frames():
    return json.loads(WOO.read_bytes())["shop"]["frames"]


def inputs():
    from . import catch_renew_dropboard_woo as woo

    samples = [row for row in woo.read()["shop"]["frames"] if row["read"]]
    head = board.HEADER + "\n"
    body = head + "".join(r["read"]["csv"].removeprefix(head) for r in samples)
    need(woo.csv_bytes() == body.encode())
    shop, days = board.parse(body.encode())
    need(shop == "Lab" and len(days) == len(samples) == 26)
    pages = {}
    for d, row in zip(sorted(days), samples, strict=True):
        values = prices(row)
        need(values == days[d])
        page = {k: v.decode("ascii") for k, v in board.public(shop, days, d).items()}
        # Preserve the stock-filtered WooCommerce price fragment, SKU and nothing else.
        html = row["listing"]["items"]
        page["woo.html"] = (
            "<!doctype html><html><title>Shop</title>"
            + "".join(
                "<article><b>" + k + "</b>" + html[k][4] + "</article>"
                for k in SKUS
                if html[k][2] and html[k][3]
            )
            + "</html>"
        )
        page["cart.jsonl"] = board.lines(
            {"sku": k, "amount": v} for k, v in sorted(values.items())
        ).decode()
        pages[board.iso(d)] = page
    dates = list(pages)
    schedule = [
        [mode, step, shift, [dates[0], *dates[shift::step]]]
        for step in (1, 2, 3)
        for shift in range(1, step + 1)
        for mode in MODES
    ]
    random.Random(34525).shuffle(schedule)
    return {"pages": pages, "caps": LIMITS, "schedule": schedule}


def capture():
    initial = sources()
    r = subprocess.run(
        ["node", str(JS)],
        input=board.encode(inputs()),
        stdout=subprocess.PIPE,
        check=True,
        timeout=145,
    )
    need(initial == sources())
    return {"sources": initial, "record": json.loads(r.stdout)}


def write():
    data = capture()
    raw = board.encode(data) + b"\n"
    tmp = ROOT / "artifacts/ow-dropboard"
    tmp.mkdir(exist_ok=True, parents=True)
    out = tmp / ("screen-" + sha256(raw).hexdigest() + ".json")
    with out.open("xb") as f:
        f.write(raw)
    print(out.name)


def frozen():
    raw = DATA.read_bytes()
    need(sha256(raw).hexdigest() == PIN)
    return json.loads(raw)


def truth():
    """An uninterrupted crossing is defined by ALL 30 independently checked store states."""
    active = {}
    old = {}
    visits = {}
    starts = {}
    ids = set()
    n = 0
    for i, frame in enumerate(frames()):
        now = prices(frame)
        for cap in LIMITS:
            for sku in SKUS:
                key = (cap, sku)
                if now.get(sku, 10**10) > cap:
                    active.pop(key, None)
                elif old.get(sku, 0) > cap:
                    ids.add((*key, i))
                    active[key] = (*key, i)
        old = now
        if frame["read"]:
            at = board.day(frame["read"]["csv"].splitlines()[1].split(",")[0])
            for k in active.values():
                starts.setdefault(k, at)
            visits[at] = (now, active.copy())
            n += 1
    need(n == 26)
    return visits, ids, starts


def expected(mode, visits, starts, at, prev, seen):
    now, active = visits[at]
    before = visits[prev][0]
    candidates = []
    for cap in LIMITS:
        for sku, amt in sorted(now.items()):
            if amt > cap:
                continue
            entry = at
            if mode.startswith("windows."):
                event = active.get((cap, sku))
                if not event or starts[event] < at - 2:
                    continue
                entry = starts[event]
            elif mode == "drops.jsonl":
                if visits[at - 1][0].get(sku, 0) <= cap:
                    continue
            elif before.get(sku, 0) <= cap or (mode == "adjacent" and at != prev + 1):
                continue
            k = (cap, sku, entry)
            if k not in seen:
                candidates.append([cap, sku, board.iso(entry), amt])
                seen.add(k)
    return candidates


def score(data):
    need(data["sources"] == sources())
    inp = inputs()
    visits, ids, starts = truth()
    book = {k: {str(s): Counter() for s in (1, 2, 3)} for k in MODES}
    record = data["record"]
    cursor = iter(record["calls"])
    for row, (mode, step, shift, dates) in zip(
        record["records"], inp["schedule"], strict=True
    ):
        need([row[k] for k in ("mode", "step", "shift")] == [mode, step, shift])
        got = set()
        possible = set()
        seen = set()
        out = book[mode][str(step)]
        out.update(total=len(ids), published=len(starts))
        prev = None
        for date, result in zip(dates, row["out"], strict=True):
            need(result["day"] == date)
            at = board.day(date)
            need(0 < result["us"])
            file = "prices.html" if mode == "adjacent" else mode
            for kind in ("prices.jsonl" if not prev else file, "cart.jsonl"):
                when, name, length, rx, tx = next(cursor)
                need(
                    (when, name) == (date, kind)
                    and 0 < rx < 4096
                    and length < tx < length + 1024
                )
                need(length == len(inp["pages"][date][name].encode()))
                out.update(requests=1, request_bytes=rx, response_bytes=tx, body=length)
                if prev and name != "cart.jsonl":
                    out["offer_body"] += length
            predicted = (
                [] if not prev else expected(mode, visits, starts, at, prev, seen)
            )
            need(predicted == result["candidates"])
            need(
                result["shown"]
                == [[cap, f"{sku} · {amount:,}원"] for cap, sku, _, amount in predicted]
            )
            prev = at
            possible.update(visits[at][1].values())
            for cap, sku, _, amt in predicted:
                need(visits[at][0][sku] == amt)
                identity = visits[at][1].get((cap, sku))
                out["shown"] += 1
                if not identity:
                    out["unsupported"] += 1
                elif result["us"] >= 2000000:
                    out["late"] += 1
                elif identity in got:
                    out["duplicate"] += 1
                else:
                    got.add(identity)
                    out["start"] += starts[identity] == at
            out["visits"] += 1
        need(got <= possible)
        out.update(hits=len(got), reachable=len(possible))
        if mode.startswith("windows."):
            need(got == possible)
    for step in ("1", "2", "3"):
        for mode in MODES:
            z = book[mode][step]
            need(
                z["hits"] + z["unsupported"] + z["late"] + z["duplicate"] == z["shown"]
            )
            need(z["requests"] == 2 * z["visits"])
            peer = book[
                "windows.jsonl" if mode.startswith("windows.") else "prices.html"
            ][step]
            if mode not in ("adjacent", "drops.jsonl"):
                need(
                    all(
                        z[k] == peer[k]
                        for k in ("hits", "unsupported", "duplicate", "start", "late")
                    )
                )
    return book


def main():
    need(sys.argv[1:] in ([], ["--live"]))
    book = score(capture() if sys.argv[1:] else frozen())
    print(
        json.dumps(
            {
                k: [
                    [
                        z["hits"],
                        z["unsupported"],
                        z["duplicate"],
                        z["reachable"],
                        z["total"],
                    ]
                    for z in v.values()
                ]
                for k, v in book.items()
            }
        )
    )


if __name__ == "__main__":
    main()
