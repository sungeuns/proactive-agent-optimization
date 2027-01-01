"""Opt in locally to one newly opened sale. No guest requests until a candidate qualifies."""

import argparse
import html
import http.client
import re
import sys
from pathlib import Path

from tools import cutoff as k
from tools.bell import c, integer, memory, require

VERSION = "offerwatch-next-1"
KEYS = {"product", "sku", "unit", "instance", "regular_at", "end", "read"}
DATA = re.compile(r'<data hidden class="offerwatch-next" value="([^"<>]+)"></data>')
SKEW = 1000
MINIMUM = 3000 + k.GUARD
AGE = 30000


def policy(p, stamp):
    require(
        type(p) is dict
        and set(p) == {"origin", "item", "until", "shipping", "interval", "budget"}
    )
    memory.check_grant(
        {"origin": p["origin"], "watch": [p["item"]], "until": p["until"]},
        stamp // 1000,
    )
    require(
        integer(p["shipping"], 0) and integer(p["interval"]) and p["interval"] <= 86400
    )
    require(integer(p["budget"]) and p["budget"] <= 100)
    require(stamp < p["until"] * 1000 <= stamp + 30 * 86400000)


def begin(folder, p):
    now = c.millis()
    policy(p, now)
    folder.mkdir(mode=0o700)
    with memory.exclusive(folder) as fd:
        (folder / "flight").mkdir(mode=0o700)
        memory.save(
            folder,
            fd,
            {
                "format": VERSION,
                "policy": p,
                "created": now,
                "clock": now,
                "last": 0,
                "spent": 0,
                "seen": 0,
                "observed": None,
                "tried": 0,
                "sent": None,
                "void": [],
            },
        )
    return {"state": "armed", "created": now, "until": p["until"]}


def current(folder):
    state = memory.current(folder)
    require(state.get("format") == VERSION)
    return state


def stop(folder):
    with memory.exclusive(folder) as fd:
        current(folder)
        memory.save(folder, fd, {"stopped": True})
    return {"state": "stopped", "alerts": [], "hide": [1]}


def verify(row, p, now):
    require(type(row) is dict and set(row) == KEYS)
    require(all(integer(row[f]) for f in KEYS - {"sku", "instance"}))
    require([row["product"], row["sku"]] == p["item"][:2])
    require(type(row["instance"]) is str and k.UUID.fullmatch(row["instance"]))
    require(row["regular_at"] <= row["read"] < row["end"] and row["read"] * 1000 <= now)
    return row


def unpack(packet, p, now):
    require(packet["origin"] == p["origin"])
    if set(packet) == {"origin", "html"}:
        raw = packet["html"]
        require(
            type(raw) is str
            and len(raw.encode()) <= 8192
            and raw.count("offerwatch-next") == 1
        )
        amount = (
            r'<span class="woocommerce-Price-amount amount"><bdi>([0-9,]+)'
            r'<span class="woocommerce-Price-currencySymbol" translate="no" dir="auto">'
            r"&#8361;</span></bdi></span>"
        )
        reader = (
            r'<span class="screen-reader-text">[^0-9<>]*([0-9,]+)&#8361;[. ]*</span>'
        )
        match = re.fullmatch(
            r'<p class="price"><del aria-hidden="true">'
            + amount
            + r"</del> "
            + reader
            + r'<ins aria-hidden="true">'
            + amount
            + r"</ins>"
            + reader
            + DATA.pattern
            + r"</p>\n?",
            raw,
        )
        require(match)
        was, was_alt, value, alt, text = match.groups()
        require(was == was_alt and value == alt)
        row = memory.parse(html.unescape(text).encode())
        require(value == f"{row['unit']:,}")
    else:
        require(set(packet) == {"origin", "offer"})
        row = packet["offer"]
    return verify(row, p, now)


def recent(row, now):
    return row["read"] * 1000 + AGE > now


def cancel(folder, msg):
    with memory.exclusive(folder) as fd:
        s = current(folder)
        p = s["policy"]
        now = c.millis()
        ref = msg["cancel"]
        require(
            set(msg) == {"origin", "cancel", "product", "read"}
            and msg["origin"] == p["origin"]
        )
        require(integer(msg["product"]) and msg["product"] == p["item"][0])
        require(type(ref) is str and k.UUID.fullmatch(ref))
        require(
            integer(msg["read"])
            and s["clock"] <= now
            and msg["read"] * 1000 <= now
            and recent(msg, now)
        )
        if ref not in s["void"]:
            s["void"].append(ref)
            require(len(s["void"]) <= 256)
        s["clock"] = now
        memory.save(folder, fd, s)
        return {
            "state": "cancel",
            "alerts": [],
            "hide": [1] if s["sent"] == ref else [],
        }


def quote(fetch, p, active):
    final = None

    def collect(path, prev, payload):
        nonlocal final
        start = c.millis()
        raw, key = fetch(path, prev, payload)
        if path.endswith("/add-item"):
            data = memory.parse(raw)
            final = (start, data["items"][0]["extensions"].get("offerwatch-next"))
        return raw, key

    values, _ = k.s.quote(collect, None, p, active)
    return values, final


def bound(now, p, row):
    return min(
        p["until"] * 1000, now + AGE, row["read"] * 1000 + AGE, row["end"] * 1000 - SKEW
    )


def same(a, b):
    return all(a[field] == b[field] for field in KEYS - {"read"})


def hear(folder, packet, factory=c.HTTPS):
    if "cancel" in packet:
        return cancel(folder, packet)
    with memory.exclusive(folder / "flight"):
        with memory.exclusive(folder) as fd:
            s = current(folder)
            p = s["policy"]
            now = c.millis()
            policy(p, now)
            require(s["created"] <= s["clock"] <= now)
            msg = unpack(packet, p, now)
            ref = msg["instance"]
            log = {
                "at": now,
                "spent": s["spent"],
                "alerts": [],
                "hide": [],
                "traffic": [],
            }
            expiry = bound(now, p, msg)
            s["clock"] = now

            def finish(reason):
                memory.save(folder, fd, s)
                return log | {"state": reason}

            if ref in s["void"] or not recent(msg, now) or msg["read"] < s["seen"]:
                return finish("old")
            previous = s["observed"]
            if s["sent"]:
                if previous and (
                    ref != s["sent"]
                    or msg["unit"] != previous["unit"]
                    or msg["end"] < previous["end"]
                ):
                    log["hide"] = [1]
                return finish("done")
            if msg["read"] == s["seen"] and previous != msg:
                return finish("conflict")
            s["seen"] = msg["read"]
            s["observed"] = msg
            if msg["regular_at"] * 1000 <= s["created"] + SKEW:
                return finish("existing")
            if now + MINIMUM > expiry:
                return finish("short")
            if msg["unit"] + p["shipping"] > p["item"][2]:
                return finish("above")
            if s["spent"] >= p["budget"]:
                return finish("spent")
            if msg["read"] <= s["tried"]:
                return finish("duplicate")
            if now < s["last"] + p["interval"] * 1000:
                return finish("wait")
            s["spent"] += 1
            s["last"] = now
            s["tried"] = msg["read"]
            log["spent"] = s["spent"]
            memory.save(folder, fd, s)

        def check(state):
            require(
                state["policy"] == p
                and state["created"] == s["created"]
                and state["spent"] == s["spent"]
            )
            require(not state["sent"] and ref not in state["void"])
            require(state["clock"] <= c.millis() < expiry)

        def active():
            with memory.exclusive(folder):
                check(current(folder))

        fetch = factory(p["origin"])
        values, (began, proof) = quote(fetch, p, active)
        with memory.exclusive(folder) as fd:
            state = current(folder)
            check(state)
            stamp = c.millis()
            log.update(traffic=fetch.traffic, values=values, checked=stamp)
            state["clock"] = stamp
            memory.save(folder, fd, state)
            if not proof:
                return log | {"state": "unconfirmed"}
            verify(proof, p, stamp)
            log["proof"] = proof
            if (
                not same(proof, msg)
                or proof["read"] < max(msg["read"], began // 1000)
                or values[0] != msg["unit"]
                or values[-1] > p["item"][2]
            ):
                return log | {"state": "changed"}
            if stamp + MINIMUM > expiry:
                return log | {"state": "short"}
            state["sent"] = ref
            state["clock"] = stamp
            memory.save(folder, fd, state)
            alert = {
                "number": 1,
                "total": values[-1],
                "sku": p["item"][1],
                "checked": stamp,
                "expires": expiry,
                "hide_by": min(stamp + k.DISPLAY, expiry - k.GUARD),
            }
            return log | {"state": "checked", "alerts": [alert]}


def sample(origin, product, sku, fetch):
    """The collector knows one public product and never opens a cart."""
    now = c.millis()
    p = {
        "origin": origin,
        "item": [product, sku, 1],
        "until": now // 1000 + 60,
        "shipping": 0,
        "budget": 1,
        "interval": 1,
    }
    policy(p, now)
    raw, _ = fetch(origin)(c.API + "products/" + str(product))
    page = memory.parse(raw)
    require(integer(page["id"]) and page["id"] == product and page["sku"] == sku)
    row = page["extensions"].get("offerwatch-next")
    if not row:
        return None
    verify(row, p, c.millis())
    require(
        page["on_sale"] is True
        and page["prices"]["currency_code"] == "KRW"
        and page["prices"]["currency_minor_unit"] == 0
        and page["prices"]["price"] == str(row["unit"])
    )
    require(now // 1000 <= row["read"] and recent(row, c.millis()))
    return {"origin": origin, "offer": row}


def main():
    cli = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    sub = cli.add_subparsers(dest="action", required=True)
    for name in ("begin", "hear", "stop"):
        action = sub.add_parser(name, allow_abbrev=False)
        action.add_argument("folder", type=Path)
        if name == "begin":
            action.add_argument("--guest-cart", action="store_true", required=True)
            action.add_argument("--new-sale", action="store_true", required=True)
        if name == "hear":
            action.add_argument("--lab", nargs=2, metavar=("PORT", "CA"))
    pull = sub.add_parser("sample", allow_abbrev=False)
    pull.add_argument("origin")
    pull.add_argument("product", type=int)
    pull.add_argument("sku")
    sub.add_parser("demo")
    args = cli.parse_args()
    try:
        if args.action == "demo":
            from tools.next_demo import demo

            result = demo()
        elif args.action == "sample":
            result = sample(args.origin, args.product, args.sku, c.HTTPS)
            if result is None:
                return
        elif args.action == "stop":
            result = stop(args.folder.absolute())
        else:
            raw = sys.stdin.buffer.read(16385)
            require(len(raw) <= 16384)
            packet = memory.parse(raw)
            folder = args.folder.absolute()
            if args.action == "begin":
                result = begin(folder, packet)
            else:
                lab = (int(args.lab[0]), args.lab[1]) if args.lab else None
                if lab:
                    require(current(folder)["policy"]["origin"] == c.LAB)
                result = hear(folder, packet, lambda origin: c.HTTPS(origin, lab))
                if not lab:
                    result = {key: result[key] for key in ("state", "alerts", "hide")}
        print(c.compact(result).decode())
    except (
        ValueError,
        KeyError,
        IndexError,
        OSError,
        TypeError,
        AttributeError,
        OverflowError,
        RecursionError,
        http.client.HTTPException,
    ):
        cli.exit(2, "No verified decision. Check local permission, clocks and data.\n")
