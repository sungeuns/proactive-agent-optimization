"""Measure article discovery and confirmed screen timing with a real CLI per scan."""

import argparse
import hashlib
import json
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from pathlib import Path
from tempfile import TemporaryDirectory

from pao.core import Agent
from tools.offer_updates import article

from .blind import ms
from .fresh import BUYER, cart
from .fresh_buyer import KEYS
from .fresh_origin import process, rpc
from .prices import require
from .probe import ROOT, tick
from .reader import SKU
from .screen import Session
from .updates_reader import BINARY, LANES, local, publish, scan
from .zone_trial import serve

REPORT = ROOT / "results/woo-updates.json"
CASES = (
    "price",
    "shipping",
    "repeat",
    "stale_first",
    "stale_all",
    "early",
    "noise",
    "competing",
    "near_miss",
    "revoked",
)
MODULE = "github.com/Hyaxia/blogwatcher"
SUM = "h1:D09h3g77I+m9Kse8Fh2jCJKc1QcMphwgFQ6H2Y7v+g4="
TICKS = (0, 2000, 4000, 6500, 9300)


def scan_all(server, folder, order, add=False):
    records = {}
    for key in order:
        start = ms()
        server.log.clear()
        record = scan(folder / key, server.base, key, add)
        records[key] = record | {"start": start, "end": ms(), "http": server.log.copy()}
    return records


def public(ask, product):
    row = ask("zones", op="read", id=product)
    require(row["stock"] and row["sku"] == SKU, "Unavailable test item")
    return row["price"], row["zones"]["KR"]


def send(server, row, first, case, step):
    noise = f"메뉴 {min(step + 1, 2)}" if case == "noise" and step >= 0 else ""
    publish(server, row, first, noise, case == "competing")


def grade_inboxes(folder, rows, revoked):
    for k in KEYS:
        user = Agent(folder / k / "watch.db", lambda: ms() // 1000)
        sid = (folder / k / "id").read_text(encoding="ascii")
        got = [s["receipts"][k] for s in rows if k in s["receipts"]]
        actual = user.receipts()
        require(len(actual) == len(got) <= 1, "Multiple or missing receipts")
        if got:
            require(
                all(actual[0][field] == v for field, v in got[0].items()),
                "Wrong record",
            )
        state = "revoked" if revoked else "complete" if got else "active"
        require(user.watch(sid)["state"] == state, "Unexpected permission")


def advance(ask, product, case, i):
    if i == 0 and case == "shipping":
        ask("update", id=product, price=100000)
    if i == 2:
        if case == "shipping":
            ask("zones", op="set", country="KR", before_coupon=True)
        else:
            ask("update", id=product, price=99999 if case == "near_miss" else 100000)
    if i == 4:
        ask("update", id=product, price=150000)


def advertised(case, i, observed, prior):
    price, rule = observed
    if i == 1 and case == "early":
        price = 100000
    if (case == "stale_first" and i == 2) or (case == "stale_all" and i in (2, 3)):
        return prior
    if (price, rule) == (prior["price"], prior["terms"]):
        return prior
    return article(SKU, price, rule, prior["serial"] + 1, ms() // 1000)


def trial(ask, product, screens, pool, case, index):
    with TemporaryDirectory(prefix="ow-updates-") as tmp, ExitStack() as stack:
        folder = Path(tmp)
        server = stack.enter_context(local())
        order = KEYS[index % 8 :] + KEYS[: index % 8]
        ask("zones", op="set", country="KR", before_coupon=case != "shipping")
        _, initial = cart(ask, product)
        require(initial[2] == 140000, "Unexpected initial total")
        price, rule = public(ask, product)
        subprocess.run([*BUYER, tmp, str(initial[2])], cwd=ROOT, check=True, timeout=15)
        previous = None
        if case == "repeat":
            preview = article(SKU, 100000, rule, 1, ms() // 1000 - 3600)
            send(server, preview, preview, case, -1)
            previous = scan_all(server, folder, order, True)
        first = article(SKU, price, rule, 2 if previous else 1, ms() // 1000)
        send(server, first, first, case, -1)
        initial_scan = scan_all(server, folder, order, not previous)
        enrolled = ms()
        buyer = stack.enter_context(
            process([sys.executable, "-B", "-m", "optional.woo.updates_reader", tmp])
        )
        require(
            json.loads(buyer.stdout.readline()) == {"ready": True}, "Failed to restore"
        )
        ready = ms()
        origin = ready // 1000 + 2
        base = origin * 1000
        end = base + TICKS[-1]
        screens.start(origin, KEYS, coverage_ms=TICKS[-1] + 1400)
        rows = []
        published = first
        revoked = None
        for i, due in enumerate(TICKS):
            tick((base + due) / 1000)
            before = ms()
            if case == "revoked" and i == 1:
                require(rpc(buyer, "revoke") == {"active": 0}, "Revocation failed")
                revoked = ms()
            advance(ask, product, case, i)
            changed = ms()
            reference = pool.submit(cart, ask, product)
            observed = public(ask, product)
            published = advertised(case, i, observed, published)
            send(server, published, first, case, i)
            scans = scan_all(server, folder, order if i % 2 == 0 else order[::-1])
            hints = {k: v["new"] for k, v in scans.items()}
            orders, receipts, issued = serve(
                ask, product, buyer, pool, screens, hints, end
            )
            _, truth = reference.result()
            require(
                all(c[2:] == truth[2:] for c in orders.values()), "Cart disagreement"
            )
            rows.append(
                {
                    "from": before,
                    "changed": changed,
                    "to": ms(),
                    "observed": observed,
                    "published": published,
                    "scans": scans,
                    "carts": orders,
                    "receipts": receipts,
                    "issued": issued,
                    "oracle": truth,
                }
            )
        eligible = rows[2]["oracle"][2] <= 100000 and revoked is None
        traces = screens.finish(
            start=rows[2]["changed"] - base, end=end - base, eligible=eligible
        )
        grade_inboxes(folder, rows, revoked)
        return {
            "case": case,
            "order": order,
            "initial": initial,
            "prehistory": previous,
            "first": first,
            "initial_scan": initial_scan,
            "enrolled": enrolled,
            "ready": ready,
            "base": base,
            "end": end,
            "revoked": revoked,
            "rows": rows,
            "eligible": eligible,
            "screens": traces,
        }


def run(save):
    from .runtime import store

    version = subprocess.check_output(["go", "version", "-m", BINARY], text=True)
    require(f"mod\t{MODULE}\tv0.0.4\t{SUM}" in version, "Wrong reader build")
    with (
        store(bytecode=True) as ask,
        ExitStack() as stack,
        ThreadPoolExecutor(9) as pool,
    ):
        product = ask(
            "seed", items=[{"sku": SKU, "price": 150000}], before_coupon=True
        )["ids"][SKU]
        ask("zones", op="setup")
        screens = Session(stack)
        report = {
            "blogwatcher": "0.0.4",
            "module_sum": SUM,
            "binary_sha256": hashlib.sha256(BINARY.read_bytes()).hexdigest(),
            "versions": ask("versions"),
            "lanes": LANES,
            "trials": [],
        }
        for index, case in enumerate(CASES):
            item = trial(ask, product, screens, pool, case, index)
            report["trials"].append(item)
            print(
                case,
                [e["score"]["outcome"] for e in item["screens"].values()],
                flush=True,
            )
            if save:
                (ROOT / "artifacts/update-progress.json").write_text(json.dumps(report))
            screens.screens.append(screens.screens.pop(0))
        report["orders"] = ask("orders")["count"]
        require(not report["orders"], "Unexpected orders")
        return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--save", action="store_true")
    args = parser.parse_args()
    data = run(args.save)
    if args.save:
        REPORT.write_text(
            json.dumps(data, sort_keys=True, separators=(",", ":")) + "\n"
        )
