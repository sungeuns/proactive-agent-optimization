"""Compare the installed local Woo extension with fresh KR guest carts and a real browser."""

import argparse
import hashlib
import json
import re
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

from tools import pack_woo
from tools.sale_times import require

from . import pin_live as lab
from .native_display import desktop
from .woo import runtime

PATH = runtime.ROOT / "results/parcel-live.json"
LOAD = """
if (is_file($dir.'/delivery.json')) {
    define('OFFERWATCH_DELIVERY',json_decode(file_get_contents($dir.'/delivery.json'),true,8,JSON_THROW_ON_ERROR));
}
"""
LIMIT = 100000


def digest():
    return hashlib.sha256(pack_woo.delivery_package()).hexdigest()


@contextmanager
def shop():
    original = runtime.HERE
    source = (original / "bootstrap.php").read_text()
    role = (
        "if ($role==='parcel_live') {require __DIR__.'/../parcel_live.php';exit(1);}\n"
        "if ($role==='url_woo') {require __DIR__.'/../url_woo.php';ow_reply(uw_run($input));}\n"
    )
    for marker, body in [
        ("if ($role==='store_return')", role),
        ("$_SERVER['REMOTE_ADDR']='127.0.0.1';", lab.url_woo.ENTRY + LOAD),
    ]:
        require(source.count(marker) == 1)
        source = source.replace(marker, body + marker)
    source = source.replace("__DIR__", "'" + str(original).replace("'", "\\'") + "'")
    unpack = runtime.unpack

    def install(dest):
        unpack(dest)
        pack_woo._install(dest, pack_woo.DELIVERY_ZIP, pack_woo.DELIVERY_FILES)

    with (
        tempfile.TemporaryDirectory(dir="/tmp") as tmp,
        patch.object(runtime, "HERE", Path(tmp)),
        patch.object(runtime, "unpack", install),
    ):
        (Path(tmp) / "bootstrap.php").write_text(source)
        with runtime.store(zone="Asia/Seoul", bytecode=True) as ask:
            items = [
                {"sku": f"PARCEL-{i:02}", "price": 97000 if i == 3 else 111000}
                for i in range(1, 13)
            ]
            ids = ask("seed", items=items, cost=4000, threshold=100000)["ids"]
            ids = {v["sku"]: ids[v["sku"]] for v in items}
            ask("url_woo", op="style", style="normal")
            approval = ask("parcel_live", op="install")
            index = ask("url_woo", op="index", ids=ids)
            yield ask, index, approval


def carts(ask, ids):
    def check(pid):
        start = lab.now()
        return {"at": start, "id": pid, "cart": ask("rest", id=pid), "end": lab.now()}

    with ThreadPoolExecutor(max_workers=3) as pool:
        return list(pool.map(check, ids))


def wait_display(screen, due, expected, blank):
    time.sleep(max(0, (due - lab.now() - 500) / 1000))
    frames = []
    while lab.now() < due + 14000:
        snap = screen.snapshot()
        frames.append(
            [
                lab.now() - due,
                "expected"
                if snap == expected
                else "blank"
                if snap == blank
                else "other",
            ]
        )
        if len(frames) >= 15 and all(v == "expected" for _, v in frames[-15:]):
            break
        time.sleep(0.015)
    return frames


def measure():
    with shop() as (ask, idx, scope), desktop() as screen, lab.browser() as cmd:
        folder = Path(screen.env["HOME"])
        paths = [
            p["url"].replace(lab.url_woo.HOST, lab.SITE) for p in idx["rows"].values()
        ]
        ids = [p["id"] for p in idx["rows"].values()]
        require(len(ids) == len(paths) == 12)
        report = {
            "approval": scope,
            "extension": digest(),
            "index": idx,
            "ids": ids,
            "paths": paths,
        }
        with lab.relay(ask, ids, folder, delivery=True) as (
            port,
            spki,
            traffic,
            changed,
        ):
            report["chromium"] = cmd(
                "init",
                env=screen.env,
                port=port,
                certificate=spki,
                paths=paths,
                delivered=True,
            )
            time.sleep(0.5)
            blank = report["blank"] = screen.stable()
            targets = []
            for count in (4, 2):
                cmd("sample", n=count)
                targets.append(screen.stable(blank))
                cmd("hide")
                require(screen.stable(targets[-1]) == blank)
            require(not traffic and len(set(targets)) == 2)
            report["screens"] = targets
            baseline = report["base"] = carts(ask, ids)
            print("guest baseline", [q["cart"]["total"] for q in baseline], flush=True)
            state = report["armed"] = cmd("arm", fast=True)
            print("armed", state["text"], len(traffic), flush=True)
            require(
                state["plan"]["delivered"]
                and state["plan"]["runs"] == 0
                and all(cmd("empty"))
            )
            cmd("close")
            cmd("open")
            require(all(cmd("empty")))
            due = state["plan"]["next"]
            report["drop"] = ask("parcel_live", op="drop")
            report["first"] = carts(ask, ids)
            print(
                "guest first",
                [q["cart"]["total"] for q in report["first"]],
                due - lab.now(),
                flush=True,
            )
            require(lab.now() < due)
            for i, target in enumerate(targets):
                if i:
                    report["revised"] = ask("parcel_live", op="second")
                    # The 95-second control must expire before the second oracle read.
                    time.sleep(max(0, (due - lab.now() - 10500) / 1000))
                    report["second"] = carts(ask, ids)
                    require(
                        report["second"][4]["at"] > 1000 * (report["drop"]["from"] + 95)
                    )
                    require(lab.now() < due and all(cmd("empty")))
                frames = report[f"frames{i}"] = wait_display(screen, due, target, blank)
                status = report[f"shown{i}"] = cmd("inspect")
                print(
                    "display",
                    i,
                    frames[-1],
                    status["text"],
                    status["displayed"][:6],
                    flush=True,
                )
                if not i:
                    report["confirmed"] = carts(ask, ids)
                    cmd("dismiss")
                    require(screen.stable() == blank)
                    due += 60000
            report["stop"] = cmd("stop")
            require(screen.stable(targets[-1]) == blank)
            cmd("quit")
            report.update(
                traffic=traffic, changed=changed, orders=ask("orders")["count"]
            )
        return report


def verify(data):
    require(data["extension"] == digest() and data["orders"] == 0)
    require(
        data["changed"] == [4, 7, 8]
        and data["drop"]["fee"] == 3000
        and data["revised"]["fee"] == 2999
    )
    ids = data["ids"]
    calls = data["traffic"]
    require(len(calls) == 6 and len(ids) == 12 and len(set(ids)) == 12)
    require(len({data["blank"], *data["screens"]}) == 3)
    require(
        not any(
            data["stop"].get(k)
            for k in ["plan", "alarms", "stored", "session", "notes"]
        )
    )
    arm = data["armed"]["plan"]
    require(
        arm["delivered"]
        and arm["count"] == 1
        and arm["limit"] == LIMIT
        and arm["interval"] == 60000
    )
    require(arm["next"] == arm["start"] + 60000)
    lookup = {pid: i + 1 for i, pid in enumerate(ids)}
    checks = set()
    expected_rows = [list(range(1, 13))] * 3 + [
        [1, 3, 4, 6, 7, 8, 10],
        [2, 4, 5, 7, 8, 9, 11, 12],
        [2, 7],
    ]
    for i, c in enumerate(calls):
        require(not any(c[k] for k in ("cookie", "referrer", "authorization")))
        require(sorted(lookup[r["id"]] for r in c["rows"]) == expected_rows[i])
        path = urlsplit(c["path"])
        params = parse_qs(path.query, keep_blank_values=True)
        require(not path.netloc and all(len(values) == 1 for values in params.values()))
        if not i:
            require(
                path.path == "/wp-json/wp/v2/product"
                and set(params) == {"slug", "_fields", "per_page"}
            )
            continue
        require(path.path == "/wp-json/wc/store/v1/products")
        require(
            sorted(lookup[int(pid)] for pid in params["include"][0].split(","))
            == expected_rows[i]
        )
        require(
            set(params)
            <= {"include", "_fields", "offerwatch_check", "orderby", "per_page"}
        )
        check = params["offerwatch_check"][0]
        require(re.fullmatch("[a-f0-9]{32}", check) and check not in checks)
        checks.add(check)
        for p in c["rows"]:
            v = p.get("extensions", {}).get("offerwatch-delivery")
            if not v:
                require(lookup[p["id"]] in (8, 9) and not p["is_in_stock"])
                continue
            require(v["check"] == check and v["sku"] == p["sku"] and v["id"] == p["id"])
            require(
                v["unit"] == int(p["prices"]["price"])
                and v["total"] == v["shipping"] + v["unit"]
            )
            require(c["at"] - 1000 <= v["read"] * 1000 <= c["prepared"])
            phase = ["", "base", "first", "confirmed", "second", "second"][i]
            cart = data[phase][lookup[p["id"]] - 1]["cart"]
            require(
                cart["status"] == "ready"
                and cart["currency"] == "KRW"
                and cart["sku"] == p["sku"]
                and cart["total"] == v["total"]
                and cart["shipping"] == v["shipping"]
            )
    for phase in ("base", "first", "confirmed", "second"):
        require([r["id"] for r in data[phase]] == ids)
    require(all(c["cart"]["total"] > LIMIT for c in data["base"]))
    confirmed = data["confirmed"]
    legit = [
        i
        for i, r in enumerate(confirmed, 1)
        if r["cart"]["status"] == "ready" and r["cart"]["total"] <= LIMIT
    ]
    require(legit == [1, 3, 5, 6, 7, 10])
    actual = []
    times = []
    for i, expected in enumerate(([1, 3, 6, 10], [2, 7])):
        state = data[f"shown{i}"]
        hits = state["plan"]["events"][0]["hits"]
        observed = sorted(lookup[p["id"]] for p in hits)
        require(
            observed == expected
            and state["notes"] == 1
            and state["plan"]["runs"] == i + 1
        )
        require(len(state["displayed"]) == len(actual) + len(hits))
        require(state["plan"]["events"][0]["receipt"] == "accepted")
        frames = data[f"frames{i}"]
        require(
            len(frames) >= 15 and all(label == "expected" for _, label in frames[-15:])
        )
        times.append(next(t for t, label in frames if label == "expected"))
        require(0 < times[-1] < 14000)
        at = arm["next"] + 60000 * i + times[-1]
        require(
            arm["next"] + 60000 * i
            <= calls[2 + 2 * i]["at"]
            <= calls[3 + 2 * i]["prepared"]
            <= at
        )
        for hit in hits:
            ref = data["second" if i else "confirmed"][lookup[hit["id"]] - 1]["cart"]
            before, after = [
                next(p for p in call["rows"] if p["id"] == hit["id"])["extensions"][
                    "offerwatch-delivery"
                ]
                for call in calls[2 + 2 * i : 4 + 2 * i]
            ]
            for key, field in (
                ("unit", "price"),
                ("sku", "sku"),
                ("sale_end", "saleEnd"),
                ("sale_from", "saleFrom"),
                ("until", "until"),
                ("shipping", "shipping"),
                ("total", "total"),
            ):
                require(before[key] == after[key] == hit[field])
            require(
                hit["total"] == ref["total"] <= LIMIT
                and hit["shipping"] == ref["shipping"]
            )
            description = f"{hit['sku']} · 배송 포함 {hit['total']:,}원\n{hit['price']:,}원 + 배송 {hit['shipping']:,}원"
            require(sum(row.startswith(description) for row in state["displayed"]) == 1)
            require(hit["until"] * 1000 - at >= 60000)
        actual.extend(observed)
    require(len(actual) == len(set(actual)))
    return {
        "scheduled_to_screen_ms": times,
        "hits": actual,
        "public_GET": len(calls),
        "cart_controls": 48,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--measure", action="store_true")
    opts = parser.parse_args()
    data = measure() if opts.measure else json.loads(PATH.read_bytes())
    if opts.measure:
        (runtime.ROOT / "artifacts/parcel-pending.json").write_text(
            json.dumps(data, ensure_ascii=False)
        )
    print(verify(data))
    if opts.measure:
        PATH.write_text(
            json.dumps(data, ensure_ascii=False, separators=(",", ":")) + "\n"
        )
