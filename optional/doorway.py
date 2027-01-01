"""Close a real browser and relaunch an offline agent with two fixed, timed reads."""

import argparse
import json
import time
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from pathlib import Path
from tempfile import TemporaryDirectory

from tools import doorway_plugin, signpost_plugin
from tools.sale_times import require, unique

from . import fold
from .signpost import ORIGIN
from .woo import prices, runtime

ROOT = runtime.ROOT
OUT = ROOT / "results/measured/doorway.json"
PLAN = ROOT / "research/doorway-plan.ko.md"
SKUS = [f"DP{i:02d}" for i in range(1, 13)]
MODES = ["html", "schema", "learn", "link", "inline", "native"]
SCENES = [("sale", i) for i in range(12)] + [
    ("fee", 0),
    ("out", 0),
    ("omitted", 0),
    ("omitted", 9),
    ("revoked", 2),
]
PERIOD = 3600
LENGTH = PERIOD * 2


def ms():
    return time.time_ns() // 1000000


def enroll(ask, pretty, file):
    def dw(op, **kw):
        return ask("doorway", op=op, **kw)

    ids = ask(
        "seed", items=[{"sku": s, "price": 150000} for s in SKUS], before_coupon=True
    )["ids"]
    require(prices.price(ask, "activate")["activated"])
    require(dw("enable", pretty=pretty)["enabled"])
    if pretty:
        require(dw("refresh")["refreshed"])
    prices.closed(prices.price(ask, "read"))
    require(dw("doc")["status"] == 404)
    for key in ("login", "cookie", "filter"):
        prices.closed(dw("doc", mode="inline", **{key: True}))
    doc = dw("doc", mode="link")
    require(doc["status"] == 200 and "no-store" in doc["cache"])
    pages = {
        mode: dw("page", mode=mode, index=0) for mode in ("base", "inline", "link")
    }
    require(
        "data-doorway=" not in dw("page", mode="inline", index=0, cookie=True)["html"]
    )
    links = ask("map", ids=[ids[s] for s in SKUS])["links"]
    items = [
        {"sku": s, "id": ids[s], "url": url} for s, url in zip(SKUS, links, strict=True)
    ]
    record = {
        "origin": ORIGIN,
        "limit": 100000,
        "coupon": 10000,
        "end": int(time.time()) + 1200,
        "approved": True,
        "items": items,
    }
    with fold.observer(doorway=True) as (browser, send, get):
        send(
            {
                "op": "save",
                "file": file,
                "record": record,
                "pages": {k: v["html"] for k, v in pages.items()},
            }
        )
        saved = get()
        require(
            saved
            == {
                "count": 12,
                "hints": {
                    "base": None,
                    "inline": {"root": int(pretty), "direct": True},
                    "link": {"root": int(pretty), "direct": False},
                },
                "errors": [],
            },
            str(saved),
        )
    return browser, items, saved, doc["data"]


def public(ask, items, req, profile):
    kind = req["kind"]
    if kind == "page":
        r = ask("doorway", op="page", index=req["index"])
        require(r["url"] == req["url"])
        return {"status": 200, "url": r["url"], "data": r["html"]}, r["bytes"]
    if kind == "native":
        r = prices.price(ask, "native", ids=[v["id"] for v in items])
        url = None
    elif kind == "prices":
        r = prices.price(ask, "read")
        url = profile["endpoint"]
    else:
        require(kind == "doc")
        r = ask("doorway", op="doc", mode="link")
        url = profile["endpoint"].removesuffix("prices") + "doorway"
        require(r["data"] == profile)
    require(req["url"] == url)
    return {"status": r["status"], "url": url, "data": r["data"]}, r["bytes"]


def wake(ask, items, send, get, pool, profile, at, rotation):
    time.sleep(max(0, (at - ms()) / 1000))
    send({"op": "request"})
    row = get()
    tasks = {}
    order = MODES[rotation:] + MODES[:rotation]
    for key in order:
        if key not in row["requests"]:
            continue
        request = row["requests"][key]
        tasks[pool.submit(public, ask, items, request, profile)] = ("read", key)
    logs = {}
    while tasks:
        done, _ = wait(tasks, return_when=FIRST_COMPLETED)
        for task in done:
            op, key = tasks.pop(task)
            req = row["requests"][key]
            if op == "read":
                response, num = task.result()
                send(
                    {
                        "op": "read",
                        "key": key,
                        "index": req["index"],
                        "response": response,
                    }
                )
                ref = get()
                require(ref["key"] == key)
                logs[key] = {
                    "kind": req["kind"],
                    "index": req["index"],
                    "status": response["status"],
                    "bytes": num,
                    "at": ref["ms"],
                    "unit": ref["unit"],
                    "item": ref["item"],
                }
                item = ref["item"]
                if item:
                    require(
                        any(
                            w["sku"] == item["sku"] and w["id"] == item["id"]
                            for w in items
                        )
                    )
                    tasks[pool.submit(prices.guest, ask, item["id"])] = ("quote", key)
            else:
                quote = task.result()
                send({"op": "quote", "key": key, "quote": quote})
                ref = get()
                require(ref["key"] == key)
                logs[key].update(quote=quote, confirmed=ref["ms"], shown=ref["shown"])
    return {"at": row["ms"], "results": logs}


def run(pretty, scenes=SCENES):
    with (
        runtime.store(doorway=True, bytecode=True) as ask,
        TemporaryDirectory(prefix="doorway-", dir="/tmp") as folder,
    ):
        file = str(Path(folder) / "watch.sqlite")
        browser, items, saved, profile = enroll(ask, pretty, file)
        initial = prices.guest(ask, items[0]["id"])
        require(initial["total"] == 140000)
        result = {
            "pretty": pretty,
            "versions": ask("versions"),
            "browser": browser,
            "reopened": saved,
            "base": initial,
            "trials": [],
        }
        with (
            fold.observer(doorway=True) as (version, send, get),
            ThreadPoolExecutor(max_workers=6) as pool,
        ):
            send({"op": "open", "file": file})
            require(get() == saved and version == browser)
            for n, (kind, i) in enumerate(scenes[::-1] if pretty else scenes):
                changed = ask(
                    "doorway",
                    op="change",
                    price=99999 if kind == "fee" else 100000,
                    index=i,
                    missing=kind == "out",
                )
                token = prices.publish(
                    ask, [s for s in SKUS if kind != "omitted" or s != SKUS[i]]
                )
                truth = prices.guest(ask, items[i]["id"])
                begin = ms() + 130
                send(
                    {
                        "op": "start",
                        "revoked": kind == "revoked",
                        "begin": begin,
                        "length": LENGTH,
                    }
                )
                require(get() == {"ready": True})
                rounds = [
                    wake(
                        ask,
                        items,
                        send,
                        get,
                        pool,
                        profile,
                        begin + j * PERIOD,
                        (n + j + 3 * int(pretty)) % 6,
                    )
                    for j in range(2)
                ]
                send({"op": "end"})
                screen = get()
                require(not screen["errors"])
                late_truth = prices.guest(ask, items[i]["id"])
                require(late_truth == truth)
                prices.stop(ask, token)
                reset = ask("doorway", op="change", index=i, price=150000)
                require(reset["unit"] == 150000)
                result["trials"].append(
                    {
                        "kind": kind,
                        "index": i,
                        "change": changed,
                        "truth": truth,
                        "begin": begin,
                        "rounds": rounds,
                        "screen": screen["screen"],
                    }
                )
                print(
                    pretty,
                    kind,
                    i,
                    screen["screen"]["writes"],
                    screen["screen"]["maxGap"],
                    flush=True,
                )
            prices.closed(prices.price(ask, "read"))
            require(ask("doorway", op="doc", mode="link")["data"] == profile)
            require(ask("orders")["count"] == 0)
            result["orders"] = 0
        return result


PIN = "4b7cd08c006213f2860942fc6a57e2f4446a041a5e63f954af57fe50008fa1a6"


def sources():
    parts = (
        signpost_plugin.FILES + doorway_plugin.FILES + signpost_plugin.pack.PRICE_FILES
    )
    return {
        str(path.relative_to(ROOT)): fold.digest(path)
        for path in (
            PLAN,
            Path(__file__).with_suffix(".cjs"),
            Path(__file__).with_suffix(".php"),
            ROOT / "tools/doorway.cjs",
            ROOT / "tools/signpost.cjs",
            ROOT / "optional/woo/rest.php",
            ROOT / "optional/woo/fixture.php",
            ROOT / "optional/woo/prices.php",
            *(ROOT / "woocommerce" / name for name in parts),
        )
    }


def valid_cart(q, sku, total):
    require(
        q
        == {
            "sku": sku,
            "status": "ready",
            "currency": "KRW",
            "decimals": 0,
            "count": 1,
            "coupon_applied": True,
            "shipping": 15000 if total == 104999 else 0,
            "discount": 10000,
            "tax": 0,
            "total": total,
        }
    )


def validate_case(case):
    kind, index = case["kind"], case["index"]
    sku = SKUS[index]
    unit = 99999 if kind == "fee" else 100000
    require(case["change"] == {"sku": sku, "unit": unit, "stock": kind != "out"})
    if kind == "out":
        require(
            case["truth"]["status"] == "unavailable" and case["truth"]["total"] is None
        )
    else:
        valid_cart(case["truth"], sku, 104999 if kind == "fee" else 90000)
    require(len(case["rounds"]) == 2)
    eligible = kind in ("sale", "omitted")
    shown = {}
    for n, step in enumerate(case["rounds"]):
        require(n * PERIOD - 2 <= step["at"] < n * PERIOD + 500)
        require(set(step["results"]) == (set() if kind == "revoked" else set(MODES)))
        learned = kind != "omitted" or index != 0
        for mode, r in step["results"].items():
            expected = {
                "html": "page",
                "schema": "page",
                "native": "native",
                "inline": "prices",
                "link": "prices" if n else "doc",
                "learn": "prices" if n and learned else "page",
            }[mode]
            require(r["kind"] == expected and r["status"] == 200 and r["bytes"] > 0)
            require(step["at"] <= r["at"] < (n + 1) * PERIOD)
            require(r["index"] == (n if expected == "page" else None))
            require(
                r["unit"]
                == ((None if kind == "out" else unit) if n == index else 150000)
                if expected == "page"
                else r["unit"] is None
            )
            sees = (
                (expected == "page" and n == index)
                or expected == "native"
                or (expected == "prices" and kind != "omitted")
            )
            if sees and mode not in shown and kind != "out":
                require(r["item"] == {"id": index + 10, "sku": sku, "unit": unit})
                require(
                    r["quote"] == case["truth"]
                    and r["at"] <= r["confirmed"] < (n + 1) * PERIOD
                )
                if eligible:
                    require(r["shown"] == {"sku": sku, "total": 90000})
                    shown[mode] = r["confirmed"]
                else:
                    require(r["shown"] is None)
            else:
                require(r["item"] is None and "quote" not in r and "shown" not in r)
    screen = case["screen"]
    require(
        screen["frames"] > 0
        and 0 < screen["maxGap"] <= 100
        and screen["last"] >= LENGTH + 100
    )
    require(
        screen["remaining"] == screen["late"] == 0
        and LENGTH - 80 <= screen["clear"] < LENGTH
    )
    for key in ("writes", "runs"):
        require(
            len(screen[key]) == len(shown) and {v[0] for v in screen[key]} == set(shown)
        )
    writes = {k: (text, t) for k, text, t in screen["writes"]}
    for k, label, t, u, frames in screen["runs"]:
        require(writes[k][0] == label == f"{sku} · 90,000원")
        require(0 <= writes[k][1] <= shown[k] and writes[k][1] <= t <= u < LENGTH)
        require(
            u - t >= 500 and frames > 1 and t + 500 <= (shown[k] // PERIOD + 1) * PERIOD
        )


def check(data):
    require(data["sources"] == sources() and len(data["shops"]) == 2)
    for i, s in enumerate(data["shops"]):
        require(s["pretty"] is bool(i) and s["orders"] == 0 and s["browser"])
        require(s["versions"]["woocommerce"] == "11.4.1")
        valid_cart(s["base"], SKUS[0], 140000)
        require(
            s["reopened"]
            == {
                "count": 12,
                "hints": {
                    "base": None,
                    "inline": {"root": i, "direct": True},
                    "link": {"root": i, "direct": False},
                },
                "errors": [],
            }
        )
        require(
            [(c["kind"], c["index"]) for c in s["trials"]]
            == (SCENES[::-1] if i else SCENES)
        )
        end = 0
        for trial in s["trials"]:
            require(trial["begin"] > end)
            end = trial["begin"] + LENGTH
            validate_case(trial)


def load():
    require(fold.digest(OUT) == PIN)
    data = json.loads(OUT.read_text(), object_pairs_hook=unique)
    check(data)
    return data


def totals(data, subset=("sale",)):
    trials = [t for s in data["shops"] for t in s["trials"] if t["kind"] in subset]
    ret = {}
    for k in MODES:
        spans = [r for t in trials for r in t["screen"]["runs"] if r[0] == k]
        cells = [
            p["results"][k] for t in trials for p in t["rounds"] if k in p["results"]
        ]
        ret[k] = {
            "n": len(trials),
            "early": sum(r[2] + 500 <= PERIOD for r in spans),
            "hit": len(spans),
            "reads": len(cells),
            "quotes": sum("quote" in c for c in cells),
            "bytes": sum(c["bytes"] for c in cells),
            "first_ms": [r[2] for r in spans],
        }
    return ret


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--measure", action="store_true")
    if parser.parse_args().measure:
        data = {"sources": sources(), "shops": [run(i) for i in (False, True)]}
        check(data)
        if not OUT.exists():
            with OUT.open("x") as f:
                json.dump(data, f, separators=(",", ":"))
            print(fold.digest(OUT))
    else:
        data = load()
    for mode, row in totals(data).items():
        print(mode, {k: v for k, v in row.items() if k != "first_ms"})


if __name__ == "__main__":
    main()
