"""Do independent successful guest carts reserve the last unit in this disposable shop?"""

import json
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import patch

from tools import sprint
from tools.sale_times import require

from . import runtime

REPORT = runtime.ROOT / "results/scarcity-woo.json"
ENTRY = """
if ($role==='scarcity' && $input['op']==='rest') {
    $_SERVER['REQUEST_METHOD']=in_array($input['path'],['products','cart'],true)?'GET':'POST';
    $_SERVER['REQUEST_URI']='/wp-json/wc/store/v1/'.$input['path'];
    if (isset($input['key'])) $_SERVER['HTTP_CART_TOKEN']=$input['key'];
}
"""
ROLE = "if ($role==='scarcity') {require __DIR__.'/scarcity.php'; exit(1);}\n"
POLICY = {"item": [10, "LAST-LAMP", 100000], "shipping": 2500}
WAVES = [(1, False, 100), (2, False, 20), (3, False, 20), (1, True, 20), (3, True, 20)]


@contextmanager
def shop():
    base = runtime.HERE
    source = (base / "bootstrap.php").read_text()
    for marker, body in [
        ("if ($role==='store_return')", ROLE),
        ("$_SERVER['REMOTE_ADDR']='127.0.0.1';", ENTRY),
    ]:
        require(source.count(marker) == 1)
        source = source.replace(marker, body + marker)
    source = source.replace("__DIR__", "'" + str(base).replace("'", "\\'") + "'")
    with (
        tempfile.TemporaryDirectory(dir="/tmp") as tmp,
        patch.object(runtime, "HERE", Path(tmp)),
    ):
        (Path(tmp) / "bootstrap.php").write_text(source)
        with runtime.store(zone="Asia/Seoul", bytecode=True) as ask:
            require(ask("scarcity", op="setup") == {"product": 10})
            yield ask


def ms():
    return time.monotonic_ns() // 1_000_000


def fetch(ask, path, key, start):
    before = ms() - start
    r = ask("scarcity", op="rest", path=path, key=key)
    done = ms() - start
    status = r["status"]
    raw = r["raw"].encode()
    require(r["bytes"] == len(raw))
    body = json.loads(raw)
    log = [path, before, done, status, r["request"], len(raw)]
    return body, r["key"], log


def public(ask, start):
    data, _, call = fetch(ask, "products", None, start)
    require(call[3] == 200 and len(data) == 1)
    p = data[0]
    return {"call": call, "product": p}


def observe(body, status):
    if status != 200 and status != 201:
        return {"reject": body["code"]}
    require(body["coupons"] == [] and len(body["items"]) <= 1)
    items = body["items"]
    item = items[0] if items else {}
    try:
        valid = sprint.inspect_cart(sprint.c.compact(body), POLICY) == [
            97500,
            2500,
            0,
            100000,
        ]
    except (ValueError, KeyError, TypeError, IndexError):
        valid = False
    t = body["totals"]
    require(t["currency_code"] == "KRW" and t["currency_minor_unit"] == 0)
    return {
        "count": body["items_count"],
        "id": item.get("id"),
        "sku": item.get("sku"),
        "quantity": item.get("quantity"),
        "low": item.get("low_stock_remaining"),
        "maximum": item.get("quantity_limits", {}).get("maximum"),
        "errors": [x["code"] for x in body["errors"]],
        "unit": t["total_items"],
        "shipping": t["total_shipping"],
        "total": t["total_price"],
        "valid": valid,
    }


def cart(ask, prior, start):
    stages = ("cart",) if prior else ("cart", "cart/update-customer", "cart/add-item")
    calls = []
    handles = []
    key = prior
    for path in stages:
        body, key, log = fetch(ask, path, key, start)
        if len(calls) < len(stages) - 1:
            require(
                log[3] == 200
                and isinstance(key, str)
                and key
                and body["items"] == []
                and not body["errors"]
                and not body["coupons"]
            )
        handles.append(key)
        calls.append(log)
    return {"calls": calls, "seen": observe(body, log[3])}, handles


def batch(ask, pool, start, prior, new_sessions):
    begin = ms() - start
    pending = [pool.submit(cart, ask, old, start) for old in prior]
    rows = []
    handles = []
    for job in pending:
        data, keys = job.result()
        rows.append(data)
        handles.append(keys)
    done = ms() - start
    distinct = [
        len({k for k in stage if k is not None}) for stage in zip(*handles, strict=True)
    ]
    if prior[0] is None:
        keys = {x[0] for x in handles}
        require(
            None not in keys
            and len(keys) == len(rows)
            and new_sessions.isdisjoint(keys)
        )
        new_sessions.update(keys)
    return {"begin": begin, "done": done, "unique": distinct, "rows": rows}, [
        keys[-1] for keys in handles
    ]


def measure():
    start = ms()
    sessions = set()
    with shop() as ask, ThreadPoolExecutor(max_workers=3) as pool:
        data = {"versions": ask("versions"), "workers": 3, "waves": []}
        for qty, hidden, n in WAVES:
            print("stock", qty, "hidden", hidden, "guests", n, flush=True)
            wave = {"qty": qty, "hidden": hidden, "guests": n}

            def save(q, hidden=hidden):
                before = ms() - start
                require(
                    ask("scarcity", op="set", stock=q, hidden=hidden) == {"saved": 10}
                )
                return [before, ms() - start]

            def snapshot():
                before = ms() - start
                inventory = ask("scarcity", op="inventory")
                product = public(ask, start)
                return {"begin": before, "inventory": inventory, **product}

            def run(prior):
                return batch(ask, pool, start, prior, sessions)

            wave["setup"] = save(qty)
            wave["before"] = snapshot()
            wave["fresh"], keys = run([None] * n)
            require(all(keys))
            wave["after_add"] = snapshot()
            wave["repeat"], keys = run(keys)
            require(all(keys))
            wave["after_repeat"] = snapshot()
            wave["drop"] = save(0)
            wave["zero"] = snapshot()
            wave["existing_zero"], zero_keys = run(keys)
            wave["new_zero"], _ = run([None])
            wave["after_zero"] = snapshot()
            wave["restore"] = save(qty)
            wave["back"] = snapshot()
            wave["existing_back"], _ = run([zero_keys[0] or keys[0]])
            wave["new_back"], _ = run([None])
            wave["after_back"] = snapshot()
            data["waves"].append(wave)
    data["distinct_openings"] = len(sessions)
    return data


if __name__ == "__main__":
    import argparse

    from ..scarcity_check import verify

    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument(
        "--measure",
        required=True,
        action="store_true",
        help="replace measurements from an isolated Woo store",
    )
    cli.parse_args()
    observed = measure()
    verify(observed)
    REPORT.write_bytes(sprint.c.compact(observed) + b"\n")
