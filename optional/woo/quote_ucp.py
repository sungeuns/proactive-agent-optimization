"""Native WooCommerce UCP checkout creation in a disposable, offline loopback lab."""

import argparse
import json
import secrets
from itertools import product
from unittest.mock import patch

from . import turns_batch as lab
from .basket_store import insert
from .prices import require
from .quote_http import Guest, quote_router

OUT = lab.RESULT.with_name("quote-ucp.json")
VERSION = "2026-04-08"
PROFILES = ("none", "postal", "full")
ROUTE = "/wc/ucp/v1/checkout-sessions"
BYTES = ("send_head", "send_body", "get_head", "get_body")
ERRORS = {
    "out_of_stock",
    "discount_code_expired",
    "discount_code_invalid",
    "discount_code_combination_disallowed",
    "discount_code_user_ineligible",
    "discount_code_user_not_logged_in",
}
SAMPLES = tuple(product(lab.PRICES, (False, True), lab.ZONES, ("save10",))) + tuple(
    product(
        (100000,), (False,), lab.ZONES, ("one", "ended", "private", "notissued", "out")
    )
)


def native_router(dest, source):
    """Narrow the authenticated CLI fixture to the single native POST."""
    require(
        dest.parent.as_posix() == "/tmp" and dest.name.startswith("ow-wc-"), "Lab only"
    )
    plugin = dest / "wordpress/wp-content/mu-plugins"
    plugin.mkdir(mode=0o700, exist_ok=True)
    with (plugin / "quote-ucp.php").open("x") as f:
        f.write("""<?php
if (PHP_SAPI === 'cli' && defined('ABSPATH') && ABSPATH===getenv('OW_LAB').'/wordpress/'
    && defined('WP_HTTP_BLOCK_EXTERNAL') && WP_HTTP_BLOCK_EXTERNAL) {
    add_action('wp_loaded', static function() {
        if (get_option('woocommerce_feature_ucp_enabled') !== 'yes') {
            update_option('woocommerce_feature_ucp_enabled', 'yes');
        }
    });
}
""")
    router = quote_router(dest, source)
    src = router.read_text()
    src = insert(
        src,
        "if (PHP_SAPI !== 'cli-server'",
        """
$prefix = '/wp-json/wc/ucp/v1/';
$path = substr($uri, strlen($prefix));
$allowed = ($_SERVER['REQUEST_METHOD']==='POST' && $_SERVER['REQUEST_URI']===$uri
    && !isset($_SERVER['HTTP_COOKIE']) && !isset($_SERVER['HTTP_CART_TOKEN'])
    && !isset($_SERVER['HTTP_AUTHORIZATION'])) ? ['checkout-sessions'] : [];
""",
    )
    src = insert(
        src,
        "$calls = 0;",
        """
if (!\\Automattic\\WooCommerce\\StoreApi\\Utilities\\Ucp\\Utils::is_enabled()
    || !\\Automattic\\WooCommerce\\StoreApi\\Utilities\\Ucp\\Utils::is_checkout_enabled()) {
    throw new RuntimeException('Official guest checkout not enabled');
}
function ow_counts() {
    global $wpdb;
    return [(int)$wpdb->get_var("SELECT COUNT(*) FROM {$wpdb->prefix}woocommerce_sessions"),
            (int)$wpdb->get_var("SELECT COUNT(*) FROM {$wpdb->prefix}wc_ucp_idempotency_keys")];
}
$prior = ow_counts();
register_shutdown_function(static function () use ($dir,$prior) {
    file_put_contents("$dir/native-counts", json_encode([$prior,ow_counts()])."\\n",FILE_APPEND);
});
""",
    )
    marker = "'/wc/store/v1/'.$path;"
    require(src.count(marker) == 1, "REST dispatch changed")
    router.write_text(src.replace(marker, "'/wc/ucp/v1/'.$path;"))
    return router


def payload(pid, zone, coupon, profile):
    require(profile in PROFILES and zone in lab.ZONES, "Unknown profile")
    require(
        coupon in ("save10", "ended", "private", "one", "notissued"), "Unknown coupon"
    )
    body = {
        "line_items": [{"item": {"id": str(pid)}, "quantity": 1}],
        "discounts": {"codes": [coupon]},
    }
    if profile != "none":
        a = lab.address(zone)
        addr = {
            "address_country": zone,
            "postal_code": a["postcode"],
            "address_region": a["state"],
        }
        if profile == "full":
            addr.update(
                first_name="Test",
                last_name="Fixture",
                address_locality="Lab",
                street_address="Synthetic",
            )
            body["buyer"] = {"email": "fixture@example.invalid"}
        body.update(shipping_address=addr, billing_address=addr)
    return body


class Native(Guest):
    def path(self, route):
        # Guest uses a closed set of internal labels. The on-wire request is
        # always the native create route, never the Store API batch endpoint.
        require(route == "batch" and not self.trace, "One creation only")
        return ROUTE

    def create(self, zone, coupon, profile):
        self.headers["UCP-Agent"] = f'version="{VERSION}"'
        self.headers["Idempotency-Key"] = secrets.token_hex(16)
        status, data = super().call("batch", payload(self.pid, zone, coupon, profile))
        self.trace[0]["route"] = "create"
        return status, data


def evidence(status, data, pid, code, price):
    """Extract only fixed-schema outcomes. Never record response text or handles."""
    ucp = data["ucp"]
    require(ucp["version"] == VERSION, "Unexpected UCP version")
    messages = data.get("messages", [])
    errors = [m["code"] for m in messages if m["code"] != "missing"]
    missing = [m["path"] for m in messages if m["code"] == "missing"]
    require(set(errors) <= ERRORS, "Unexpected rejection")
    require(
        set(missing) <= {"$.buyer.email", "$.shipping_address", "$.billing_address"},
        "Missing fields",
    )
    if status == 200 and ucp["status"] == "error":
        require(errors == ["out_of_stock"] and "totals" not in data, "Unexpected error")
        return {"http": status, "errors": errors}
    require(
        status == 201 and ucp["status"] == "success" and data.get("id"),
        "Creation error",
    )
    require(
        data["currency"] == "KRW"
        and data["status"] in ("incomplete", "ready_for_complete"),
        "Unexpected state",
    )
    (line,) = data["line_items"]
    require(
        line["item"]["id"] == str(pid)
        and line["item"]["price"] == price
        and line["quantity"] == 1,
        "Wrong item",
    )
    entries = data["totals"]
    totals = {e["type"]: e["amount"] for e in entries}
    require(
        len(entries) == len(totals)
        and set(totals) <= {"subtotal", "total", "tax", "discount", "fulfillment"},
        "Nonunique totals",
    )
    require(
        all(type(v) is int for v in totals.values())
        and totals["subtotal"] == price
        and totals["tax"] == 0,
        "Unexpected amounts",
    )
    require(sum(totals.values()) == 2 * totals["total"], "Unbalanced invoice")
    discounts = data["discounts"]
    require(discounts["codes"] == [code], "No echo of code")
    applied = discounts.get("applied")
    require(
        isinstance(applied, list) and [x["code"] for x in applied] in ([], [code]),
        "Unexpected code",
    )
    require(
        sum(x["amount"] for x in applied) == -totals.get("discount", 0),
        "Discount mismatch",
    )
    return {
        "http": status,
        "state": data["status"],
        "errors": errors,
        "missing": sorted(missing),
        "applied": bool(applied),
        "shipping": totals.get("fulfillment"),
        "total": totals["total"],
        "discount": -totals.get("discount", 0),
        "delivery_detail": any(
            data.get(k) for k in ("fulfillment", "shipping_address", "shipping_rates")
        ),
    }


def reference(ask, pid, case):
    price, before, zone, coupon = case
    code = "save10" if coupon == "out" else coupon
    ask("update", id=pid, stock=coupon != "out", price=price)
    for country in lab.ZONES:
        prior = before if country == zone else not before
        rules = ask("zones", op="set", country=country, before_coupon=prior)
        require(
            rules == {"fee": 15000, "minimum": 100000, "before_coupon": prior},
            "Fixture drift",
        )
    result = ask("rest", id=pid, coupon=code, **lab.address(zone))
    return code, {k: result[k] for k in ("status", "total", "shipping", "discount")}


def measure():
    rows = []
    counts = [0]
    with patch("optional.woo.quote_http.quote_router", native_router), lab.fixture(
        quote_lab=True
    ) as (ask, pid, port, key, metrics):
        versions = ask("versions")
        for i, case in enumerate(SAMPLES):
            code, ref = reference(ask, pid, case)
            runs = []
            for profile, compressed in product(PROFILES, (False, True)):
                g = Native(port, key, pid, metrics, counts, compressed)
                status, data = g.create(case[2], code, profile)
                obs = evidence(status, data, pid, code, case[0])
                (meter,) = g.trace
                require(meter["callbacks"] == 1, "Unexpected route count")
                raw = metrics.with_name("native-counts").read_text().splitlines()
                require(len(raw) == counts[0], "Missing native counters")
                start, end = json.loads(raw[-1])
                require(end[0] == meter["sessions"], "Session count changed")
                runs.append(
                    {
                        "profile": profile,
                        "gzip": compressed,
                        "observed": obs,
                        "bytes": [meter[k] for k in BYTES],
                        "sessions": end[0] - start[0],
                        "keys": end[1] - start[1],
                    }
                )
            rows.append({"case": list(case), "reference": ref, "runs": runs})
            print(i, case[-1], ref["status"], flush=True)
        return {
            "versions": versions,
            "ucp": VERSION,
            "byte_order": list(BYTES),
            "rows": rows,
            "orders": ask("orders")["count"],
            "requests": counts[0],
        }


def check(data):
    require(
        data["ucp"] == VERSION and data["versions"]["woocommerce"] == "11.4.1",
        "Version drift",
    )
    require(
        data["byte_order"] == list(BYTES) and data["orders"] == 0, "Unexpected report"
    )
    require(data["requests"] == len(SAMPLES) * len(PROFILES) * 2, "Wrong request count")
    for case, row in zip(SAMPLES, data["rows"], strict=True):
        price, before, _, coupon = case
        require(row["case"] == list(case), "Case changed")
        ref = row["reference"]
        if coupon in ("one", "save10"):
            discount = 1 if coupon == "one" else 10000
            shipping = 0 if (price if before else price - discount) >= 100000 else 15000
            require(
                ref
                == {
                    "status": "ready",
                    "discount": discount,
                    "shipping": shipping,
                    "total": price - discount + shipping,
                },
                "Store API differs from rules",
            )
        else:
            status = "unavailable" if coupon == "out" else "coupon_rejected"
            require(
                ref
                == {
                    "status": status,
                    "discount": None,
                    "shipping": None,
                    "total": None,
                },
                "Wrong denial",
            )
        seen = {}
        for pair, run in zip(
            product(PROFILES, (False, True)), row["runs"], strict=True
        ):
            profile, zipped = pair
            require(
                run["profile"] == profile and run["gzip"] is zipped, "Wrong profile"
            )
            require(
                len(run["bytes"]) == 4
                and all(type(x) is int and x > 0 for x in run["bytes"]),
                "Missing bytes",
            )
            obs = run["observed"]
            require(
                seen.setdefault(profile, obs) == obs, "Compression changed response"
            )
            require(
                run["sessions"] == run["keys"] == int(coupon != "out"),
                "Unexpected persistent state",
            )
            if coupon == "out":
                require(
                    obs == {"http": 200, "errors": ["out_of_stock"]},
                    "Stock refusal changed",
                )
                continue
            require(
                obs["http"] == 201 and not obs["delivery_detail"], "Wrong response form"
            )
            require(
                obs["state"]
                == ("ready_for_complete" if profile == "full" else "incomplete"),
                "State changed",
            )
            require(
                obs["missing"]
                == (
                    []
                    if profile == "full"
                    else ["$.billing_address", "$.buyer.email", "$.shipping_address"]
                ),
                "Missing fields changed",
            )
            if ref["status"] == "ready":
                require(
                    obs["applied"]
                    and not obs["errors"]
                    and obs["discount"] == ref["discount"],
                    "Coupon not applied",
                )
                if profile != "none":
                    require(
                        obs["total"] == ref["total"]
                        and obs["shipping"] == (ref["shipping"] or None),
                        "Wrong address-specific total",
                    )
            else:
                reason = {
                    "ended": "expired",
                    "private": "user_ineligible",
                    "notissued": "invalid",
                }[coupon]
                require(
                    not obs["applied"]
                    and obs["errors"] == ["discount_code_" + reason]
                    and obs["discount"] == 0,
                    "Coupon denial changed",
                )
            require(
                obs["shipping"] in (None, 15000)
                and obs["total"] == price - obs["discount"] + (obs["shipping"] or 0),
                "Wrong sum in observed response",
            )


def summary(data, profile, zipped):
    """The 100,000 KRW ceiling is a post-hoc local decision test only."""
    pairs = [
        (r["reference"], v)
        for r in data["rows"]
        for v in r["runs"]
        if v["profile"] == profile and v["gzip"] is zipped
    ]
    valid = [
        (r["total"], v["observed"]["total"]) for r, v in pairs if r["status"] == "ready"
    ]
    return {
        "cases": len(pairs),
        "accepted": len(valid),
        "total_matches": sum(actual == seen for actual, seen in valid),
        "false_positive": sum(seen <= 100000 < actual for actual, seen in valid),
        "false_negative": sum(actual <= 100000 < seen for actual, seen in valid),
        "ready_but_rejected": sum(
            r["status"] == "coupon_rejected"
            and v["observed"].get("state") == "ready_for_complete"
            for r, v in pairs
        ),
        "sessions": sum(v["sessions"] for _, v in pairs),
        "keys": sum(v["keys"] for _, v in pairs),
        "save10_bytes": sum(sum(v["bytes"]) for _, v in pairs[:12]),
        "all_bytes": sum(sum(v["bytes"]) for _, v in pairs),
    }


def compare(data, wire):
    """Compare the other lab's paired samples only after checking every reference."""
    require(wire["versions"] == data["versions"], "Unmatched versions")
    totals = {False: 0, True: 0}
    cases = set()
    for row in wire["rows"]:
        same = data["rows"][row["sample"]]
        require(
            same["case"] == row["case"]
            and all(row["reference"].get(k) == v for k, v in same["reference"].items()),
            "Unmatched reference",
        )
        for compressed in totals:
            (trial,) = [
                v
                for v in row["runs"]
                if v["zip"] is compressed and v["mode"] == "quote"
            ]
            require(trial["answer"] == row["reference"], "Mismatched quote outcome")
            cases.add((row["repeat"], row["sample"], compressed))
            if row["sample"] < 12:
                (call,) = trial["calls"]
                totals[compressed] += sum(call[k] for k in BYTES)
    require(
        len(wire["rows"]) == 2 * len(SAMPLES)
        and cases == set(product(range(2), range(len(SAMPLES)), (False, True))),
        "Unpaired trials",
    )
    return {key: amount / 2 for key, amount in totals.items()}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    action = parser.add_mutually_exclusive_group()
    action.add_argument(
        "--measure", action="store_true", help="create a new report only if absent"
    )
    action.add_argument(
        "--rerun", action="store_true", help="repeat locally without writing a report"
    )
    parser.add_argument("--compare", action="store_true")
    opt = parser.parse_args()
    if opt.measure or opt.rerun:
        require(opt.rerun or not OUT.exists(), "Existing report")
        data = measure()
        check(data)
        if opt.measure:
            with OUT.open("xb") as target:
                target.write(lab.canonical(data))
    else:
        data = json.loads(OUT.read_bytes())
        check(data)
    if not opt.rerun:
        require(OUT.read_bytes() == lab.canonical(data), "Noncanonical result")
    print("UCP", data["ucp"], data["requests"], "requests")
    for profile, zipped in product(PROFILES, (False, True)):
        print(profile, zipped, summary(data, profile, zipped))
    if opt.compare:
        print(
            "quote-wire 12 cases",
            compare(data, json.loads(OUT.with_name("quote-wire.json").read_bytes())),
        )
