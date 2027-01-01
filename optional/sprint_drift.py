"""Observe a real isolated Store API cart under shipping, fee, stock and address changes."""

import argparse
import json
import secrets
import socket
import subprocess
import time
from contextlib import contextmanager
from http.client import HTTPConnection
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from optional import lead_woo as base
from optional import mismatch_woo
from tools import sprint
from tools import store_clock as clock
from tools.sale_times import require

REPORT = base.REPORT.with_name("sprint-drift.json")
ITEM = [11, "LEAD-B", 100000]
POSTAL = "04524"
CUSTOMER = {"country": "KR", "postcode": POSTAL, "city": "", "state": ""}
ROLE = "if ($role==='sprint_drift') {require __DIR__.'/../sprint_drift.php';exit(1);}\n"


@contextmanager
def fixture(*, guard=False):
    runtime = base.runtime
    database = runtime.database
    records = []
    router = (runtime.HERE / "turns_batch.php").read_text()
    marker = "$calls = 0;"
    require(router.count(marker) == 1)
    source = str(Path(__file__).resolve().with_suffix(".php")).replace("'", "\\'")
    router = router.replace(marker, f"require '{source}';\n" + marker)

    @contextmanager
    def remember(dest, root, exe, env):
        with database(dest, root, exe, env) as secret:
            records.append(
                (
                    dest,
                    env
                    | {
                        "OW_LAB": str(dest),
                        "OW_DB_PASS": secret,
                        "OW_SALT": secrets.token_hex(48),
                        "OW_LAB_KEY": secrets.token_hex(24),
                        "OW_LAB_ITEM": "11",
                    },
                )
            )
            yield secret

    with (
        patch.object(base, "ROLE", base.ROLE + mismatch_woo.ROLE + ROLE),
        patch.object(runtime, "database", remember),
        base.shop() as (ask, ids, _),
    ):
        require(ids[ITEM[1]] == 11)
        ((dest, env),) = records
        if guard:
            env["OW_DRIFT_GUARD"] = "yes"
        path = dest / "private.php"
        path.write_text(router)
        doc = dest / "http"
        doc.mkdir(mode=0o700)
        with socket.socket() as link:
            link.bind(("127.0.0.1", 0))
            port = link.getsockname()[1]
        command = [
            *runtime.binaries()[-1],
            "-d",
            "memory_limit=512M",
            "-d",
            "opcache.enable_cli=1",
            "-d",
            "display_errors=stderr",
            "-d",
            "sendmail_path=/bin/false",
            "-d",
            "allow_url_fopen=0",
            "-d",
            "date.timezone=UTC",
            "-S",
            f"127.0.0.1:{port}",
            "-t",
            doc,
            path,
        ]
        with subprocess.Popen(
            command,
            cwd=doc,
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        ) as server:
            try:
                for _ in range(100):
                    require(server.poll() is None)
                    try:
                        with socket.create_connection(("127.0.0.1", port), timeout=0.2):
                            break
                    except ConnectionRefusedError:
                        time.sleep(0.02)
                else:
                    raise RuntimeError("Temporary HTTP unavailable")
                yield ask, (port, env["OW_LAB_KEY"])
            finally:
                server.terminate()
                try:
                    server.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    server.kill()


def request(site, token=None, route="cart", body=None, *, challenge=None):
    port, key = site
    raw = clock.compact(body) if body else None
    headers = {
        "X-OW-Lab": key,
        "Connection": "close",
        "Accept": "application/json",
        "Cache-Control": "no-cache",
    }
    if challenge is not None:
        headers["X-OfferWatch-Check"] = challenge
        headers["Cache-Control"] = "no-cache, no-store"
    if token:
        headers["Cart-Token"] = token
    if body:
        headers["Content-Type"] = "application/json"
    conn = HTTPConnection("127.0.0.1", port, timeout=10)
    try:
        conn.request("POST" if body else "GET", clock.API + route, raw, headers)
        resp = conn.getresponse()
        data = resp.read()
        require(resp.status in (200, 201, 400, 409) and 0 < len(data) <= clock.LIMIT)
        count = int(resp.getheader("X-Lab-Rate-Calls"))
        stamp = {"code": resp.status, "rates": count, "bytes": len(data)}
        echo = resp.getheader("X-OfferWatch-Rates")
        if challenge is not None:
            require(echo is None or (challenge and echo == challenge))
            stamp.update(
                echo=echo is not None,
                no_store="no-store" in resp.getheader("Cache-Control", ""),
                age_zero=resp.getheader("Age", "0") == "0",
            )
        else:
            require(echo is None)
        return resp.getheader("Cart-Token"), json.loads(data), stamp
    finally:
        conn.close()


def describe(data):
    try:
        values = clock.decode_cart(data, ITEM, POSTAL)
    except (KeyError, TypeError, IndexError, ValueError):
        values = None
    address = data.get("shipping_address", {})
    amount = data.get("totals", {}).get("total_price")
    return {
        "values": values,
        "items": data.get("items_count"),
        "errors": len(data.get("errors", [])),
        "postal": address.get("postcode") == POSTAL,
        "contact": bool(data.get("billing_address", {}).get("email")),
        "display": int(amount) if amount is not None else None,
    }


def customer(address=CUSTOMER, billing=None):
    return {"shipping_address": address, "billing_address": billing or address}


def fresh(site):
    token = None
    logs = []
    for route, body in (
        ("cart", None),
        ("cart/update-customer", customer()),
        ("cart/add-item", {"id": 11, "quantity": 1}),
    ):
        token, data, entry = request(site, token, route, body)
        logs.append(entry)
        if route != "cart/add-item":
            require(
                token
                and entry["code"] == 200
                and not data["items"]
                and not data["coupons"]
            )
    return token, {"requests": logs, **describe(data)}


def again(site, token):
    token, data, entry = request(site, token)
    require(token and entry["code"] == 200)
    return token, {"requests": [entry], **describe(data)}


def mutation(ask, step):
    if step in ("sale", "cheaper", "dearer", "minimum", "raise_minimum", "end"):
        ask("mismatch_woo", op=step)
    elif step in ("fee-on", "fee-off"):
        ask("lead_woo", op=step)
    elif step in ("out", "in"):
        ask("update", id=11, stock=step == "in")
    else:
        ask("sprint_drift", op=step)
    return ask("sprint_drift", op="inspect")


def ms():
    return time.monotonic_ns() // 1_000_000


AGES = (5, 30, 60, 115, 122)


def aging():
    # Real elapsed seconds, including a deliberate measurement outside the 120 s policy.
    with fixture() as (ask, site):
        versions = ask("versions")
        mutation(ask, "sale")
        prior = mutation(ask, "cheaper")
        old = []
        for _ in range(len(AGES) + 1):
            token, item = fresh(site)
            require(token and item["values"] == [97500, 2500, 0, 100000])
            old.append((token, ms()))
        require(len({token for token, t in old}) == len(old))
        active, start = old.pop()
        current = mutation(ask, "dearer")
        changed = ms() - start
        readings = []
        for age, (unused, created) in zip(AGES, old, strict=True):
            time.sleep(max(0, (start + age * 1000 - ms()) / 1000))
            began = ms()
            active, reading = again(site, active)
            delayed = ms()
            _, waiting = again(site, unused)
            _, new = fresh(site)
            readings.append(
                {
                    "target_s": age,
                    "active_ms": began - start,
                    "idle_ms": delayed - created,
                    "done_ms": ms() - start,
                    "active": reading,
                    "idle": waiting,
                    "fresh": new,
                }
            )
            print(
                "age",
                age,
                reading["values"],
                waiting["values"],
                new["values"],
                flush=True,
            )
        reset = mutation(ask, "invalidate")
        _, last = again(site, active)
        return {
            "versions": versions,
            "shipping_version_changed": prior["version"] != current["version"],
            "changed_ms": changed,
            "readings": readings,
            "reset": reset["version"] != current["version"],
            "after": last,
            "orders": ask("orders")["count"],
        }


STEPS = (
    "inspect",
    "fee-on",
    "fee-off",
    "end",
    "sale",
    "out",
    "in",
    "minimum",
    "invalidate",
    "raise_minimum",
    "invalidate",
    "dearer",
    "fee-on",
    "fee-off",
    "invalidate",
    "cheaper",
    "invalidate",
    "option-up",
    "invalidate",
    "option-down",
    "invalidate",
    "option-free",
    "invalidate",
    "option-paid",
    "invalidate",
)
INPUTS = ("same", "postcode", "billing", "email", "street", "quantity", "other")


def compare(ask, site):
    mutation(ask, "sale")
    prior = mutation(ask, "cheaper")
    token, initial = fresh(site)
    since = ms()
    rows = []
    for step in STEPS:
        current = mutation(ask, step)
        token, reused = again(site, token)
        independent, new = fresh(site)
        require(token and independent != token)
        row = {
            "step": step,
            "changed": current["version"] != prior["version"],
            "cost": current["cost"],
            "minimum": current["minimum"],
            "get": reused,
            "fresh": new,
            "age_ms": ms() - since,
        }
        rows.append(row)
        print(
            step,
            row["changed"],
            reused["requests"][0]["rates"],
            reused["values"],
            new["values"],
            flush=True,
        )
        prior = current
    return {"initial": initial, "rows": rows}


def address_changes(site):
    cases = {}
    for mode in INPUTS:
        token, initial = fresh(site)
        require(initial["values"] == [97500, 2500, 0, 100000])
        route = "cart/update-customer"
        body = customer()
        alternate = CUSTOMER | {"postcode": "03187"}
        if mode == "postcode":
            body = customer(alternate)
        elif mode == "billing":
            body = customer(CUSTOMER, alternate)
        elif mode == "email":
            body = customer(CUSTOMER, CUSTOMER | {"email": "synthetic@example.invalid"})
        elif mode == "street":
            body = customer(CUSTOMER | {"address_1": "LAB"})
        elif mode in ("quantity", "other"):
            route = "cart/add-item"
            body = {"id": 11 if mode == "quantity" else 12, "quantity": 1}
        key, _, action = request(site, token, route, body)
        require(key and action["code"] in (200, 201))
        key, data, entry = request(site, key)
        result = describe(data)
        cases[mode] = {
            "mutation": action,
            "read": entry,
            **result,
            "street": bool(data["shipping_address"].get("address_1")),
            "billing": data["billing_address"].get("postcode") == POSTAL,
        }
        print(mode, cases[mode], flush=True)
    return cases


def race(ask, site):
    mutation(ask, "cheaper")
    mutation(ask, "invalidate")
    mutation(ask, "fee-on")
    token, high = fresh(site)
    times = [ms()]
    mutation(ask, "fee-off")
    merchant, public = fresh(site)
    times.append(ms())
    changed = mutation(ask, "dearer")
    times.append(ms())
    key, reused = again(site, token)
    times.append(ms())
    clean, now = fresh(site)
    times.append(ms())
    require(len({token, merchant, clean}) == 3)
    key, data, entry = request(site, key, "cart/update-customer", customer())
    same = {"requests": [entry], **describe(data)}
    times.append(ms())
    reset = mutation(ask, "invalidate")
    _, fixed = again(site, key)
    times.append(ms())
    row = {
        "age_ms": [n - times[0] for n in times],
        "high": high,
        "public": public,
        "get": reused,
        "fresh": now,
        "same_address": same,
        "reset": fixed,
        "invalidated": reset["version"] != changed["version"],
    }
    print(
        "race",
        row["age_ms"],
        [
            row[k]["values"]
            for k in ("high", "public", "get", "fresh", "same_address", "reset")
        ],
        flush=True,
    )
    return row


def mutations():
    with fixture() as (ask, site):
        data = {
            "versions": ask("versions"),
            "changes": compare(ask, site),
            "address": address_changes(site),
            "races": [race(ask, site) for _ in range(3)],
            "orders": ask("orders")["count"],
        }
    return data


GUARD_CASES = (
    ("inspect", "missing"),
    ("inspect", "fresh"),
    ("inspect", "repeat"),
    ("dearer", "repeat"),
    ("inspect", "fresh"),
    ("inspect", "repeat"),
    ("inspect", "bad"),
    ("cheaper", "fresh"),
    ("minimum", "fresh"),
    ("raise_minimum", "fresh"),
    ("fee-on", "fresh"),
    ("fee-off", "fresh"),
    ("out", "fresh"),
    ("in", "fresh"),
    ("end", "fresh"),
    ("sale", "fresh"),
)


def strict(data):
    try:
        return sprint.inspect_cart(
            clock.compact(data), {"item": ITEM, "shipping": 2500}
        )
    except (ValueError, TypeError, KeyError, IndexError):
        return None


def guard_trial(enabled):
    with fixture(guard=enabled) as (ask, site):
        mutation(ask, "sale")
        mutation(ask, "cheaper")
        token, initial = fresh(site)
        rows = []
        challenge = None
        began = ms()
        for step, nonce in GUARD_CASES:
            mutation(ask, step)
            if nonce == "fresh":
                challenge = secrets.token_hex(16)
            elif nonce == "bad":
                challenge = "invalid"
            token, data, entry = request(site, token, challenge=challenge)
            require(token and entry["code"] == 200)
            checked = strict(data)
            _, new = fresh(site)
            observed = describe(data)
            rows.append(
                {
                    "step": step,
                    "kind": nonce,
                    "http": entry,
                    "get": observed,
                    "fixed": checked,
                    "fresh": new,
                    "age_ms": ms() - began,
                }
            )
            print(
                "guard",
                enabled,
                step,
                nonce,
                entry,
                observed["values"],
                new["values"],
                checked,
                flush=True,
            )
        controls = []
        if enabled:
            for label, body in [
                ("billing", customer(CUSTOMER, CUSTOMER | {"postcode": "03187"})),
                (
                    "email",
                    customer(
                        CUSTOMER, CUSTOMER | {"email": "synthetic@example.invalid"}
                    ),
                ),
                ("street", customer(CUSTOMER | {"address_1": "LAB"})),
            ]:
                key, old = fresh(site)
                require(old["values"] == [97500, 2500, 0, 100000])
                key, _, change = request(site, key, "cart/update-customer", body)
                require(change["code"] == 200)
                _, d, request_info = request(site, key, challenge=secrets.token_hex(16))
                controls.append(
                    {
                        "case": label,
                        "http": request_info,
                        "general": describe(d)["values"],
                        "fixed": strict(d),
                    }
                )
        return {
            "versions": ask("versions"),
            "initial": initial,
            "rows": rows,
            "changed_address": controls,
            "echo_test": previous_echo(site, enabled),
            "orders": ask("orders")["count"],
        }


def previous_echo(site, enabled):
    """Send the real client request, replace only a response header in memory for the middle GET."""
    port, secret = site
    fetch = SimpleNamespace(host="offerwatch.invalid", ssl=None, lab=None, traffic=[])
    key, _ = fresh(site)
    previous = None
    observations = []
    challenges = set()

    class Local(HTTPConnection):
        def __init__(self, host, *, context, timeout):
            require(host == fetch.host)
            super().__init__("127.0.0.1", port, timeout=timeout)

        def request(self, method, url, *, headers):
            require(method == "GET" and url == sprint.CART)
            nonce = headers["X-OfferWatch-Check"]
            require(len(nonce) == 32 and nonce not in challenges)
            challenges.add(nonce)
            self.nonce = nonce
            super().request(method, url, headers=headers | {"X-OW-Lab": secret})

        def getresponse(self):
            nonlocal previous
            result = super().getresponse()
            echo = result.getheader("X-OfferWatch-Rates")
            expected = echo == self.nonce
            require(expected == enabled)
            if substitute:
                require(previous and previous != self.nonce)
                result.headers.replace_header("X-OfferWatch-Rates", previous)
            previous = echo
            observations.append(
                {
                    "origin_echo": expected,
                    "old_echo_substituted": substitute,
                    "accepted": False,
                }
            )
            return result

    with patch.object(sprint.http.client, "HTTPSConnection", Local):
        for substitute in [False, True, False] if enabled else [False]:
            try:
                raw, key = sprint.again(fetch, key)
            except ValueError:
                continue
            require(json.loads(raw)["totals"]["total_price"] == "100000")
            observations[-1]["accepted"] = True
    require(len(challenges) == len(observations))
    return observations


def grade(d):
    for part in (d, d["aging"], d["with_plugin"], d["without_plugin"]):
        require(part["orders"] == 0 and part["versions"] == d["versions"])
    rows = d["changes"]["rows"]
    require(tuple(r["step"] for r in rows) == STEPS and rows[-1]["age_ms"] < 120000)
    pairs = []
    price, fee = 97500, 0
    for row in rows:
        step = row["step"]
        if step in ("end", "sale"):
            price = 111000 if step == "end" else 97500
        if step in ("fee-on", "fee-off"):
            fee = 2200 if step == "fee-on" else 0
        expected = 0 if price >= row["minimum"] else row["cost"]
        old, new = row["get"], row["fresh"]
        require(len(old["requests"]) == 1 and len(new["requests"]) == 3)
        require(old["requests"][0]["code"] == 200)
        if step == "out":
            require(
                old["errors"]
                and old["display"] == 100000
                and old["values"] is new["values"] is None
            )
            require(new["requests"][-1]["code"] == 400)
            continue
        require(new["values"] == [price, expected, fee, price + expected + fee])
        require(
            old["values"]
            == [price, old["values"][1], fee, price + fee + old["values"][1]]
        )
        pairs.append((old["values"][-1], new["values"][-1]))
        if step == "invalidate":
            require(row["changed"] and old["values"] == new["values"])
    changes = {
        "steps": len(rows),
        "comparable": len(pairs),
        "different": sum(a != b for a, b in pairs),
        "false_low": sum(a <= ITEM[-1] < b for a, b in pairs),
        "missed_low": sum(b <= ITEM[-1] < a for a, b in pairs),
    }
    for name in ("get", "fresh"):
        calls = [q for r in rows for q in r[name]["requests"]]
        changes[name] = {
            "requests": len(calls),
            "body_bytes": sum(q["bytes"] for q in calls),
        }
    ages = d["aging"]
    delays = []
    for t, r in zip(AGES, ages["readings"], strict=True):
        require(
            r["target_s"] == t
            and r["active_ms"] >= 1000 * t
            and r["idle_ms"] >= 1000 * t
        )
        require(r["fresh"]["values"][-1] == 101500)
        for kind in ("idle", "active"):
            if r[kind]["values"] != r["fresh"]["values"]:
                delays.append(r[kind + "_ms"])
    require(ages["reset"] and ages["after"]["values"][-1] == 101500)
    raced = []
    for race_row in d["races"]:
        require(race_row["invalidated"] and race_row["high"]["values"][-1] > 100000)
        require(race_row["reset"]["values"] == race_row["fresh"]["values"])
        if (
            race_row["public"]["values"] == race_row["get"]["values"]
            and race_row["get"]["values"][-1]
            <= 100000
            < race_row["fresh"]["values"][-1]
        ):
            raced.append(race_row["age_ms"][3] - race_row["age_ms"][1])
    return {
        "changes": changes,
        "stale_before_120s": sum(t < 120000 for t in delays),
        "stale_after_120s": sum(t >= 120000 for t in delays),
        "false_agreement_gaps_ms": raced,
        "with_plugin": guard_summary(d["with_plugin"]),
        "without_plugin": guard_summary(d["without_plugin"]),
    }


def guard_summary(data):
    rows = data["rows"]
    require(
        tuple((r["step"], r["kind"]) for r in rows) == GUARD_CASES
        and rows[-1]["age_ms"] < 120000
    )
    for row in rows:
        if row["http"].get("echo"):
            require(
                row["http"]["rates"] > 0
                and row["http"]["age_zero"]
                and row["http"]["no_store"]
            )
            require(
                row["get"]["values"] is not None
                and row["get"]["values"] == row["fresh"]["values"]
            )
    chosen = [r for r in rows if r["kind"] == "fresh"]
    fresh_calls = [q for r in chosen for q in r["fresh"]["requests"]]
    return {
        "new_checks": len(chosen),
        "get_body_bytes": sum(r["http"]["bytes"] for r in chosen),
        "fresh_requests": len(fresh_calls),
        "fresh_body_bytes": sum(q["bytes"] for q in fresh_calls),
        "stock_errors": sum(bool(r["get"]["errors"]) for r in chosen),
        "echoes": sum(r["http"]["echo"] for r in chosen),
        "policy_and_echo": sum(
            r["http"]["echo"] and r["fixed"] is not None for r in chosen
        ),
        "different": sum(r["get"]["values"] != r["fresh"]["values"] for r in chosen),
        "reused_checks_with_echo": sum(
            r["http"]["echo"] for r in rows if r["kind"] == "repeat"
        ),
        "client_accepted": [r["accepted"] for r in data["echo_test"]],
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--measure",
        action="store_true",
        help="Run four temporary Woo shops including a real 122 second wait.",
    )
    if parser.parse_args().measure:
        capture = mutations() | {
            "aging": aging(),
            "with_plugin": guard_trial(True),
            "without_plugin": guard_trial(False),
        }
        data = {"capture": capture, "summary": grade(capture)}
        REPORT.write_text(json.dumps(data, separators=(",", ":")) + "\n")
    else:
        data = json.loads(REPORT.read_bytes())
        require(data["summary"] == grade(data["capture"]))
    print(json.dumps(data["summary"], indent=2))


if __name__ == "__main__":
    main()
