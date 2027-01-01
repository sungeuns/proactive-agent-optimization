"""Swift ZIP against one disposable WooCommerce store. No database for offline checks."""

import argparse
import hashlib
import json
import tempfile
import time
import zipfile
from pathlib import Path
from unittest.mock import patch

import tools
from tools import swift_kit as kit
from tools.sale_times import require, unique

OUT = kit.ROOT / "results/swift-faults.json"
SHA = "c9c82c19da566c70103ef5e4997675586bb24b2e533e95999068809700eb4fea"
CASES = ("control", "reset", "plus_one", "shipping", "lost", "stop", "late", "stock")
# Installed only in the temporary CLI fixture. It cannot accept other products or statuses.
STOCK = """
if ($role==='nativewatch' && ($input['op']??'')==='swift_stock') {
    if (PHP_SAPI!=='cli' || !defined('ABSPATH') || !WP_HTTP_BLOCK_EXTERNAL ||
        !DISABLE_WP_CRON || get_current_user_id() || wp_get_environment_type()!=='local' ||
        home_url()!=='http://offerwatch.invalid' ||
        get_option('active_plugins')!==['woocommerce/woocommerce.php']) exit(1);
    $p=wc_get_product(11);
    $m=get_user_by('login','lead-manager');
    if (!$m || !user_can($m,'manage_woocommerce') || !$p || !$p->is_type('simple') ||
        $p->get_sku()!=='LEAD-B' || !$p->is_in_stock() || !$p->is_on_sale()) exit(1);
    wp_set_current_user($m->ID);
    $p->set_stock_status('outofstock');
    $p->save();
    wp_set_current_user(0);
    ow_reply(['available'=>(new WC_Product_Simple(11))->is_in_stock()]);
}
"""


def archive():
    source = kit.ZIP if kit.ZIP.is_file() else kit.ROOT / kit.ZIP.name
    blob = source.read_bytes()
    require(blob == kit.package() and hashlib.sha256(blob).hexdigest() == SHA)
    return source


def receive(raw):
    """Keep only statuses, stock error flag, address application and anonymous amounts."""
    address, add = json.loads(raw, object_pairs_hook=unique)["responses"]
    where = address["body"]
    applied = where["items_count"] == 0 and all(
        where[key]["country"] == "KR" and where[key]["postcode"] == "04524"
        for key in ("billing_address", "shipping_address")
    )
    codes = [address["status"], add["status"]]
    require(all(type(x) is int and 100 <= x <= 599 for x in codes))
    values = None
    if codes[1] == 201:
        totals = add["body"]["totals"]
        require(totals["currency_code"] == "KRW" and totals["currency_minor_unit"] == 0)
        values = [int(totals["total_" + x]) for x in ("items", "shipping", "price")]
    out = {"subcodes": codes, "address_applied": applied, "amounts": values}
    if codes[1] != 201:
        out["out_of_stock"] = (
            add["body"].get("code") == "woocommerce_rest_product_out_of_stock"
        )
    return out


def attempt(s, home, factory, send, reader=None):
    try:
        result = s.tick(
            home, factory, _send=send, reader=reader or s.native.launch.product
        )
    except TimeoutError:
        return "timeout", []
    except ValueError:
        return "rejected", []
    return result["state"], [alert["total"] for alert in result["alerts"]]


def trial(s, folder, call, command, server):
    def factory(origin):
        return s.c.HTTPS(origin, server.lab)

    policy = {
        "origin": s.c.LAB,
        "item": [11, "LEAD-B", 100000],
        "shipping": 2500,
        "budget": 1,
        "reads": 2,
        "interval": 1,
        "cadence": 3,
        "until": int(time.time()) + 150,
    }
    due = []
    for name in CASES:
        home = folder / name
        s.begin(home, policy)
        first = s.tick(home, factory)
        require(first["state"] == "regular" and first["spent"] == 0)
        due.append(first["next"])
    require([r["status"] for r in server.metrics] == [200] * len(CASES))
    time.sleep(max(0, max(due) / 1000 + 0.05 - time.time()))
    start = int(time.time())

    def sale(unit):
        actual = command("sale", start=start, end=start + 100, unit=unit)
        require(actual["price"] == unit and actual["on_sale"])
        return actual["price"]

    def run(name):
        home = folder / name
        row = {}
        before = len(server.metrics)

        def reader(fetch, p):
            page = s.native.launch.product(fetch, p)
            require(page["sale"] and page["unit"] == 97500)
            row["public"] = page["unit"]
            return page

        def send(fetch, key, payload):
            require([r[2] for r in fetch.traffic] == [200])
            require(payload == s.request(key, 11))
            state = s.checked(home)
            row["debit"] = [state["reads"], state["spent"]]
            require(row["debit"] == [2, 1] and state["next"] is None)
            if name == "reset":
                require(not command("reset")["on_sale"])
            elif name == "plus_one":
                sale(97501)
            elif name == "shipping":
                call(("seller", "dearer"))
            elif name == "stock":
                require(command("swift_stock")["available"] is False)
            raw = s.post(fetch, key, payload)
            row.update(receive(raw))
            if name == "lost":
                raise TimeoutError
            if name == "stop":
                require(s.stop(home)["state"] == "stopped")
            if name == "late":
                row["after_reply_unit"] = sale(97501)
            return raw

        # Read via the original ZIP reader and retain only its validated public price.
        row["state"], row["alerts"] = attempt(s, home, factory, send, reader)
        row["http"] = [m["status"] for m in server.metrics[before:]]
        row["batch_callbacks"] = server.metrics[-1]["callbacks"]
        saved = s.memory.current(home)
        if name == "stop":
            require(saved == {"stopped": True})
            row["saved"] = "stopped"
        else:
            require([saved["reads"], saved["spent"]] == row["debit"])
            require(saved["next"] is None)
            row["saved"] = "sent" if saved["sent"] else "spent"
        count = len(server.metrics)
        row["repeat"], alerts = attempt(s, home, factory, s.post)
        require(not alerts and saved == s.memory.current(home))
        row["repeat_http"] = len(server.metrics) - count
        return row

    rows = {}
    sale(97500)
    for name in CASES:
        rows[name] = run(name)
        if name in ("reset", "plus_one", "late"):
            sale(97500)
        if name == "shipping":
            call(("seller", "cheaper"))
    return {"sha256": SHA, "regular_reads": len(due), "cases": rows}


def measure():
    path = archive()
    with (
        patch.object(tools, "__path__", [str(path) + "/tools", *tools.__path__]),
        tempfile.TemporaryDirectory(dir="/tmp") as tmp,
    ):
        from tools import swift as s

        from . import swift_store as lab

        for module in (s, s.c, s.native, s.a, s.sprint):
            require(module.__file__.startswith(str(path) + "/tools/"))
        folder = Path(tmp)
        cart = folder / "cart.php"
        with zipfile.ZipFile(path) as z:
            cart.write_bytes(z.read(kit.PLUGIN))
        fixture = lab.wire_store.fixture
        with (
            patch.object(fixture, "ROUTE", STOCK + fixture.ROUTE),
            lab.store(cart, folder, ("batch",)) as (call, _, cmd, _secret, servers),
        ):
            return trial(s, folder, call, cmd, servers["batch"])


def audit(data):
    """Keep the stale late observation as a required negative result."""
    expected = {
        "control": ("checked", [97500, 2500, 100000]),
        "reset": ("unconfirmed", [111000, 2500, 113500]),
        "plus_one": ("changed", [97501, 2500, 100001]),
        "shipping": ("rejected", [97500, 4000, 101500]),
        "lost": ("timeout", [97500, 2500, 100000]),
        "stop": ("rejected", [97500, 2500, 100000]),
        "late": ("checked", [97500, 2500, 100000]),
        "stock": ("rejected", None),
    }
    require(set(data) == {"sha256", "regular_reads", "cases"} and data["sha256"] == SHA)
    require(set(data["cases"]) == set(CASES) == set(expected))
    require(type(data["regular_reads"]) is int and data["regular_reads"] == len(CASES))
    for name, (state, amounts) in expected.items():
        raised = state == "checked"
        stopped = name == "stop"
        row = {
            "public": 97500,
            "debit": [2, 1],
            "subcodes": [200, 400 if name == "stock" else 201],
            "address_applied": True,
            "amounts": amounts,
            "state": state,
            "alerts": [100000] if raised else [],
            "http": [200, 200, 207],
            "batch_callbacks": 3,
            "saved": "stopped" if stopped else "sent" if raised else "spent",
            "repeat": "rejected" if stopped else "done",
            "repeat_http": 0,
        }
        if name == "late":
            row["after_reply_unit"] = 97501
        if name == "stock":
            row["out_of_stock"] = True
        require(
            json.dumps(data["cases"][name], sort_keys=True)
            == json.dumps(row, sort_keys=True),
            name,
        )
    return data


def report():
    archive()
    return audit(json.loads(OUT.read_bytes(), object_pairs_hook=unique))


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--measure", action="store_true")
    if cli.parse_args().measure:
        result = audit(measure())
        OUT.write_text(json.dumps(result, indent=2) + "\n")
    print(json.dumps(report()))
