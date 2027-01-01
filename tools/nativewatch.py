"""Local WooCommerce event adapter. A verified update can move one read, never issue an alert."""

import argparse
import base64
import hmac
import http.client
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

from tools import agenda as a
from tools import launch_agent as launch
from tools.lead_reader import identities, integer, require

c = a.c
mem = a.memory
HORIZON = 30 * 86400
PROFILE = "offerwatch-native-1"
FIELDS = {"origin", "product", "sku", "modified", "kind", "start", "end", "unit"}
SUMMARY = ("state", "next", "reads", "spent", "alerts")


def gmt(v):
    require(
        type(v) is str
        and re.fullmatch(r"20[0-9]{2}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}", v)
    )
    return int(datetime.fromisoformat(v).replace(tzinfo=timezone.utc).timestamp())


def receive(
    raw, *, signature, source, topic, key, origin, product, sku, now, disclose=False
):
    """Merchant side only. Use a dedicated per-store secret outside the request.
    Keep all private fields inside the store. Disclose a future time only with merchant opt-in.
    """
    require(
        type(raw) is bytes
        and 0 < len(raw) <= mem.MAX
        and type(key) is bytes
        and 32 <= len(key) <= 256
    )
    require(type(origin) is str and re.fullmatch(r"https://[a-z0-9.-]+", origin))
    require(
        source == origin + "/" and topic == "product.updated" and type(disclose) is bool
    )
    require(type(signature) is str and signature.isascii() and len(signature) == 44)
    expected = base64.b64encode(hmac.digest(key, raw, "sha256")).decode()
    require(hmac.compare_digest(signature, expected))
    data = mem.parse(raw)
    identities([[product, sku]], 2)
    require(integer(data["id"]) and data["id"] == product and data["sku"] == sku)
    require(
        data["status"] == "publish"
        and data["type"] == "simple"
        and data["catalog_visibility"] == "visible"
        and data.get("password", "") == ""
    )
    require(
        type(data["permalink"]) is str
        and data["permalink"].startswith(origin + "/")
        and data["purchasable"] is True
        and data["stock_status"] == "instock"
    )
    require(
        data.get("backorders_allowed") is False and data.get("backordered") is False
    )
    modified = gmt(data["date_modified_gmt"])
    require(0 <= now - modified * 1000 < 60000)
    result = {
        "origin": origin,
        "product": product,
        "sku": sku,
        "modified": modified,
        "kind": "regular",
        "start": None,
        "end": None,
        "unit": None,
    }
    price = c.money(data["price"])
    regular = c.money(data["regular_price"])
    require(type(data["on_sale"]) is bool and price > 0)
    if not data["sale_price"] and not data["on_sale"]:
        require(data["sale_price"] == "" and price == regular)
        return result
    unit = c.money(data["sale_price"])
    require(0 < unit < regular)
    start = gmt(data["date_on_sale_from_gmt"])
    end = gmt(data["date_on_sale_to_gmt"])
    require(start < end and end - start <= HORIZON)
    if data["on_sale"]:
        require(price == unit and start * 1000 <= now < end * 1000)
        result.update(kind="active", unit=unit, start=start, end=end)
    elif (
        disclose
        and price == regular
        and now < start * 1000
        and start <= modified + HORIZON
    ):
        result.update(kind="future", start=start)
    else:
        require(price == regular)
    return result


def begin(folder, policy, *, schedule=False, moves=4, fixture=False):
    now = c.millis()
    a.rules(policy, now)
    require(policy["reads"] == 2 and policy["budget"] == 1)
    require(
        type(schedule) is bool
        and type(fixture) is bool
        and integer(moves)
        and moves <= 64
    )
    require(now + policy["cadence"] * 1000 + a.MINIMUM <= policy["until"] * 1000)
    out = a.begin(folder, policy)
    with mem.exclusive(folder) as fd:
        s = a.state(folder)
        require(s["reads"] == 0)
        s["native"] = {
            "format": PROFILE,
            "fixture": fixture,
            "schedule": schedule,
            "used": 0,
            "limit": moves,
            "modified": 0,
            "last": None,
        }
        mem.save(folder, fd, s)
    return out


def checked(home, fixture=False):
    s = a.state(home)
    require(s["native"]["format"] == PROFILE and s["native"]["fixture"] is fixture)
    return s


def validate(event, p, now):
    require(
        type(event) is dict and set(event) == FIELDS and event["origin"] == p["origin"]
    )
    require(
        integer(event["product"]) and [event["product"], event["sku"]] == p["item"][:2]
    )
    stamp = event["modified"]
    require(integer(stamp) and 0 <= now - stamp * 1000 < 60000)
    start, end, unit = event["start"], event["end"], event["unit"]
    if event["kind"] == "regular":
        require(start is None and end is None and unit is None)
    elif event["kind"] == "future":
        require(
            integer(start)
            and stamp < start <= stamp + HORIZON
            and end is None
            and unit is None
        )
    else:
        require(
            event["kind"] == "active"
            and integer(start)
            and integer(end)
            and integer(unit)
        )
        require(start * 1000 <= now < end * 1000 and end - start <= HORIZON)


def notice(home, event, *, fixture=False):
    """Trusted local host only. Never submit the merchant's raw webhook to a watch."""
    with mem.exclusive(home / "flight"), mem.exclusive(home) as fd:
        s = checked(home, fixture)
        p = s["policy"]
        cfg = s["native"]
        now = c.millis()
        require(s["created"] <= s["clock"] <= now)
        validate(event, p, now)

        def reply(label):
            return {
                "state": label,
                "next": s["next"],
                "reads": s["reads"],
                "spent": s["spent"],
                "alerts": [],
            }

        if (
            s["sent"]
            or s["spent"]
            or not s["regular"]
            or s["reads"] != 1
            or s["next"] is None
        ):
            return reply("unchanged")
        if event["kind"] == "future" and not cfg["schedule"]:
            return reply("unchanged")
        stamp = event["modified"]
        if (
            stamp * 1000 <= s["scanned"]
            or stamp < cfg["modified"]
            or cfg["used"] >= cfg["limit"]
        ):
            return reply("unchanged")
        if now + a.MINIMUM > p["until"] * 1000:
            return reply("unchanged")
        # Second granularity cannot order two different edits in the same second.
        if stamp == cfg["modified"]:
            return reply("unchanged" if cfg["last"] == event else "ambiguous")
        due = a.plan(p, s["scanned"], 1, None)
        if (
            event["kind"] == "active"
            and event["unit"] + p["shipping"] <= p["item"][2]
            and event["start"] * 1000 > s["created"] + a.n.SKEW
        ):
            candidate = max(now, s["scanned"] + p["interval"] * 1000)
            if candidate + a.MINIMUM <= event["end"] * 1000 - a.n.SKEW:
                due = candidate
        elif event["kind"] == "future" and cfg["schedule"]:
            due = a.plan(p, s["scanned"], 1, event["start"])
        if due is None or due + a.MINIMUM > p["until"] * 1000:
            return reply("unchanged")
        moved = due != s["next"]
        cfg.update(modified=stamp, last=event, used=cfg["used"] + int(moved))
        s.update(next=due, clock=now)
        mem.save(home, fd, s)
        return reply("moved" if moved else "unchanged")


def tick(home, factory=c.HTTPS, *, fixture=False, reader=launch.product):
    with mem.exclusive(home):
        checked(home, fixture)
    return a.tick(home, factory, reader=reader)


def brief(row):
    return {k: row[k] for k in SUMMARY}


def main():
    cli = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    sub = cli.add_subparsers(dest="action", required=True)
    sub.add_parser("demo")
    for action in ("begin", "notice", "tick", "pending", "stop", "fixture"):
        p = sub.add_parser(action, allow_abbrev=False)
        p.add_argument("folder", type=Path)
        if action == "fixture":
            p.add_argument("step", choices=("begin", "notice", "tick", "stop"))
        if action == "begin":
            for option in ("--guest-cart", "--recheck", "--updates"):
                p.add_argument(option, action="store_true", required=True)
            p.add_argument("--schedule", action="store_true")
            p.add_argument("--moves", type=int, required=True)
        if action == "tick":
            p.add_argument(
                "--lab", nargs=4, metavar=("PUBLIC", "CA", "PRIVATE", "CERT")
            )
    args = cli.parse_args()
    try:
        if args.action == "demo":
            from tools.nativewatch_demo import demo

            result = demo()
        else:
            home = args.folder.absolute()
            if args.action == "fixture":
                from tools.nativewatch_demo import fixture

                result = fixture(home, args.step)
            elif args.action in ("begin", "notice"):
                raw = sys.stdin.buffer.read(8193)
                require(len(raw) <= 8192)
                packet = mem.parse(raw)
                result = (
                    begin(home, packet, schedule=args.schedule, moves=args.moves)
                    if args.action == "begin"
                    else notice(home, packet)
                )
            else:
                with mem.exclusive(home):
                    s = checked(home)
                if args.action == "stop":
                    result = a.stop(home)
                elif args.action == "pending":
                    result = {"next": a.pending(home)}
                elif args.lab:
                    require(s["policy"]["origin"] == c.LAB)
                    net = iter((int(args.lab[i]), args.lab[i + 1]) for i in (0, 2))
                    result = tick(home, lambda o: c.HTTPS(o, next(net)))
                else:
                    result = brief(tick(home))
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
            2, "No verified result. Check the local permission and approved update.\n"
        )


if __name__ == "__main__":
    main()
