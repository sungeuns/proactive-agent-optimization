"""Read-only WP-CLI meter and actual guest carts in an ephemeral WordPress store."""

import argparse
import json
import secrets
import subprocess
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from hashlib import sha256
from pathlib import Path
from unittest.mock import patch

from tools.sale_times import require

from . import bounds_store as previous
from .woo import runtime

OUT = previous.OUT.with_name("meter-probe.json")
SCRIPT = runtime.ROOT / "tools/meter.php"
PHAR = runtime.LAB / "wp-cli.phar"
CLI_PIN = "9fa301a5a49818abc77f5a0c70656978487cefc53150c1abc3ac2562d733a161"
PIN = "94bae28db18ad02a48066823ca6d1a1fd3ed707bc92434e03fa5c13fedcef3ba"
IDS = [10, 11, 12, 13, 14]
CONFIG = """<?php
define('DB_NAME', 'offerwatch');
define('DB_USER', 'observer');
define('DB_PASSWORD', getenv('OW_DB_PASS'));
define('DB_HOST', 'localhost:'.getenv('OW_LAB').'/store.sock');
define('DB_CHARSET', 'utf8mb4');
define('DB_COLLATE', '');
$table_prefix = 'ow_';
foreach (['AUTH','SECURE_AUTH','LOGGED_IN','NONCE'] as $kind) {
    foreach (['KEY','SALT'] as $key) define($kind.'_'.$key, hash('sha512',getenv('OW_SALT').$kind.$key));
}
define('WP_HOME', 'http://offerwatch.invalid');
define('WP_SITEURL', WP_HOME);
define('WP_ENVIRONMENT_TYPE', 'local');
define('WP_HTTP_BLOCK_EXTERNAL', true);
define('DISALLOW_FILE_MODS', true);
define('DISABLE_WP_CRON', true);
define('AUTOMATIC_UPDATER_DISABLED', true);
define('WP_DEBUG', false);
define('WP_TEMP_DIR', getenv('OW_LAB'));
foreach (['pre_wp_mail'=>static fn()=>true,
          'pre_http_request'=>static fn()=>new WP_Error('offline','Offline')] as $hook=>$fn) {
    $GLOBALS['wp_filter'][$hook][PHP_INT_MAX][]=['function'=>$fn,'accepted_args'=>0];
}
if (!defined('ABSPATH')) define('ABSPATH',__DIR__.'/');
require_once ABSPATH . 'wp-settings.php';
"""


@contextmanager
def store(*, with_runtime=False):
    """Expose ask, product IDs, and a CLI function in a temporary lab only."""
    require(sha256(PHAR.read_bytes()).hexdigest() == CLI_PIN)
    database = runtime.database
    local = {}

    @contextmanager
    def shared(dest, base, exe, env):
        with database(dest, base, exe, env) as secret:
            local.update(
                root=dest,
                env=env
                | {
                    "OW_DB_PASS": secret,
                    "OW_LAB": str(dest),
                    "OW_SALT": secrets.token_hex(48),
                    "WP_CLI_DISABLE_AUTO_CHECK_UPDATE": "1",
                },
            )
            try:
                yield secret
            finally:
                local.clear()

    def cli(ids, *, reject=False):
        directory = local["root"] / "wordpress"
        config = directory / "wp-config.php"
        with config.open("x") as stream:
            stream.write(CONFIG)
        base, _, php = runtime.binaries()
        if base != Path("/usr"):
            php = [*php, "-d", "extension=phar", "-d", "extension=posix"]
        try:
            p = subprocess.run(
                [
                    *php,
                    "-d",
                    "allow_url_fopen=0",
                    "-d",
                    "memory_limit=512M",
                    "-d",
                    "display_errors=stderr",
                    "-d",
                    "sendmail_path=/bin/false",
                    PHAR,
                    "--skip-packages",
                    "eval-file",
                    SCRIPT,
                    ",".join(map(str, ids)),
                ],
                cwd=directory,
                env=local["env"],
                capture_output=True,
                check=False,
                timeout=30,
                stdin=subprocess.DEVNULL,
            )
        finally:
            config.unlink()
        if reject:
            require(
                p.returncode != 0
                and not p.stdout
                and b"Review the approved IDs" in p.stderr
            )
            return None
        require(p.returncode == 0 and p.stdout.count(b"\n") == 1)
        return json.loads(p.stdout)

    hook = (
        """if ($role==='meter_probe') {
      require """
        + json.dumps(str(Path(__file__).with_suffix(".php")))
        + """;
      exit(1);
    }
"""
    )
    with (
        patch.object(runtime, "database", shared),
        patch.object(previous.lab, "HOOK", hook + previous.lab.HOOK),
        previous.isolated() as (ask, ids),
    ):
        yield (ask, ids, cli, local) if with_runtime else (ask, ids, cli)


# Fixed observed product prices below, on and above the shipping boundary.
STEPS = (
    (6000, 100000),
    (3000, 100000),
    (3000, 97000),
    (3000, 97001),
    (3000, 96000),
    (0, 100000),
    (6000, 100000),
)
PRODUCTS = [
    {"sku": "A" + str(i), "price": n * 1000, "stock": i != 4}
    for i, n in enumerate((98, 97, 96, 99, 96))
]
RISKS = (
    "formula",
    "fraction",
    "classCost",
    "rateTax",
    "coupon",
    "badLimit",
    "freeVisible",
)
PRODUCT_RISKS = ("tax", "virtual", "hidden", "backorder", "password")
BAD_IDS = {
    "duplicate": [10, 10],
    "wrongOrder": [11, 10],
    "zero": [0],
    "nonNumeric": ["A0"],
    "leadingZero": ["010"],
    "missing": [90],
    "variant": [20],
    "child": [21],
    "tooMany": list(range(1, 102)),
}


def capture():
    with store() as (ask, ids, cli), ThreadPoolExecutor(5) as pool:
        require([ids["A" + str(i)] for i in range(5)] == IDS and ids["BED"] == 20)
        result = {
            "versions": ask("versions"),
            "phar": CLI_PIN,
            "steps": [],
            "rejected": [],
        }
        require(ask("pwindow", items=PRODUCTS, write=True) == {"saved": 5})
        for cost, minimum in STEPS:
            ask("terms", cost=cost, threshold=minimum)
            data = cli(IDS)
            plain = ask("meter_probe", op="observe")
            require(plain["data"] == data)
            public = ask("bounds", panel="A")
            require(public["products"] == data["products"])
            carts = list(pool.map(lambda id_: ask("rest", id=id_), IDS))
            result["steps"].append(
                {
                    "policy": [data["fee"], data["threshold"]],
                    "productsMatch": True,
                    "writes": plain["writes"],
                    "receipts": carts,
                }
            )
            print(cost, minimum, plain["writes"], flush=True)

        def reject(name, items):
            cli(items, reject=True)
            print(name, flush=True)
            result["rejected"].append(name)

        def mutate(op):
            require(ask("meter_probe", op=op) == {"applied": op})

        for label, items in BAD_IDS.items():
            reject(label, items)
        for bad in RISKS:
            ask("terms", cost=3000, threshold=100000)
            mutate(bad)
            reject(bad, IDS)
        mutate("freeHidden")
        mutate("products")
        for i, label in enumerate(PRODUCT_RISKS):
            reject(label, [10, 15 + i])
        require(cli(IDS)["fee"] == 3000)
        mutate("regional")
        reject("regional", IDS)
        result["orders"] = ask("orders")["count"]
        return result


def verify(data):
    require(data["phar"] == CLI_PIN and data["versions"]["woocommerce"] == "11.4.1")
    require(data["versions"]["wordpress"] == "7.2" and data["orders"] == 0)
    require(data["rejected"] == [*BAD_IDS, *RISKS, *PRODUCT_RISKS, "regional"])
    ready = free = unavailable = 0
    for (fee, threshold), frame in zip(STEPS, data["steps"], strict=True):
        require(
            frame["policy"] == [fee, threshold]
            and frame["productsMatch"] is True
            and not frame["writes"]
        )
        for item, receipt in zip(PRODUCTS, frame["receipts"], strict=True):
            if not item["stock"]:
                unavailable += 1
                require(
                    receipt
                    == {
                        "status": "unavailable",
                        "sku": None,
                        "currency": None,
                        "decimals": None,
                        "count": 0,
                        "shipping": None,
                        "discount": None,
                        "tax": None,
                        "total": None,
                        "coupon_applied": False,
                    }
                )
                continue
            price = item["price"]
            charge = fee if price < threshold else 0
            require(
                receipt
                == {
                    "status": "ready",
                    "sku": item["sku"],
                    "currency": "KRW",
                    "decimals": 0,
                    "count": 1,
                    "shipping": charge,
                    "discount": 0,
                    "tax": 0,
                    "total": price + charge,
                    "coupon_applied": False,
                }
            )
            ready += 1
            free += int(charge == 0)
    return {
        "snapshots": len(STEPS),
        "ready": ready,
        "noFee": free,
        "unavailable": unavailable,
        "rejected": len(data["rejected"]),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    action = parser.add_mutually_exclusive_group()
    action.add_argument("--capture", action="store_true")
    action.add_argument("--repeat", action="store_true")
    options = parser.parse_args()
    if options.capture or options.repeat:
        require(not options.capture or not OUT.exists())
        data = capture()
        print(verify(data))
        encoded = (json.dumps(data, separators=(",", ":")) + "\n").encode()
        if options.capture:
            with OUT.open("xb") as f:
                f.write(encoded)
        else:
            require(OUT.read_bytes() == encoded)
    raw = OUT.read_bytes()
    print(sha256(raw).hexdigest(), verify(json.loads(raw)))
    if not options.capture:
        require(sha256(raw).hexdigest() == PIN)


if __name__ == "__main__":
    main()
