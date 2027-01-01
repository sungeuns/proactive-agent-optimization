"""Opt in to a scheduled discount. A seller may suggest a recheck, never an alert."""

import argparse
import http.client
import sys
import time
from pathlib import Path

from tools import next_sale as n
from tools.bell import c, integer, memory, require

FORMAT = "offerwatch-agenda-1"
FIELD = "offerwatch-agenda"
EXTRA = {"reads", "cadence"}
MINIMUM = n.MINIMUM + 250


def rules(p, stamp):
    require(type(p) is dict)
    n.policy({k: v for k, v in p.items() if k not in EXTRA}, stamp)
    require(integer(p["reads"], 2) and p["reads"] <= 256)
    require(integer(p["cadence"]) and p["interval"] <= p["cadence"] <= 30 * 86400)


def begin(home, p, *, activations=False):
    require(type(activations) is bool)
    stamp = c.millis()
    rules(p, stamp)
    home.mkdir(mode=0o700)
    with memory.exclusive(home) as fd:
        (home / "flight").mkdir(mode=0o700)
        memory.save(
            home,
            fd,
            {
                "format": FORMAT,
                "policy": p,
                "created": stamp,
                "clock": stamp,
                "next": stamp,
                "reads": 0,
                "spent": 0,
                "last": 0,
                "activations": activations,
                "signal": 0,
                "scanned": 0,
                "regular": False,
                "sent": False,
            },
        )
    return {"state": "armed", "next": stamp}


def state(home):
    s = memory.current(home)
    require(s.get("format") == FORMAT)
    return s


def stop(home):
    with memory.exclusive(home) as fd:
        state(home)
        memory.save(home, fd, {"stopped": True})
    return {"state": "stopped", "alerts": [], "hide": [1]}


def wake(home, notice):
    """An authenticated host may move one remaining read earlier, never add a read."""
    require(
        type(notice) is dict and set(notice) == {"origin", "product", "sku", "read"}
    )
    with memory.exclusive(home / "flight"), memory.exclusive(home) as fd:
        s = state(home)
        p = s["policy"]
        now = c.millis()
        rules(p, now)
        require(s["activations"] is True and s["created"] <= s["clock"] <= now)
        require(
            notice["origin"] == p["origin"]
            and integer(notice["product"])
            and [notice["product"], notice["sku"]] == p["item"][:2]
        )
        stamp = notice["read"]
        require(integer(stamp) and now - 10000 < stamp * 1000 <= now)
        before = s["next"]
        if (
            before is not None
            and not s["sent"]
            and s["regular"]
            and s["reads"] < p["reads"]
            and stamp > s["signal"]
            and stamp * 1000 > s["scanned"]
        ):
            earliest = max(
                now,
                stamp * 1000 + n.SKEW,
                max(s["scanned"], s["last"]) + p["interval"] * 1000,
            )
            s["next"] = min(earliest, before)
            s["signal"] = stamp
            s["clock"] = now
            memory.save(home, fd, s)
        return {
            "state": "earlier" if before != s["next"] else "unchanged",
            "next": s["next"],
        }


def plan(p, now, used, at):
    """Reserve the last read for a known opening. Keep earlier checks for changes."""
    end = p["until"] * 1000
    if used >= p["reads"]:
        return None
    target = now + p["cadence"] * 1000
    if at is not None:
        require(integer(at))
        # A cached hint has no power to authorize a price or accelerate a stale loop.
        wake = at * 1000 + n.SKEW
        if now < wake <= end - MINIMUM:
            target = wake if used + 1 == p["reads"] else min(wake, target)
    due = max(target, now + p["interval"] * 1000)
    return due if due <= end - MINIMUM else None


def public(fetch, p):
    product, sku, _ = p["item"]
    raw, _ = fetch(c.API + "products/" + str(product))
    page = memory.parse(raw)
    require(integer(page["id"]) and [page["id"], page["sku"]] == [product, sku])
    prices = page["prices"]
    require(
        prices["currency_code"] == "KRW"
        and integer(prices["currency_minor_unit"], 0)
        and prices["currency_minor_unit"] == 0
    )
    price = c.money(prices["price"])
    normal = c.money(prices["regular_price"])
    sale = page["on_sale"]
    require(type(sale) is bool and integer(price) and integer(normal))
    require(
        price < normal and price == c.money(prices["sale_price"])
        if sale
        else price == normal
    )
    hint = page["extensions"].get(FIELD)
    if hint in (None, [], {}):
        at = None
    else:
        require(
            type(hint) is dict
            and set(hint) == {"check_at"}
            and integer(hint["check_at"])
            and not sale
        )
        at = hint["check_at"]
    return {"sale": sale, "unit": price, "check_at": at}


def quote(fetch, p, active):
    proof = None
    start = None

    def collect(path, previous, payload):
        nonlocal proof, start
        start = c.millis()
        raw, key = fetch(path, previous, payload)
        if path.endswith("/add-item"):
            item = memory.parse(raw)["items"][0]
            prices = item["prices"]
            require(
                prices["currency_code"] == "KRW"
                and integer(prices["currency_minor_unit"], 0)
                and prices["currency_minor_unit"] == 0
                and c.money(prices["price"]) == c.money(item["totals"]["line_total"])
            )
            proof = item["extensions"].get(FIELD)
        return raw, key

    values, _ = n.k.s.quote(collect, None, p, active)
    return values, proof, start


def valid(row, p, begin, stamp):
    require(
        type(row) is dict
        and set(row) == {"product", "sku", "unit", "start", "end", "read"}
    )
    require(all(integer(x) for k, x in row.items() if k != "sku"))
    require([row["product"], row["sku"]] == p["item"][:2])
    require(
        row["start"] <= row["read"] < row["end"]
        and begin // 1000 <= row["read"] <= stamp // 1000
    )


def pending(home):
    with memory.exclusive(home):
        s = state(home)
        now = c.millis()
        require(s["created"] <= s["clock"] <= now)
        if now + MINIMUM > s["policy"]["until"] * 1000:
            return None
        return s["next"]


def tick(home, factory=c.HTTPS, *, reader=public, planner=plan):
    with memory.exclusive(home / "flight"):
        with memory.exclusive(home) as fd:
            s = state(home)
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

            if start + MINIMUM > p["until"] * 1000:
                s["next"] = None
                memory.save(home, fd, s)
                return reply("expired")
            rules(p, start)
            if s["next"] is None or s["sent"]:
                return reply("done")
            if start < s["next"]:
                return reply("wait")
            require(s["reads"] < p["reads"])
            s["reads"] += 1
            s["scanned"] = start
            s["clock"] = start
            s["next"] = plan(p, start, s["reads"], None)
            memory.save(home, fd, s)

        def check():
            current = state(home)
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
            s["next"] = planner(p, start, s["reads"], page["check_at"])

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
            if s["spent"] >= p["budget"] or stamp + MINIMUM > p["until"] * 1000:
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
                s["next"] = due if due + MINIMUM <= p["until"] * 1000 else None
            memory.save(home, fd, s)

        cart = factory(p["origin"])
        values, proof, began = quote(cart, p, active)
        with memory.exclusive(home) as fd:
            checked = check()
            result.update(
                private=cart.traffic, values=values, checked=checked, proof=proof
            )
            s["clock"] = checked
            if not proof:
                return persist("unconfirmed")
            valid(proof, p, began, checked)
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
            if checked + MINIMUM > expires:
                return persist("short")
            s["sent"] = True
            s["next"] = None
            result["alerts"] = [
                {
                    "number": 1,
                    "total": values[-1],
                    "sku": p["item"][1],
                    "checked": checked,
                    "expires": expires,
                    "hide_by": min(checked + n.k.DISPLAY, expires - n.k.GUARD),
                }
            ]
            return persist("checked")


def run(home, factory=c.HTTPS):
    """A caller can restart this loop against the same private directory."""
    while True:
        due = pending(home)
        if due is None:
            return tick(home, factory)
        left = due - c.millis()
        if left > 0:
            time.sleep(min(left / 1000, 1.0))
            continue
        result = tick(home, factory)
        if result["alerts"] or result["next"] is None:
            return result


def main():
    cli = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    sub = cli.add_subparsers(dest="action", required=True)
    for name in ("begin", "tick", "run", "stop", "pending", "wake"):
        cmd = sub.add_parser(name, allow_abbrev=False)
        cmd.add_argument("folder", type=Path)
        if name == "begin":
            cmd.add_argument("--guest-cart", action="store_true", required=True)
            cmd.add_argument("--recheck", action="store_true", required=True)
            cmd.add_argument("--activations", action="store_true")
        if name == "tick":
            cmd.add_argument(
                "--lab", nargs=4, metavar=("PUBLIC", "CA", "PRIVATE", "CERT")
            )
    sub.add_parser("demo")
    args = cli.parse_args()
    try:
        if args.action == "demo":
            from tools.agenda_demo import demo

            result = demo()
        else:
            home = args.folder.absolute()
            if args.action == "begin":
                raw = sys.stdin.buffer.read(8193)
                require(len(raw) <= 8192)
                result = begin(home, memory.parse(raw), activations=args.activations)
            elif args.action == "wake":
                raw = sys.stdin.buffer.read(1025)
                require(len(raw) <= 1024)
                result = wake(home, memory.parse(raw))
            elif args.action == "pending":
                result = {"next": pending(home)}
            elif args.action == "stop":
                result = stop(home)
            elif args.action == "tick" and args.lab:
                require(state(home)["policy"]["origin"] == c.LAB)
                lab = iter([(int(args.lab[i]), args.lab[i + 1]) for i in (0, 2)])
                result = tick(home, lambda origin: c.HTTPS(origin, next(lab)))
            else:
                answer = (tick if args.action == "tick" else run)(home)
                result = {
                    k: answer[k]
                    for k in ("state", "reads", "spent", "alerts", "hide", "next")
                }
        print(c.compact(result).decode())
    except (
        ValueError,
        KeyError,
        TypeError,
        IndexError,
        AttributeError,
        RecursionError,
        OverflowError,
        OSError,
        http.client.HTTPException,
    ):
        cli.exit(
            2, "No confirmed alert. Check permission, time and the store response.\n"
        )
