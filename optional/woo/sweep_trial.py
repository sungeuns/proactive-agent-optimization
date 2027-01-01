"""Paired 100-item local store observations. Synthetic receivers, no outbound traffic."""

import argparse
import json
import shutil
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from pathlib import Path
from tempfile import TemporaryDirectory

from optional.native_trials import publish as archive
from pao.core import Agent
from pao.demo import offer
from tools import woo_list

from .blind import ms
from .fresh import cart
from .fresh_buyer import emit
from .fresh_origin import process, rpc
from .prices import price, publish, require, stop
from .probe import ROOT, tick
from .reader import CEILING, SKU, price_of
from .screen import Session
from .sweep_wire import KEYS, MARKET, SKUS, Link, origin, pages, scan

REPORT = ROOT / "results/woo-sweep.json"
RETRY_REPORT = REPORT.with_name("woo-sweep-retry.json")
RETRIES = (
    ("fixed_key", 2),
    ("per_quote", 2),
    ("per_quote", 3),
    ("fixed_key", 3),
    ("still_high", 2),
    ("withdrawn", 2),
)
CASES = tuple(("live", slot) for slot in (4, 1, 8, 3, 5, 0, 9, 6, 2, 7)) + (
    ("fee", 2),
    ("revoke", 2),
    ("late", 3),
    ("blackout", 3),
)
STEP = 2400


def clock():
    return int(time.time())


def setup(home, amount):
    seed = home / "seed.db"
    agent = Agent(seed, clock)
    expire = clock() + 120
    book = {}
    for sku in SKUS:
        snapshot = offer(1, total=amount, sku=sku, until=expire)
        sid = agent.propose(
            snapshot,
            "private",
            approved=True,
            ceiling=CEILING,
            kind="price",
            expires=expire,
        )
        agent.decide(sid, snapshot, 1, "start", activate=True)
        book[sku] = sid
    for k in KEYS:
        shutil.copyfile(seed, home / (k + ".db"))
    (home / "watches").write_text(json.dumps(book), encoding="ascii")


def buyer(home, port):
    spec = json.loads(input())
    pairs = list(zip(spec["ids"], SKUS, strict=True))
    book = json.loads((home / "watches").read_bytes())
    users = {k: Agent(home / (k + ".db"), clock) for k in KEYS}
    for agent in users.values():
        with agent.transaction() as db:
            saved = {
                r["sku"]: r["id"]
                for r in db.execute(
                    "SELECT sku,id FROM watches WHERE state='active' AND expires>? AND ceiling=?",
                    (clock() + 20, CEILING),
                )
            }
            require(saved == book, "Missing watch")
    with ExitStack() as stack, ThreadPoolExecutor(len(KEYS)) as pool:
        clients = {k: Link(stack, port) for k in KEYS}
        emit({"ready": True})
        for step in range(5):
            cmd = json.loads(input())
            if cmd == "withdraw":
                for agent in users.values():
                    agent.revoke(book[SKU])
                emit(ms())
                cmd = json.loads(input())
            require(cmd == "read", "Expected a read opportunity")
            jobs = {
                k: pool.submit(scan, c, k, pairs, spec["offset"], step)
                for k, c in clients.items()
            }
            scans = {k: j.result() for k, j in jobs.items()}
            wanted = {}
            for k, r in scans.items():
                for sku in r["candidates"]:
                    if users[k].watch(book[sku])["state"] == "active":
                        require(k not in wanted, "Unexpected second candidate")
                        wanted[k] = sku
            emit({"scans": scans, "wanted": wanted})
            answers = json.loads(input())
            require(answers.keys() == wanted.keys(), "Unrequested quote")
            results = {}
            for k, sku in wanted.items():
                reply, bounds = answers[k]
                amount = price_of(reply)
                require(
                    reply["sku"] == sku and amount and 0 <= ms() - bounds[0] < 2000,
                    "Bad cart",
                )
                version = step + 2
                state = users[k].decide(
                    book[sku],
                    offer(version, total=amount, sku=sku, until=bounds[0] // 1000 + 3),
                    version,
                    # Keep the original arm as a negative control. Replaying
                    # the same observation must keep the same key.
                    "cart" if spec["legacy"] else f"cart-{version}",
                )
                results[k] = [state, ms()]
            emit(results)
        require(json.loads(input()) == "finish", "Unfinished")
        emit(
            {
                k: [[r["sku"], r["total"]] for r in agent.receipts()]
                for k, agent in users.items()
            }
        )


def capture(ask, pool, ids):
    start = ms()
    page = pool.submit(ask, "pages", ids=ids)
    api = pool.submit(price, ask, "native", ids=ids)
    listed = pool.submit(price, ask, "read", plain=True)
    raw = page.result()
    native = api.result()
    compact = listed.result()
    doc = compact["data"]
    require(
        native["status"] == compact["status"] == 200
        and len(raw) == len(doc["items"]) == 100,
        "Incomplete price list",
    )
    a, b = doc["observed"], doc["until"]
    require(
        doc == woo_list.build([native["data"]], MARKET, a, b),
        "Native and list prices differed",
    )
    require(
        [(r["sku"], int(r["schema"]["offers"][0]["price"])) for r in raw]
        == [(s, p) for _, s, p, _ in doc["items"]],
        "Markup and API prices differed",
    )
    built = ms()
    edition = pages(raw, native["data"], doc)
    return edition, {
        "from": start,
        "built": built,
        "to": ms(),
        "observed": a,
        "until": b,
        "amount": doc["items"][-1][2],
        "sql": [native["queries"], compact["queries"]],
    }


def event(ask, pool, server, ids, screen, spec, home):
    kind, slot = spec
    retry = spec in RETRIES
    legacy = not retry or kind == "fixed_key"
    if retry:
        ask("terms", before_coupon=False)
    offset = 99 - (slot * 10 + 4)
    first, times = cart(ask, ids[-1])
    require(first["sku"] == SKU and times[2] == 140000, "Unexpected starting offer")
    setup(home, times[2])
    args = [
        sys.executable,
        "-B",
        "-m",
        "optional.woo.sweep_trial",
        "--buyer",
        str(home),
        "--port",
        str(server.server_port),
    ]
    with process(args) as child:
        require(
            rpc(child, {"ids": ids, "offset": offset, "legacy": legacy})
            == {"ready": True},
            "Buyer restart failed",
        )
        base = (clock() + 2) * 1000
        screen.start(base // 1000, KEYS, coverage_ms=STEP * 5)
        rounds = []
        revoked = None
        for i in range(5):
            tick((base + i * STEP) / 1000)
            change = None
            if retry and i == 3:
                if kind == "withdrawn":
                    revoked = rpc(child, "withdraw")
                before = ms()
                terms = ask("terms", before_coupon=kind != "still_high")
                change = [before, ms(), terms]
            if i in (2, 4):
                if kind == "revoke" and i == 2:
                    revoked = rpc(child, "withdraw")
                value = (99999 if kind == "fee" else 100000) if i == 2 else 150000
                before = ms()
                ask("update", id=ids[-1], price=value)
                change = [before, ms(), value]
            proof = pool.submit(cart, ask, ids[-1])
            edition, build = capture(ask, pool, ids)
            ref = proof.result()
            delayed = (kind == "late" and i == 2) or (
                kind == "blackout" and i in (2, 3)
            )
            if not delayed:
                server.edition = edition
                published = i
            seen = rpc(child, "read")
            jobs = {
                k: pool.submit(cart, ask, ids[SKUS.index(sku)])
                for k, sku in seen["wanted"].items()
            }
            carts = {k: j.result() for k, j in jobs.items()}
            for k, (row, _) in carts.items():
                require(row == ref[0], "Independent quote differed")
            decisions = rpc(child, carts)
            sent = {}
            for k, (state, _) in decisions.items():
                if state == "recorded":
                    require(
                        carts[k][1][2] == 90000 and screen.sent[k] is None,
                        "Unexpected receipt",
                    )
                    sent[k] = ms()
                    screen.sent[k] = sent[k] - base
                    screen.screens[KEYS.index(k)].send("woo_exact", timeout=600)
            done = ms()
            rounds.append(
                {
                    "change": change,
                    "source": build,
                    "edition": published,
                    "ref": ref,
                    **seen,
                    "carts": carts,
                    "decisions": decisions,
                    "sent": sent,
                    "done": done,
                }
            )
            require(done < base + (i + 1) * STEP, "Outside time slot")
        receipts = rpc(child, "finish")
        tick((base + STEP * 5) / 1000)
        valid = kind not in ("fee", "revoke", "still_high", "withdrawn")
        start = rounds[3 if retry else 2]["change"][1] - base
        end = rounds[4]["change"][0] - base
        screens = screen.finish(start=start, end=end, eligible=valid)
        return {
            "spec": spec,
            "offset": offset,
            "base": base,
            "initial": times,
            "withdrawn": revoked,
            "rounds": rounds,
            "receipts": receipts,
            "screens": screens,
        }


def run(save, *, retry):
    from .runtime import store

    with (
        store(prices=True, bytecode=True) as ask,
        ExitStack() as stack,
        ThreadPoolExecutor(10) as pool,
    ):
        items = [{"sku": s, "price": 150000} for s in SKUS]
        id_map = ask("seed", items=items, before_coupon=True)["ids"]
        ids = [id_map[s] for s in SKUS]
        price(ask, "activate")
        token = publish(ask, SKUS)
        server = stack.enter_context(origin())
        screen = Session(stack)
        result = {"versions": ask("versions"), "ids": ids, "series": []}
        for spec in RETRIES if retry else CASES:
            with TemporaryDirectory(prefix="ow-sweep-") as folder:
                t = event(ask, pool, server, ids, screen, spec, Path(folder))
            result["series"].append(t)
            print(
                spec,
                [t["screens"][k]["score"]["outcome"] for k in KEYS],
                max(
                    r["done"] - t["base"] - i * STEP for i, r in enumerate(t["rounds"])
                ),
                flush=True,
            )
            screen.screens.append(screen.screens.pop(0))
            if save:
                archive(
                    ROOT
                    / (
                        "artifacts/sweep-retry-progress.json"
                        if retry
                        else "artifacts/sweep-progress.json"
                    ),
                    json.dumps(result).encode(),
                )
        stop(ask, token)
        result["orders"] = ask("orders")["count"]
        require(not result["orders"], "Unexpected order")
        if save:
            archive(
                RETRY_REPORT if retry else REPORT,
                (
                    json.dumps(result, sort_keys=True, separators=(",", ":")) + "\n"
                ).encode(),
            )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--buyer", type=Path)
    parser.add_argument("--port", type=int)
    parser.add_argument("--save", action="store_true")
    parser.add_argument(
        "--retry",
        action="store_true",
        help="Compare revised checkout keys after a shipping-only change",
    )
    args = parser.parse_args()
    if args.buyer:
        buyer(args.buyer, args.port)
    else:
        run(args.save, retry=args.retry)
