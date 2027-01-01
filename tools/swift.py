"""Test-store trial. Explicitly authorize a two-write guest-cart batch once."""

import argparse
import http.client
import socket
import sys
import tempfile
from pathlib import Path

from tools import agenda as a
from tools import nativewatch as native
from tools import sprint
from tools.lead_reader import require

c, memory, n = a.c, a.memory, a.n
PROFILE = "offerwatch-batch-1"
ROUTES = ("/wc/store/v1/cart/update-customer", "/wc/store/v1/cart/add-item")


def begin(home, policy, schedule=False, moves=4):
    """Programmatic opt-in, separate from an existing Native grant."""
    result = native.begin(home, policy, schedule=schedule, moves=moves)
    with memory.exclusive(home) as fd:
        state = native.checked(home)
        require(state["reads"] == state["spent"] == 0)
        memory.save(home, fd, state | {"batch": PROFILE})
    return result


def checked(home):
    state = native.checked(home)
    require(state.get("batch") == PROFILE)
    return state


def notice(home, packet):
    with memory.exclusive(home):
        checked(home)
    return native.notice(home, packet)


def stop(home):
    with memory.exclusive(home):
        checked(home)
    return a.stop(home)


def request(key, product):
    address = {
        "country": "KR",
        "postcode": sprint.counter.POSTAL,
        "state": "",
        "city": "",
    }
    bodies = (
        {"shipping_address": address, "billing_address": address},
        {"id": product, "quantity": 1},
    )
    return {
        "validation": "require-all-validate",
        "requests": [
            {
                "method": "POST",
                "path": route,
                "headers": {"Cart-Token": sprint.token(key)},
                "body": body,
            }
            for route, body in zip(ROUTES, bodies, strict=True)
        ],
    }


def post(fetch, key, payload):
    headers = {
        "Cart-Token": sprint.token(key),
        "Accept": "application/json",
        "Content-Type": "application/json",
        "Cache-Control": "no-store, no-cache",
    }
    conn = http.client.HTTPSConnection(fetch.host, context=fetch.ssl, timeout=5)
    try:
        if fetch.lab:
            sock = socket.create_connection(("127.0.0.1", fetch.lab[0]), timeout=5)
            try:
                conn.sock = fetch.ssl.wrap_socket(sock, server_hostname=fetch.host)
            except (OSError, ValueError):
                sock.close()
                raise
        began = c.millis()
        conn.request("POST", c.API + "batch", c.compact(payload), headers)
        with conn.getresponse() as resp:
            require(
                resp.status == 207
                and resp.headers.get_content_type() == "application/json"
            )
            require(
                len(resp.headers.get_all("Content-Type", [])) == 1
                and resp.getheader("Age", "0") == "0"
            )
            raw = resp.read(memory.MAX + 1)
            require(0 < len(raw) <= memory.MAX)
            require(resp.headers.get_all("Content-Length", []) in ([], [str(len(raw))]))
            fetch.traffic.append([began, c.millis(), resp.status, len(raw)])
            return raw
    finally:
        conn.close()


def responses(raw):
    parts = memory.parse(raw)["responses"]
    require(type(parts) is list and len(parts) == 2)
    receipts = []
    for part, code in zip(parts, (200, 201), strict=True):
        require(
            type(part) is dict
            and type(part["status"]) is int
            and part["status"] == code
        )
        require(type(part["body"]) is dict and type(part["headers"]) is dict)
        (token,) = [v for k, v in part["headers"].items() if k.lower() == "cart-token"]
        receipts.append((c.compact(part["body"]), sprint.token(token)))
    return receipts, [part["status"] for part in parts]


def quote(fetch, p, active, send):
    active()
    raw, key = fetch(sprint.CART, None, None)
    empty = memory.parse(raw)
    for field in ("shipping_address", "billing_address"):
        sprint.location(empty[field], blank=True)
    require(empty["items"] == [] and empty["errors"] == [] and empty["coupons"] == [])
    require(type(empty["items_count"]) is int and empty["items_count"] == 0)
    payload = request(key, p["item"][0])
    active()
    started = c.millis()
    body = send(fetch, key, payload)
    active()
    receipts, codes = responses(body)
    # Validate actual responses in order using all original Native checks. No more writes.
    steps = iter(
        zip(
            [sprint.CART, *["/wp-json" + path for path in ROUTES]],
            [(raw, key), *receipts],
            strict=True,
        )
    )

    def read(path, previous, submitted):
        expected, receipt = next(steps)
        require(expected == path)
        return receipt

    values, proof, _ = a.quote(read, p, active)
    require(next(steps, None) is None)
    return values, proof, started, codes


# Keep the Native debit and validation order. The proof starts at the actual
# batch request, before either embedded response can be inspected.
def tick(home, factory=c.HTTPS, *, reader=native.launch.product, _send=post):
    with memory.exclusive(home / "flight"):
        with memory.exclusive(home) as fd:
            s = checked(home)
            p = s["policy"]
            start = c.millis()
            require(s["created"] <= s["clock"] <= start)
            result = {
                "alerts": [],
                "hide": [],
                "public": [],
                "private": [],
                "at": start,
            }

            def reply(name):
                return result | {
                    "state": name,
                    "reads": s["reads"],
                    "spent": s["spent"],
                    "next": s["next"],
                }

            if start + a.MINIMUM > p["until"] * 1000:
                s["next"] = None
                memory.save(home, fd, s)
                return reply("expired")
            a.rules(p, start)
            if s["next"] is None or s["sent"]:
                return reply("done")
            if start < s["next"]:
                return reply("wait")
            require(s["reads"] < p["reads"])
            s["reads"] += 1
            s["scanned"] = start
            s["clock"] = start
            s["next"] = a.plan(p, start, s["reads"], None)
            memory.save(home, fd, s)

        def check():
            current = checked(home)
            now = c.millis()
            require(current == s and s["clock"] <= now < p["until"] * 1000)
            return now

        def active():
            with memory.exclusive(home):
                check()

        source = factory(p["origin"])
        active()
        page = reader(source, p)
        result.update(public=source.traffic, page=page)
        with memory.exclusive(home) as fd:
            stamp = check()
            s["clock"] = stamp
            s["next"] = a.plan(p, start, s["reads"], page["check_at"])

            def persist(name):
                memory.save(home, fd, s)
                return reply(name)

            if not page["sale"]:
                s["regular"] = True
                return persist("planned" if page["check_at"] else "regular")
            if not s["regular"]:
                return persist("existing")
            if page["unit"] + p["shipping"] > p["item"][2]:
                return persist("above")
            if s["spent"] >= p["budget"] or stamp + a.MINIMUM > p["until"] * 1000:
                s["next"] = None
                return persist("limit")
            if stamp < s["last"] + p["interval"] * 1000:
                return persist("cooldown")
            s["spent"] += 1
            s["last"] = stamp
            if s["spent"] == p["budget"]:
                s["next"] = None
            elif s["next"] is not None:
                # Public response latency varies. Preserve the next cart opportunity.
                due = max(s["next"], stamp + p["interval"] * 1000)
                s["next"] = due if due + a.MINIMUM <= p["until"] * 1000 else None
            memory.save(home, fd, s)

        cart = factory(p["origin"])
        values, proof, began, codes = quote(cart, p, active, _send)
        with memory.exclusive(home) as fd:
            stamp = check()
            result.update(
                private=cart.traffic,
                subcodes=codes,
                values=values,
                checked=stamp,
                proof=proof,
            )
            s["clock"] = stamp
            if not proof:
                return persist("unconfirmed")
            a.valid(proof, p, began, stamp)
            if (
                proof["start"] * 1000 <= s["created"] + n.SKEW
                or values[0] != page["unit"]
                or proof["unit"] != page["unit"]
                or values[-1] > p["item"][2]
            ):
                return persist("changed")
            expires = min(
                p["until"] * 1000,
                proof["end"] * 1000 - n.SKEW,
                proof["read"] * 1000 + n.AGE,
            )
            if stamp + a.MINIMUM > expires:
                return persist("short")
            s["sent"] = True
            s["next"] = None
            result["alerts"] = [
                {
                    "number": 1,
                    "total": values[-1],
                    "sku": p["item"][1],
                    "checked": stamp,
                    "expires": expires,
                    "hide_by": min(stamp + n.k.DISPLAY, expires - n.k.GUARD),
                }
            ]
            return persist("checked")


def example_batch(start, read):
    """Two synthetic Woo responses, used only by the offline example."""
    address = {"country": "KR", "postcode": "04524"}
    empty = {
        "billing_address": address,
        "shipping_address": address,
        "items": [],
        "items_count": 0,
        "coupons": [],
        "errors": [],
    }
    money = {"currency_code": "KRW", "currency_minor_unit": 0}
    zero = {
        f"total_{k}": "0"
        for k in (
            "fees",
            "fees_tax",
            "tax",
            "discount",
            "items_tax",
            "shipping_tax",
            "discount_tax",
        )
    }
    item = {
        "id": 11,
        "sku": "LEAD-B",
        "quantity": 1,
        "type": "simple",
        "variation": [],
        "backorders_allowed": False,
        "item_data": [],
        "show_backorder_badge": False,
        "low_stock_remaining": None,
        "quantity_limits": {"minimum": 1, "maximum": 3, "multiple_of": 1},
        "prices": money | {"price": "97500"},
        "totals": money | {"line_total": "97500"},
        "extensions": {
            a.FIELD: {
                "product": 11,
                "sku": "LEAD-B",
                "unit": 97500,
                "start": start,
                "end": start + 30,
                "read": read,
            }
        },
    }
    rate = money | {
        "taxes": "0",
        "selected": True,
        "price": "2500",
        "method_id": "flat_rate",
    }
    cart = empty | {
        "items_count": 1,
        "items": [item],
        "fees": [],
        "needs_shipping": True,
        "has_calculated_shipping": True,
        "totals": money
        | zero
        | {"total_items": "97500", "total_shipping": "2500", "total_price": "100000"},
        "shipping_rates": [{"destination": address, "shipping_rates": [rate]}],
    }
    return {
        "responses": [
            {"status": code, "headers": {"Cart-Token": "example"}, "body": value}
            for code, value in ((200, empty), (201, cart))
        ]
    }


def demo():
    import time

    from tools.agenda_demo import offer, policy

    start = c.millis() // 1000 + 2
    p = policy() | {"reads": 2, "cadence": 40, "until": start + 3600}

    class Offline:
        def __init__(self, origin):
            require(origin == c.LAB)
            self.traffic = []

        def __call__(self, path, token=None, payload=None):
            require(token is None and payload is None)
            stamp = c.millis()
            if path == sprint.CART:
                blank = {"country": "KR", "postcode": ""}
                data = {
                    "billing_address": blank,
                    "shipping_address": blank,
                    "items": [],
                    "items_count": 0,
                    "coupons": [],
                    "errors": [],
                }
                token = "example"
            else:
                require(path == c.API + "products/11")
                data = offer(stamp // 1000, start, start + 30) | {"extensions": []}
            raw = c.compact(data)
            self.traffic.append([stamp, stamp, 200, len(raw)])
            return raw, token

    def send(fetch, token, body):
        require(token == "example" and body == request(token, 11))
        stamp = c.millis()
        raw = c.compact(example_batch(start, stamp // 1000))
        fetch.traffic.append([stamp, stamp, 207, len(raw)])
        return raw

    with tempfile.TemporaryDirectory() as tmp:
        home = Path(tmp).resolve() / "demo"
        begin(home, p)
        first = tick(home, Offline, _send=send)
        require(first["state"] == "regular")
        time.sleep(max(0, start - c.millis() / 1000 + 0.02))
        event = {
            "origin": c.LAB,
            "product": 11,
            "sku": "LEAD-B",
            "modified": start,
            "kind": "active",
            "unit": 97500,
            "start": start,
            "end": start + 30,
        }
        moved = notice(home, event)
        final = tick(home, Offline, _send=send)
        require(final["state"] == "checked")
        again = tick(home, Offline, _send=send)
        stop(home)
        return {
            "simulation": True,
            "steps": [r["state"] for r in (first, moved, final, again)],
            "private": [r[2] for r in final["private"]],
            "subcodes": final["subcodes"],
            "total": final["alerts"][0]["total"],
            "sent": 0,
        }


def main():
    cli = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    sub = cli.add_subparsers(dest="action", required=True)
    sub.add_parser("demo")
    for name in ("begin", "notice", "pending", "tick", "stop"):
        cmd = sub.add_parser(name, allow_abbrev=False)
        cmd.add_argument("folder", type=Path)
        if name == "begin":
            for flag in ("--guest-cart", "--recheck", "--updates", "--batch"):
                cmd.add_argument(flag, action="store_true", required=True)
            cmd.add_argument("--moves", type=int, required=True)
            cmd.add_argument("--schedule", action="store_true")
        if name == "tick":
            cmd.add_argument(
                "--lab", nargs=4, metavar=("PUBLIC", "CA", "PRIVATE", "CERT")
            )
    args = cli.parse_args()
    try:
        if args.action == "demo":
            result = demo()
        else:
            home = args.folder.absolute()
            if args.action in ("begin", "notice"):
                raw = sys.stdin.buffer.read(8193)
                require(len(raw) <= 8192)
                packet = memory.parse(raw)
                result = (
                    begin(home, packet, args.schedule, args.moves)
                    if args.action == "begin"
                    else notice(home, packet)
                )
            elif args.action == "stop":
                result = stop(home)
            elif args.action == "pending":
                with memory.exclusive(home):
                    checked(home)
                result = {"next": a.pending(home)}
            elif args.lab:
                with memory.exclusive(home):
                    require(checked(home)["policy"]["origin"] == c.LAB)
                net = iter((int(args.lab[i]), args.lab[i + 1]) for i in (0, 2))
                result = tick(home, lambda origin: c.HTTPS(origin, next(net)))
            else:
                result = native.brief(tick(home))
        print(c.compact(result).decode())
    except (
        OSError,
        ValueError,
        KeyError,
        TypeError,
        IndexError,
        AttributeError,
        RecursionError,
        OverflowError,
        http.client.HTTPException,
    ):
        cli.exit(
            2, "No verified result. A partial cart may exist. Do not retry the batch.\n"
        )


if __name__ == "__main__":
    main()
