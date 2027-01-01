"""Isolated one-item guest carts with an in-process token for a second Store API read."""

import argparse
import hashlib
import json
import secrets
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from pathlib import Path
from threading import BoundedSemaphore, Lock
from unittest.mock import patch

from tools import store_clock as clock
from tools.sale_times import require

from . import counter_woo as lab
from . import mismatch_woo as seller

REPORT = lab.REPORT.with_name("sprint-woo.json")
ROLE = "if ($role==='sprint_woo') {require __DIR__.'/../sprint_woo.php';exit(1);}\n"
CART = clock.API + "cart"
POLICY = {"item": [11, "LEAD-B", 100000], "postal": "04524"}


@contextmanager
def fixture():
    """counter_woo.fixture plus ('rest', 'GET', cart_path, local_token, None)."""
    native = lab.previous.woo.native
    store = native.runtime.store
    shop = native.shop
    ask = None

    @contextmanager
    def capture():
        nonlocal ask
        with shop() as result:
            ask = result[0]
            yield result

    @contextmanager
    def route(*args, **kwargs):
        path = native.runtime.HERE / "bootstrap.php"
        require(
            path.parent.parent == Path("/tmp") and path.parent.name.startswith("tmp")
        )
        source = path.read_text()
        marker = "ob_start();"
        require(source.count(marker) == 1)
        init = """if ($role==='sprint_woo' && isset($input['token'])) {
    $_SERVER['REQUEST_URI']='/wp-json/wc/store/v1/cart';
    $_SERVER['HTTP_CART_TOKEN']=$input['token'];
}
"""
        path.write_text(source.replace(marker, init + marker))
        with store(*args, **kwargs) as handle:
            yield handle

    with (
        patch.object(native, "ROLE", native.ROLE + ROLE + seller.ROLE),
        patch.object(native, "shop", capture),
        patch.object(native.runtime, "store", route),
        lab.fixture() as get,
    ):
        tokens = set()
        lock = Lock()
        gate = Lock()
        slots = BoundedSemaphore(4)

        def dispatch(cmd):
            if isinstance(cmd, tuple) and cmd[:1] == ("seller",):
                _, op = cmd
                if op == "invalidate":
                    return ask("sprint_woo", op=op)
                require(
                    op
                    in (
                        "snapshot",
                        "cheaper",
                        "dearer",
                        "minimum",
                        "raise_minimum",
                        "disable",
                        "enable",
                    )
                )
                return ask("mismatch_woo", op=op)
            if not isinstance(cmd, tuple) or cmd[:1] != ("rest",):
                return get(cmd)
            _, verb, path, token, body = cmd
            if verb == "GET" and path == CART and token is not None:
                require(isinstance(token, str) and token and body is None)
                with lock:
                    require(token in tokens)
                result = ask("sprint_woo", token=token)
            else:
                result = get(cmd)
                if path != CART + "/add-item":
                    return result
            status, key, _ = result
            if status in (200, 201) and key:
                with lock:
                    tokens.add(key)
            return result

        def f(cmd):
            write = (
                isinstance(cmd, str)
                and cmd in (*lab.STEPS, "packing:on", "packing:off")
                or isinstance(cmd, tuple)
                and cmd[:1] == ("seller",)
            )
            count = 4 if write else 1
            with gate:
                for _ in range(count):
                    slots.acquire()
            try:
                return dispatch(cmd)
            finally:
                for _ in range(count):
                    slots.release()

        try:
            yield f
        finally:
            tokens.clear()


N = 100
WINDOW = 6000
BASE = [97500, 2500, 2200, 102200]
DEAL = [97500, 2500, 0, 100000]


def ms():
    return time.monotonic_ns() // 1000000


def request(f, prior, start):
    """Return evidence without identifiers, plus in-memory handles for the caller."""
    row = {"begin": ms() - start, "calls": []}
    keys = []

    def fetch(path, token, payload):
        code, key, body, *extra = f(
            ("rest", "POST" if payload else "GET", path, token, payload)
        )
        if extra:
            require(prior is not None)
            (row["seen"],) = extra
        require(code == (201 if path.endswith("add-item") else 200))
        require(isinstance(key, str) and key)
        keys.append(key)
        raw = clock.compact(body)
        size = len(clock.compact(payload)) if payload else 0
        row["calls"].append([ms() - start, code, size, len(raw)])
        return raw, key

    if prior is None:
        values = clock.fresh(fetch, POLICY, lambda: None)
    else:
        raw, _ = fetch(CART, prior, None)
        cart = json.loads(raw.decode(), object_pairs_hook=clock.distinct)
        values = clock.decode_cart(cart, POLICY["item"], POLICY["postal"])
    row.update(done=ms() - start, values=values)
    return row, keys


def compare(f):
    cart = f("cart:11")
    require(cart["sku"] == POLICY["item"][1])
    return [cart[k] for k in ("unit", "shipping", "fee", "total")]


def wave(f, pool, timer, prior, timed):
    require(compare(f) == BASE)
    if timed:
        require(f("packing:off")["fee"] == 0)
    at = clock.millis()
    start = ms()

    def close():
        time.sleep(max(0, (start + WINDOW - ms()) / 1000))
        began = ms() - start
        require(f("packing:on")["fee"] == 2200)
        return [began, ms() - start]

    future = timer.submit(close) if timed else None
    inputs = prior if prior else [None] * N
    jobs = [(ms() - start, pool.submit(request, f, k, start)) for k in inputs]
    rows = []
    keys = []
    for issued, job in jobs:
        row, handles = job.result()
        row["issued"] = issued
        rows.append(row)
        keys.append(handles)
    done = ms() - start
    end = future.result() if future else None
    require(compare(f) == BASE)
    distinct = [len(set(column)) for column in zip(*keys, strict=True)]
    require(all(count == N for count in distinct))
    out = {
        "at": at,
        "timed": timed,
        "fresh": prior is None,
        "unique": distinct,
        "rows": rows,
        "close": end,
        "finish_ms": done,
    }
    return out, [k[-1] for k in keys]


def series(f, reuse):
    """Check the original rate, two drops and an intervening high quote."""
    waves = []
    keys = None
    with (
        ThreadPoolExecutor(max_workers=4) as pool,
        ThreadPoolExecutor(max_workers=1) as timer,
    ):
        for timed in (False, True, False, True):
            row, keys = wave(f, pool, timer, keys if reuse else None, timed)
            waves.append(row)
            print(
                "reuse",
                reuse,
                "timed",
                timed,
                "finish",
                row["finish_ms"],
                "in window",
                sum(x["done"] < WINDOW and x["values"] == DEAL for x in row["rows"]),
                flush=True,
            )
    return {"reuse": reuse, "waves": waves}


STEPS = (
    "fee",
    "dearer",
    "packing:off",
    "minimum",
    "disable",
    "enable",
    "raise_minimum",
    "invalidate",
    "cheaper",
    "invalidate",
    "packing:on",
    "before_again",
    "sale_again",
    "shipping_again",
)


def controls(f):
    """Compare first-session reads with independent quotes after normal seller edits."""
    keys = []
    steps = []
    with ThreadPoolExecutor(max_workers=4) as pool:
        for name in STEPS:
            if name != "fee":
                if name in lab.STEPS or name.startswith("packing:"):
                    f(name)
                else:
                    f(("seller", name))
            snap = f(("seller", "snapshot"))
            at = clock.millis()
            start = ms()
            jobs = [pool.submit(request, f, k, start) for k in [None, *keys]]
            rows = [job.result() for job in jobs]
            fresh, *prior = [r for r, _ in rows]
            require(compare(f) == fresh["values"])
            keys = [h[-1] for _, h in rows[1:]]
            if name in ("fee", "dearer", "minimum"):
                keys.append(rows[0][1][-1])
            require(len(keys) == len(set(keys)))
            steps.append(
                {
                    "step": name,
                    "at": at,
                    "terms": snap["terms"],
                    "cache": snap["shipping_cache"],
                    "fresh": fresh,
                    "prior": prior,
                }
            )
            print(
                name, fresh["values"][-1], [r["values"][-1] for r in prior], flush=True
            )
    return steps


def measure():
    stores = []
    data = {"window": WINDOW, "n": N, "workers": 4, "stores": stores}
    for order in ((False, True), (True, False)):
        with fixture() as f:
            for stage in ("before", "sale", "shipping", "fee"):
                f(stage)
            store = {"series": [series(f, arm) for arm in order]}
            stores.append(store)
            store["controls"] = controls(f)
    return data


def guarded_stores():
    from . import sprint_guard

    plugin = REPORT.parents[1] / "woocommerce/offerwatch-sprint/offerwatch-sprint.php"
    digest = hashlib.sha256(plugin.read_bytes()).hexdigest()
    stores = []
    for _ in range(2):
        with sprint_guard.store() as shop:

            def read(cmd):
                if (
                    isinstance(cmd, tuple)
                    and cmd[:3] == ("rest", "GET", CART)
                    and cmd[3] is not None
                ):
                    nonce = secrets.token_hex(16)
                    code, key, obj, echo, seen = shop(cmd, nonce)
                    require(echo == nonce and seen > 0)
                    return code, key, obj, seen
                return shop(cmd)

            for stage in ("before", "sale", "shipping", "fee"):
                read(stage)
            stores.append({"series": [series(read, True)], "controls": controls(read)})
            require(hashlib.sha256(plugin.read_bytes()).hexdigest() == digest)
    return {"plugin_sha256": digest, "stores": stores}


def check_row(row, fresh, queued=False, guarded=False):
    keys = {"begin", "calls", "done", "values"}
    if guarded and not fresh:
        keys.add("seen")
        require(type(row.get("seen")) is int and row["seen"] > 0)
    if queued:
        keys.add("issued")
    require(set(row) == keys and 0 <= row.get("issued", 0) <= row["begin"])
    marks = [row["begin"]]
    expected = [(200, 0), (200, 152), (201, 22)] if fresh else [(200, 0)]
    for (stamp, code, sent, received), pair in zip(row["calls"], expected, strict=True):
        require(
            (code, sent) == pair
            and type(received) is int
            and 0 < received <= clock.LIMIT
        )
        marks.append(stamp)
    marks.append(row["done"])
    require(marks == sorted(marks))
    unit, shipping, fee, total = row["values"]
    require(
        unit in (111000, 97500)
        and shipping in (0, 2500, 4000)
        and fee in (0, 2200)
        and total == unit + shipping + fee
    )


def summary(block, guarded=False):
    reuse = block["reuse"]
    require(type(reuse) is bool and len(block["waves"]) == 4)
    require(not guarded or reuse)
    batches = []
    qualified = []
    ages = []
    last = 0
    for i, batch in enumerate(block["waves"]):
        timed = i % 2 == 1
        fresh = i == 0 or not reuse
        require(batch["timed"] is timed and batch["fresh"] is fresh)
        require(batch["unique"] == [N] * (3 if fresh else 1) and batch["at"] >= last)
        finished = 0
        if timed:
            started, finished = batch["close"]
            require(WINDOW <= started <= finished)
        else:
            require(batch["close"] is None)
        rows = batch["rows"]
        require(len(rows) == N)
        early = []
        for pos, row in enumerate(rows):
            check_row(row, fresh, True, guarded)
            require(row["done"] <= batch["finish_ms"])
            require(row["values"] in (BASE, DEAL))
            if not timed or row["begin"] >= finished:
                require(row["values"] == BASE)
            if timed and row["done"] < WINDOW:
                require(row["values"] == DEAL)
                early.append(pos)
            if not fresh:
                initial = block["waves"][0]
                ages.append(
                    batch["at"]
                    + row["begin"]
                    - initial["at"]
                    - initial["rows"][pos]["done"]
                )
        if timed:
            qualified.append(set(early))
        last = batch["at"] + max(batch["finish_ms"], finished)
        requests = [call for row in rows for call in row["calls"]]
        batches.append(
            {
                "success": len(early) if timed else None,
                "late_low": sum(
                    r["done"] >= WINDOW and r["values"] == DEAL for r in rows
                ),
                "late_high": sum(timed and r["values"] == BASE for r in rows),
                "calls": len(requests),
                "sent": sum(x[2] for x in requests),
                "received": sum(x[3] for x in requests),
                "finish_ms": batch["finish_ms"],
            }
        )
    return {
        "reuse": reuse,
        "batches": batches,
        "both_windows": len(qualified[0] & qualified[1]),
        "either_window": len(qualified[0] | qualified[1]),
        "checks": sum(map(len, qualified)),
        "age_ms": [min(ages), max(ages)] if ages else None,
        **{k: sum(b[k] for b in batches) for k in ("calls", "sent", "received")},
    }


def control_summary(steps, guarded=False):
    n = wrong = high = low = 0
    previous = None
    repaired = []
    for i, (entry, name) in enumerate(zip(steps, STEPS, strict=True)):
        require(entry["step"] == name and len(entry["prior"]) == n)
        if previous:
            require(entry["at"] > previous["at"])
        fresh = entry["fresh"]
        check_row(fresh, True)
        terms = entry["terms"]
        unit = 111000 if name == "before_again" else 97500
        fee = 2200 if name in ("fee", "dearer", "packing:on") else 0
        free = terms["enabled"] and unit >= terms["minimum"]
        delivery = 0 if free else terms["cost"]
        require(terms["flat_enabled"] and fresh["values"][:3] == [unit, delivery, fee])
        for prior in entry["prior"]:
            check_row(prior, False, guarded=guarded)
            price, _, charge, total = prior["values"]
            require(price == unit and charge == fee)
            new = fresh["values"][-1]
            wrong += total != new
            high += total > 100000 >= new
            low += total <= 100000 < new
        if name == "invalidate":
            require(terms == previous["terms"] and previous["cache"] != entry["cache"])
            require(all(x["values"] == fresh["values"] for x in entry["prior"]))
            repaired.append(
                sum(x["values"] != fresh["values"] for x in previous["prior"])
            )
        elif 0 < i < 11:
            require(entry["cache"] == previous["cache"])
        if name in ("fee", "dearer", "minimum"):
            n += 1
        previous = entry
    return {
        "pairs": sum(len(e["prior"]) for e in steps),
        "wrong": wrong,
        "false_low": low,
        "false_high": high,
        "repaired": repaired,
    }


def grade_stores(stores, guarded):
    result = []
    orders = ((True,), (True,)) if guarded else ((False, True), (True, False))
    for store, order in zip(stores, orders, strict=True):
        require(tuple(x["reuse"] for x in store["series"]) == order)
        result.append(
            {
                "series": [summary(x, guarded) for x in store["series"]],
                "controls": control_summary(store["controls"], guarded),
            }
        )
    return result


def grade(data):
    require((data["window"], data["n"], data["workers"]) == (WINDOW, N, 4))
    report = {"baseline": grade_stores(data["stores"], False)}
    if "guard" in data:
        digest = data["guard"]["plugin_sha256"]
        require(
            isinstance(digest, str)
            and len(digest) == 64
            and bytes.fromhex(digest).hex() == digest
        )
        report["guard"] = grade_stores(data["guard"]["stores"], True)
    return report


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    actions = cli.add_mutually_exclusive_group()
    actions.add_argument("--measure", action="store_true", help="repeat all four shops")
    actions.add_argument(
        "--guard", action="store_true", help="refresh only the guarded shops"
    )
    args = cli.parse_args()
    if args.measure or args.guard:
        result = measure() if args.measure else json.loads(REPORT.read_bytes())
        grade(result)
        result["guard"] = guarded_stores()
        grade(result)
        REPORT.write_bytes(clock.compact(result) + b"\n")
    print(json.dumps(grade(json.loads(REPORT.read_bytes())), indent=2))
