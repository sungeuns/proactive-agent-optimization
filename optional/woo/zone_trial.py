"""Pair visible HTML and a typed shipping block on isolated notification desktops."""

import argparse
import json
import secrets
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from tempfile import TemporaryDirectory

from tools.zone_offer import COUNTRIES, render

from . import zone_text
from .blind import ms
from .fresh import BUYER, cart
from .fresh_buyer import KEYS
from .fresh_origin import process, rpc
from .prices import require
from .probe import ROOT, tick
from .reader import CEILING, SKU
from .screen import Session
from .zone_reader import LABELS, TYPED

REPORT = ROOT / "results/woo-zone-trial.json"
CASES = ("stable", "reword", "english", "first_stale", "all_stale", "near_miss")
TICKS = (0, 3, 6, 9, 12, 15)
TEXT_REPORT = REPORT.with_name("woo-zone-text.json")
TEXT_CASES = (*CASES, "conflict")


def layout(case, offset):
    style = "en" if case == "english" else "ko"
    change = offset >= 6 and case != "stable"
    return (style + "_alt" if change else style), (
        COUNTRIES[::-1] if change else COUNTRIES
    )


def documents(data, style, order):
    pages = [render(data, style=style, order=order, typed=b) for b in (False, True)]
    return {key: pages[int(key in TYPED)] for key in KEYS}


def serve(ask, product, buyer, pool, screens, pages, deadline=None):
    wanted = rpc(buyer, pages)
    pending = {key: pool.submit(cart, ask, product) for key in wanted}
    outcomes = {k: v.result() for k, v in pending.items()}
    receipts = rpc(buyer, {key: pair[0] for key, pair in outcomes.items()})
    issued = {}
    for key, row in receipts.items():
        require(
            row["sku"] == SKU
            and row["total"] == outcomes[key][1][2] == 90000
            and screens.sent[key] is None,
            "Unexpected or duplicate receipt",
        )
        now = ms()
        duration = zone_text.lifetime(now, deadline) if deadline else 750
        issued[key] = [now, duration]
        if duration is not None:
            screens.sent[key] = now - screens.origin
            screens.screens[KEYS.index(key)].send("woo_exact", timeout=duration)
    return {key: pair[1] for key, pair in outcomes.items()}, receipts, issued


def edit(ask, country, value, due):
    tick(due / 1000)
    start = ms()
    response = ask("zones", op="set", country=country, before_coupon=value)
    require(response["before_coupon"] is value, "Failed store update")
    return [start, ms()]


def trial(case, *, text=False):
    from .runtime import store

    with (
        store() as ask,
        TemporaryDirectory(prefix="ow-zone-") as home,
        ExitStack() as stack,
        ThreadPoolExecutor(11) as pool,
    ):
        product = ask(
            "seed", items=[{"sku": SKU, "price": 150000}], before_coupon=False
        )["ids"][SKU]
        ask("zones", op="setup")
        worker = None
        if text:
            worker = zone_text.start(stack)
            baseline = ask("zones", op="read", id=product)
            zone_text.read(worker, zone_text.sources(baseline, "ko", COUNTRIES))
        screens = Session(stack)
        _, initial = cart(ask, product)
        subprocess.run(
            [*BUYER, home, str(initial[2])], cwd=ROOT, check=True, timeout=15
        )
        enrolled = ms()
        module = "optional.woo.zone_text" if text else "optional.woo.zone_reader"
        buyer = stack.enter_context(process([sys.executable, "-B", "-m", module, home]))
        require(json.loads(buyer.stdout.readline()) == {"ready": True}, "Unready buyer")
        ready = ms()
        origin = ready // 1000 + 3
        base = origin * 1000
        begin = base + 7700 + secrets.randbelow(401)
        end = base + 14400
        selected = ms()
        amount = 99999 if case == "near_miss" else 100000
        ask("update", id=product, price=amount)
        screens.start(origin, KEYS, coverage_ms=16500)
        tasks = [
            pool.submit(edit, ask, "JP", True, base + 1850),
            pool.submit(edit, ask, "KR", True, begin),
            pool.submit(edit, ask, "KR", False, end),
        ]
        rows = []
        for i, offset in enumerate(TICKS):
            tick(origin + offset)
            before = ms()
            reference = pool.submit(cart, ask, product)
            data = ask("zones", op="read", id=product)
            built = ms()
            stale = (case == "first_stale" and offset == 9) or (
                case == "all_stale" and offset in (9, 12)
            )
            index = 2 if stale else i
            source = rows[index]["data"] if stale else data
            style, order = layout(case, TICKS[index])
            if text:
                bodies = zone_text.sources(source, style, order, case == "conflict")
                pages, readout = zone_text.read(worker, bodies)
                extracted = ms()
            else:
                pages = documents(source, style, order)
            orders, receipts, issued = serve(
                ask, product, buyer, pool, screens, pages, end if text else None
            )
            _, truth = reference.result()
            require(
                all(c[2:] == truth[2:] for c in orders.values()),
                "Guest cart disagreement",
            )
            rows.append(
                {
                    **(
                        {"reader": readout, "extracted": extracted, "issued": issued}
                        if text
                        else {}
                    ),
                    "from": before,
                    "built": built,
                    "to": ms(),
                    "data": data,
                    "source": index,
                    "oracle": truth,
                    "carts": orders,
                    "receipts": receipts,
                }
            )
        writes = [task.result() for task in tasks]
        tick(origin + 16.9)
        eligible = any(row["oracle"][2] <= CEILING for row in rows)
        traces = screens.finish(
            start=writes[1][1] - base, end=end - base, eligible=eligible
        )
        return {
            "case": case,
            "versions": ask("versions"),
            "orders": ask("orders")["count"],
            "initial": initial,
            "enrolled": enrolled,
            "ready": ready,
            "selected": selected,
            "origin": origin,
            "begin": begin,
            "end": end,
            "writes": writes,
            "rows": rows,
            "screens": traces,
        }


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--save", action="store_true")
    p.add_argument(
        "--text", action="store_true", help="run installed web_fetch follow-up instead"
    )
    args = p.parse_args()
    report = {"arms": zone_text.LABELS if args.text else LABELS, "trials": []}
    for case in TEXT_CASES if args.text else CASES:
        record = trial(case, text=args.text)
        report["trials"].append(record)
        print(
            case,
            [
                (k, v["score"]["outcome"], v["score"]["flags"])
                for k, v in record["screens"].items()
            ],
            flush=True,
        )
    if args.save:
        (TEXT_REPORT if args.text else REPORT).write_text(
            json.dumps(report, sort_keys=True, separators=(",", ":")) + "\n",
            encoding="utf-8",
        )
