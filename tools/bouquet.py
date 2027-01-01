"""One independently confirmed alert for a private list of acceptable substitutes."""

import argparse
import html
import http.client
import json
import re
import sys
import time
from itertools import pairwise
from pathlib import Path

from tools import next_sale as n
from tools.bell import c, integer, memory, require
from tools.cutoff_screen import Owner
from tools.lead_reader import distinct

sprint = n.k.s
FIELD = "offerwatch-next"
FORMAT = "offerwatch-bouquet-1"
DEFAULTS = ("api", "tag")
CONTROLS = ("html", "native", "remember", "end", "fresh", "sweep")
SUFFIX = re.compile(
    r'<data class="offerwatch-next" hidden value="([^<>"]{1,2048})"></data>\Z'
)
AMOUNT = (
    r'<span class="woocommerce-Price-amount amount">([0-9,]+)'
    r'<span class="woocommerce-Price-currencySymbol" dir="auto">&#8361;</span></span>'
)
READER = (
    r'<span class="screen-reader-text">[A-Za-z가-힣: ]*([0-9,]+)&#8361;[. ]*</span>'
)
SALE = re.compile(
    r'<del aria-hidden="true">'
    + AMOUNT
    + r"</del> "
    + READER
    + r'<ins aria-hidden="true">'
    + AMOUNT
    + r"</ins>"
    + READER
)


def validate(p, now):
    require(
        type(p) is dict
        and set(p) == {"origin", "watch", "until", "shipping", "times", "lead"}
    )
    memory.check_grant({k: p[k] for k in ("origin", "watch", "until")}, now // 1000)
    require(all("." not in sku for _, sku, _ in p["watch"]))
    times = p["times"]
    require(integer(p["shipping"], 0) and integer(p["lead"], 6) and p["lead"] <= 86400)
    require(
        type(times) is list
        and 1 <= len(times) <= 100
        and all(integer(t) for t in times)
    )
    require(all(b - a >= 5 for a, b in pairwise(times)))
    require(
        times[-1] + p["lead"] <= p["until"] and p["until"] * 1000 <= now + 30 * 86400000
    )


def path(p, mode, *, lab=False):
    # A sorted set exposes membership, but not the user's ordering or limits.
    ids = sorted(v[0] for v in p["watch"])
    fields = "id,sku,on_sale,prices"
    if mode == "tag" or lab:
        fields += ",price_html"
    if mode == "api" or lab:
        fields += ",extensions"
    return (
        c.API
        + "products?include="
        + ",".join(map(str, ids))
        + "&per_page="
        + str(len(ids))
        + "&_fields="
        + fields
    )


def markup(raw, use):
    require(type(raw) is str and len(raw.encode()) <= 8192)
    found = SUFFIX.search(raw)
    clean = raw[: found.start()] if found else raw
    message = memory.parse(html.unescape(found[1]).encode()) if found and use else None
    if match := SALE.fullmatch(clean):
        before, prior, amount, now = match.groups()
        require(
            before == prior
            and amount == now
            and int(before.replace(",", "")) > int(amount.replace(",", ""))
        )
        require(integer(int(before.replace(",", ""))))
        require(before == f"{int(before.replace(',', '')):,}")
    else:
        normal = re.fullmatch(AMOUNT, clean)
        require(normal and not found)
        amount = normal[1]
    price = int(amount.replace(",", ""))
    require(integer(price) and amount == f"{price:,}")
    return bool(match), price, message


def row(product, item, mode, began, done):
    message = None
    if mode in ("html", "remember", "sweep", "tag"):
        active, price, message = markup(product["price_html"], mode == "tag")
    else:
        values = product["prices"]
        require(
            values["currency_code"] == "KRW"
            and type(values["currency_minor_unit"]) is int
            and values["currency_minor_unit"] == 0
        )
        active = product["on_sale"]
        price = c.money(values["price"])
        require(type(active) is bool and integer(price))
        if active:
            require(
                price
                == c.money(values["sale_price"])
                < c.money(values["regular_price"])
            )
            if mode != "native":
                message = product["extensions"].get(FIELD)
    info = {"item": item[0], "sale": active, "unit": price, "offer": None}
    if message is None or message == []:
        return info
    m = n.verify(message, {"item": item}, done)
    require(
        active
        and price == m["unit"]
        and began // 1000 <= m["read"] <= done // 1000 < m["end"]
        and n.recent(m, done)
    )
    if mode == "end":
        m = {"end": m["end"]}
    elif mode == "fresh":
        m = {"regular_at": m["regular_at"]}
    info["offer"] = m
    return info


def collect(fetch, p, mode, *, lab=False):
    raw, _ = fetch(path(p, mode, lab=lab))
    began, done, status, size = fetch.traffic[-1]
    require(status == 200 and size == len(raw) <= c.LIMIT and 0 <= done - began < n.AGE)
    data = json.loads(raw.decode(), object_pairs_hook=distinct)
    # Missing higher-ranked rows must not silently change who wins.
    require(type(data) is list and len(data) == len(p["watch"]))
    by_id = {}
    for product in data:
        require(
            type(product) is dict
            and integer(product["id"])
            and product["id"] not in by_id
        )
        by_id[product["id"]] = product
    result = []
    for item in p["watch"]:
        require(item[0] in by_id and by_id[item[0]]["sku"] == item[1])
        result.append(row(by_id[item[0]], item, mode, began, done))
    return result


def qualifies(data, item, s, stamp):
    p = s["policy"]
    if (
        not data["sale"]
        or data["unit"] + p["shipping"] > item[2]
        or item[0] in s["existing"]
    ):
        return False
    m = data["offer"]
    if m is None:
        return s["mode"] in ("html", "native", "sweep", "remember")
    if "regular_at" in m and m["regular_at"] * 1000 <= s["created"] + n.SKEW:
        return False
    return "end" not in m or stamp + p["lead"] * 1000 <= m["end"] * 1000


def receipt(raw, p, began, done):
    entry = memory.parse(raw)["items"][0]
    unit = entry["prices"]
    require(
        unit["currency_code"] == "KRW"
        and type(unit["currency_minor_unit"]) is int
        and unit["currency_minor_unit"] == 0
    )
    sale = n.verify(entry["extensions"][FIELD], p, done)
    require(
        began // 1000 <= sale["read"] <= done // 1000
        and sale["unit"]
        == c.money(unit["price"])
        == c.money(entry["totals"]["line_total"])
    )
    return sale


def confirm(fetch, p, active):
    first = None

    def add(path, previous, payload):
        nonlocal first
        start = c.millis()
        raw, k = fetch(path, previous, payload)
        if path.endswith("/add-item"):
            first = receipt(raw, p, start, c.millis())
        return raw, k

    values, k = sprint.quote(add, None, p, active)
    if values[-1] > p["item"][2]:
        return values, first
    active()
    start = c.millis()
    raw, _ = sprint.again(fetch, k)
    final = receipt(raw, p, start, c.millis())
    require(first and first["read"] <= final["read"] and n.same(first, final))
    require(values == sprint.inspect_cart(raw, p))
    return values, final


def current(folder):
    s = memory.current(folder)
    require(s.get("format") == FORMAT)
    require(
        s["mode"] in DEFAULTS
        or (s["policy"]["origin"] == c.LAB and s["mode"] in CONTROLS)
    )
    require(integer(s["limit"]) and s["limit"] <= (3 if s["mode"] == "sweep" else 2))
    require(integer(s["index"], 0) and s["index"] <= len(s["policy"]["times"]))
    require(
        integer(s["spent"], 0)
        and s["spent"] <= s["limit"]
        and type(s["closed"]) is bool
    )
    require(not s["spent"] or s["closed"])
    return s


def stop(folder):
    with memory.exclusive(folder) as fd:
        current(folder)
        memory.save(folder, fd, {"stopped": True})
    return {"state": "stopped", "next": None, "hide": [1], "alerts": []}


def begin(folder, p, mode="api", *, second=False, baseline=None):
    stamp = c.millis()
    validate(p, stamp)
    require(type(second) is bool and stamp < p["times"][0] * 1000)
    require(
        mode in DEFAULTS or (p["origin"] == c.LAB and mode in CONTROLS and not second)
    )
    require((mode == "remember") == (baseline is not None))
    folder.mkdir(mode=0o700)
    with memory.exclusive(folder) as fd:
        (folder / "flight").mkdir(mode=0o700)
        s = {
            "format": FORMAT,
            "policy": p,
            "mode": mode,
            "created": stamp,
            "clock": stamp,
            "spent": 0,
            "index": 0,
            "limit": 3 if mode == "sweep" else 1 + int(second),
            "existing": [],
            "closed": bool(baseline),
        }
        memory.save(folder, fd, s)
    result = {"state": "armed", "created": stamp, "next": p["times"][0] * 1000}
    if baseline is not None:
        fetch = baseline(p["origin"])
        rows = collect(fetch, p, mode, lab=True)
        with memory.exclusive(folder) as fd:
            require(current(folder) == s)
            s.update(
                existing=[r["item"] for r in rows if r["sale"]],
                closed=False,
                clock=c.millis(),
            )
            memory.save(folder, fd, s)
        result.update(initial=rows, traffic=fetch.traffic)
    return result


def due(s):
    times = s["policy"]["times"]
    if not s["closed"] and s["index"] < len(times):
        return times[s["index"]] * 1000
    return None


def pending(folder):
    with memory.exclusive(folder):
        s = current(folder)
        stamp = c.millis()
        require(s["created"] <= s["clock"] <= stamp)
        return (
            due(s)
            if stamp + s["policy"]["lead"] * 1000 <= s["policy"]["until"] * 1000
            else None
        )


def tick(folder, factory=c.HTTPS, *, lab=False):
    with memory.exclusive(folder / "flight"):
        with memory.exclusive(folder) as fd:
            s = current(folder)
            stamp = c.millis()
            p = s["policy"]
            stop_at = p["until"] * 1000
            margin = p["lead"] * 1000
            require(s["created"] <= s["clock"] <= stamp)
            d = {"at": stamp, "alerts": [], "hide": [], "attempts": [], "traffic": []}

            def report(status):
                return d | {"state": status, "next": due(s), "spent": s["spent"]}

            if stamp + margin > stop_at:
                s.update(closed=True, clock=stamp)
                memory.save(folder, fd, s)
                return report("expired")
            validate(p, stamp)
            if due(s) is None:
                return report("done")
            if stamp < due(s):
                return report("wait")
            require(not s["spent"])
            # Merge overdue public slots on resume. Never retry a debited cart.
            s.update(index=sum(t * 1000 <= stamp for t in p["times"]), clock=stamp)
            memory.save(folder, fd, s)

        def check():
            now = c.millis()
            require(current(folder) == s and s["clock"] <= now < stop_at)
            return now

        def active():
            with memory.exclusive(folder):
                check()

        fetch = factory(p["origin"])
        active()
        d["rows"] = rows = collect(fetch, p, s["mode"], lab=lab)
        d["traffic"] = fetch.traffic
        with memory.exclusive(folder) as fd:
            ready = check()
            require(stamp <= fetch.traffic[0][0] <= fetch.traffic[0][1] <= ready)
            s.update(clock=ready)
            memory.save(folder, fd, s)
        for item, info in zip(p["watch"], rows, strict=True):
            with memory.exclusive(folder) as fd:
                now = check()
                if now + margin > stop_at or now - fetch.traffic[0][0] >= n.AGE:
                    break
                if not qualifies(info, item, s, now):
                    continue
                if s["spent"] >= s["limit"]:
                    break
                s.update(spent=s["spent"] + 1, closed=True, clock=now)
                memory.save(folder, fd, s)
            values, proof = confirm(fetch, p | {"item": item}, active)
            with memory.exclusive(folder) as fd:
                done = check()
                s.update(clock=done)
                note = {
                    "item": item[0],
                    "at": now,
                    "checked": done,
                    "values": values,
                    "proof": proof,
                }
                d["attempts"].append(note)
                if values[-1] > item[2]:
                    status = "above"
                elif proof["regular_at"] * 1000 <= s["created"] + n.SKEW:
                    status = "existing"
                elif proof["unit"] != info["unit"] or (
                    s["mode"] in DEFAULTS and not n.same(proof, info["offer"])
                ):
                    status = "changed"
                elif done + margin > min(stop_at, proof["end"] * 1000) or not n.recent(
                    proof, done
                ):
                    status = "short"
                else:
                    expires = min(stop_at, proof["end"] * 1000 - n.SKEW, done + n.AGE)
                    d["alerts"] = [
                        {
                            "number": 1,
                            "sku": item[1],
                            "total": values[-1],
                            "checked": done,
                            "show_by": min(stop_at, proof["end"] * 1000) - margin,
                            "hide_by": min(expires - n.k.GUARD, done + n.k.DISPLAY),
                            "expires": expires,
                        }
                    ]
                    status = "checked"
                note["state"] = status
                memory.save(folder, fd, s)
                if status == "checked" or s["spent"] >= s["limit"]:
                    return report(status)
        return report(d["attempts"][-1]["state"] if d["attempts"] else "empty")


def run(folder):
    while (at := pending(folder)) is not None:
        delta = at - c.millis()
        if delta > 0:
            time.sleep(min(1, delta / 1000))
            continue
        outcome = tick(folder)
        if outcome["next"] is None:
            return outcome
    return {"state": "done", "alerts": [], "hide": [], "next": None}


class Display(Owner):
    """A delayed host cannot consume the time reserved for the shopper."""

    def deliver(self, decision):
        if decision["alerts"]:
            (alert,) = decision["alerts"]
            if self.clock() > alert["show_by"]:
                return super().deliver({"alerts": [], "hide": [alert["number"]]})
        return super().deliver(decision)


def main():
    cli = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    sub = cli.add_subparsers(dest="action", required=True)
    sub.add_parser("demo")
    for op in ("begin", "pending", "tick", "run", "stop"):
        cmd = sub.add_parser(op, allow_abbrev=False)
        cmd.add_argument("folder", type=Path)
        if op == "begin":
            cmd.add_argument("--guest-cart", action="store_true", required=True)
            cmd.add_argument("--share-list", action="store_true", required=True)
            cmd.add_argument(
                "--reader",
                choices=DEFAULTS + CONTROLS,
                default="api",
                metavar="{api,tag}",
            )
            cmd.add_argument("--second-cart", action="store_true")
        if op in ("begin", "tick"):
            cmd.add_argument("--lab", nargs=4, help=argparse.SUPPRESS)
    args = cli.parse_args()
    try:
        if args.action == "demo":
            from tools.bouquet_demo import demo

            reply = demo()
        else:
            folder = args.folder.absolute()
            lab = getattr(args, "lab", None)

            def make(origin):
                if lab:
                    require(origin == c.LAB)
                    return Lab(origin, lab)
                return c.HTTPS(origin)

            if args.action == "begin":
                raw = sys.stdin.buffer.read(65537)
                p = memory.parse(raw)
                require(not lab or p["origin"] == c.LAB)
                require(lab or args.reader in DEFAULTS)
                reply = begin(
                    folder,
                    p,
                    args.reader,
                    second=args.second_cart,
                    baseline=make if args.reader == "remember" else None,
                )
            elif args.action == "pending":
                reply = {"next": pending(folder)}
            elif args.action == "stop":
                reply = stop(folder)
            else:
                result = (
                    tick(folder, make, lab=bool(lab))
                    if args.action == "tick"
                    else run(folder)
                )
                reply = (
                    result
                    if lab
                    else {k: result[k] for k in ("state", "next", "alerts", "hide")}
                )
        print(c.compact(reply).decode())
    except (
        ValueError,
        TypeError,
        KeyError,
        IndexError,
        AttributeError,
        OSError,
        RecursionError,
        OverflowError,
        http.client.HTTPException,
    ):
        cli.exit(2, "No confirmed alert. Recheck the list, clock and local state.\n")


class Lab:
    """Separate loopback fixtures serve the authenticated public collection and private carts."""

    def __init__(self, origin, pair):
        self.public = c.HTTPS(origin, (int(pair[0]), pair[1]))
        self.cart = c.HTTPS(origin, (int(pair[2]), pair[3]))
        self.host, self.ssl, self.lab = self.cart.host, self.cart.ssl, self.cart.lab
        self.traffic = self.public.traffic = self.cart.traffic

    def __call__(self, path, *a):
        return (self.public if path.startswith(c.API + "products?") else self.cart)(
            path, *a
        )
