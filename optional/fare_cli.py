"""Replay a shipping edit between WP-CLI product observation and publication."""

import argparse
import json
import shutil
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from pathlib import Path

from tools.sale_times import require, unique

from . import meter_cli, meter_probe, rejoin_store

OUT = meter_probe.OUT.with_name("fare-cli.json")
PIN = "3dbdfe3c697b8bca6477eba60052319b374ad7dd1050cc625e5840ce20b13a29"
CASES = ("plain", "checked")
SKUS = rejoin_store.SKUS
SECONDS = 6

# The parent changes the disposable store only after the real PHP process
# has finished. Forward its original bytes without rewriting the response.
# The fixture's independent cart/terms entry point requires no wp-config.php.
ADAPTER = """#!/bin/sh
set -euC
test "$PWD" = "$OW_LAB/wordpress"
test "$#" = 4
test "$1" = "--skip-packages"
test "$2" = "eval-file"
case "$3:$4" in
  */meter.php:10,11,12,13,14) name=products ;;
  */fare.php:shipping) name=shipping ;;
  *) exit 1 ;;
esac
ln "$OW_LAB/config-local.php" wp-config.php
trap 'unlink wp-config.php' EXIT
"$OW_LAB/wp" "$@" > "$TRACE/$name.json"
unlink wp-config.php
trap - EXIT
if [ "$name" = products ] && [ "$HOLD" = yes ]; then
  : > "$TRACE/ready"
  n=0
  while [ ! -f "$TRACE/release" ]; do
    n=$((n+1))
    test "$n" -lt 500
    sleep 0.02
  done
fi
cat "$TRACE/$name.json"
"""


def terms(ask, cost):
    result = ask("terms", cost=cost, threshold=100000)
    require(result == {"fee": cost, "minimum": 100000, "before_coupon": False})
    return result


def exercise(node, ask, ids, runtime, case):
    root = runtime["root"]
    site = root / "wordpress"
    target = root / case
    db = target / "merchant.sqlite"
    env = runtime["env"]
    trace = root / (case + "-trace")
    trace.mkdir(mode=0o700)

    def command(name, *extra, reject=False):
        folder = trace / name
        if name in ("start", "poll") and not reject:
            folder.mkdir(mode=0o700)
        run = subprocess.run(
            [node, meter_cli.SCRIPT, name, target, *extra],
            cwd=root,
            env=env
            | {
                "PATH": str(root / "adapter") + ":" + env["PATH"],
                "TRACE": str(folder),
                "HOLD": "yes" if name == "poll" else "no",
            },
            stdin=subprocess.DEVNULL,
            capture_output=True,
            timeout=45,
            check=False,
        )
        if reject:
            require(run.returncode != 0 and not run.stdout)
            return
        require(run.returncode == 0, "Seller command failed: " + name)
        [meta] = [
            json.loads(line)
            for line in run.stderr.splitlines()
            if line.startswith(b"{")
        ]
        return meta, json.loads(run.stdout) if run.stdout else None

    terms(ask, 6000)
    require(ask("pwindow", items=rejoin_store.items(0), write=True) == {"saved": 5})
    require(
        command(
            "start",
            site,
            "shop",
            "winter",
            "10=A0,11=A1,12=A2,13=A3,14=A4",
            str(SECONDS),
            "2",
            "--rejoin",
            "--approve",
        )
        == ({"step": 0, "changed": False}, None)
    )
    enrolled = meter_cli.inspect(db)
    require(
        enrolled["state"]["initial"] == [110000] * 5 and enrolled["view"]["rows"] == []
    )
    require(enrolled["state"]["last"] == {"fee": 6000, "threshold": 100000})
    require(ask("pwindow", items=rejoin_store.items(1), write=True) == {"saved": 5})
    meter_cli.wait(enrolled["state"]["validUntil"])

    flags = ["--check-shipping"] if case == "checked" else []
    folder = trace / "poll"
    with ThreadPoolExecutor(1) as pool:
        future = pool.submit(command, "poll", *flags)
        until = time.monotonic() + 25
        while not (folder / "ready").exists():
            if future.done():
                future.result()
                raise RuntimeError("Missing product marker")
            require(time.monotonic() < until, "Timed out waiting for WP-CLI")
            time.sleep(0.01)
        first = json.loads(
            (folder / "products.json").read_bytes(), object_pairs_hook=unique
        )
        require(not (site / "wp-config.php").exists())
        require(first["fee"] == 6000 and first["threshold"] == 100000)
        require(meter_cli.inspect(db) == enrolled)
        edit = terms(ask, 3000)
        (folder / "release").touch(exist_ok=False)
        meta, packet = future.result(timeout=35)

    require(packet[:4] == ["meter-1", ["shop", "KR", "KRW", "winter"], 0, 1])
    require(packet[4] >= enrolled["state"]["validUntil"] and packet[6] == 2)
    require(command("current") == ({"step": 1}, packet))
    stored = meter_cli.inspect(db)
    require(stored["state"]["step"] == 1 and json.loads(stored["file"]) == packet)
    require(stored["view"]["rows"] == packet[7])
    require([stored["view"]["observedAt"], stored["view"]["validUntil"]] == packet[4:6])
    carts = rejoin_store.carts(ask, ids)
    require(command("stop") == ({"stopped": True}, None))
    stopped = meter_cli.inspect(db)
    require(
        stopped["file"] is None
        and "view" not in stopped
        and stopped["state"] == stored["state"]
    )
    command("current", reject=True)
    command("poll", *flags, reject=True)
    require(meter_cli.inspect(db) == stopped)
    second = folder / "shipping.json"
    return {
        "first": {
            "fee": first["fee"],
            "threshold": first["threshold"],
            "products": [
                [x["id"], x["sku"], x["prices"]["price"], x["is_in_stock"]]
                for x in first["products"]
            ],
        },
        "edit": edit,
        "second": json.loads(second.read_bytes(), object_pairs_hook=unique)
        if second.exists()
        else None,
        "meta": meta,
        "durationMs": packet[5] - packet[4],
        "rows": packet[7],
        "saved": stored["state"]["last"],
        "carts": carts,
        "stopped": stopped["stopped"],
    }


def capture():
    node = shutil.which("node")
    require(node and Path(node).is_absolute())
    with meter_probe.store(with_runtime=True) as (ask, ids, _, runtime):
        require([ids[k] for k in SKUS] == meter_probe.IDS)
        root = runtime["root"]
        meter_cli.wrapper(root)
        (root / "config-local.php").write_text(meter_probe.CONFIG)
        adapter = root / "adapter" / "wp"
        adapter.parent.mkdir(mode=0o700)
        adapter.write_text(ADAPTER)
        adapter.chmod(0o700)
        data = {"versions": ask("versions"), "phar": meter_probe.CLI_PIN, "cases": {}}
        for case in CASES:
            data["cases"][case] = exercise(node, ask, ids, runtime, case)
            print(case, data["cases"][case]["rows"], flush=True)
        data["orders"] = ask("orders")["count"]
        return data


def check(data):
    require(set(data) == {"versions", "phar", "cases", "orders"})
    require(data["orders"] == 0 and data["phar"] == meter_probe.CLI_PIN)
    require(
        data["versions"]["wordpress"] == "7.2"
        and data["versions"]["woocommerce"] == "11.4.1"
    )
    require(tuple(data["cases"]) == CASES)
    products = [
        [10 + i, item["sku"], str(item["price"]), True]
        for i, item in enumerate(rejoin_store.items(1))
    ]
    results = {}
    for case in CASES:
        record = data["cases"][case]
        checked = case == "checked"
        fee = 3000 if checked else 6000
        require(
            record["first"] == {"fee": 6000, "threshold": 100000, "products": products}
        )
        require(
            record["edit"] == {"fee": 3000, "minimum": 100000, "before_coupon": False}
        )
        require(
            record["second"]
            == ({"fee": 3000, "threshold": 100000} if checked else None)
        )
        require(record["meta"] == {"step": 1, "changed": checked})
        require(record["durationMs"] == SECONDS * 1000 and record["stopped"] is True)
        require(record["saved"] == {"fee": fee, "threshold": 100000})
        require(
            record["rows"] == [[sku, p, str(int(p) + fee)] for _, sku, p, _ in products]
        )
        require(tuple(record["carts"]) == SKUS)
        matches = 0
        for sku, price, total in record["rows"]:
            receipt = record["carts"][sku]
            require(
                receipt
                == {
                    "status": "ready",
                    "sku": sku,
                    "currency": "KRW",
                    "decimals": 0,
                    "count": 1,
                    "coupon_applied": False,
                    "shipping": 3000,
                    "discount": 0,
                    "tax": 0,
                    "total": int(price) + 3000,
                }
            )
            matches += int(total) == receipt["total"]
        results[case] = matches
    return results


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--capture", action="store_true")
    args = parser.parse_args()
    if args.capture:
        require(not OUT.exists(), "A capture already exists")
        data = capture()
        check(data)
        with OUT.open("x") as file:
            file.write(json.dumps(data, separators=(",", ":")) + "\n")
    raw = OUT.read_bytes()
    digest = sha256(raw).hexdigest()
    if not args.capture:
        require(digest == PIN)
    print(digest, check(json.loads(raw, object_pairs_hook=unique)))


if __name__ == "__main__":
    main()
