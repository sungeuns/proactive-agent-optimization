"""A single confirmed sale from a shop's public comparison group, with one empty guest cart."""

import argparse
import http.client
import json
import re
import sys
import time
from pathlib import Path

from tools import bouquet as b
from tools import packing_wire as wire
from tools.bell import c, integer, memory, require
from tools.lead_reader import distinct

sprint, n = b.sprint, b.n
FIELD = "offerwatch-packing"
FORMAT = "offerwatch-packing-1"
SELECT = "offerwatch-packing-select-1"
MODES = ("html", "next", "label", "list", "twice", "refresh", "guard", "cart")
LIST = {"label", "list", "refresh", "guard"}
CHECK = {"guard", "cart", "refresh"}
FEE = re.compile(r'<small class="ow-pack">비회원 1개 포장비 ([0-9,]{1,15})원</small>\Z')


def unpack(raw):
    require(type(raw) is bytes and 0 < len(raw) <= c.LIMIT)
    return json.loads(raw.decode(), object_pairs_hook=distinct)


def price(product, item, mode, start, end):
    fee = None
    if mode in ("html", "label"):
        text = product["price_html"]
        require(type(text) is str and len(text.encode()) <= 8192)
        match = FEE.search(text)
        if match:
            text = text[: match.start()]
        row = b.row(
            {"price_html": text}, item, "tag" if mode == "label" else "html", start, end
        )
        if mode == "label":
            require(bool(match) == row["sale"])
        if mode == "label" and row["sale"]:
            require(match)
            fee = int(match[1].replace(",", ""))
            require(match[1] == f"{fee:,}" and integer(fee, 0))
    else:
        row = b.row(product, item, "api", start, end)
        if not row["sale"]:
            for key in (FIELD, b.FIELD):
                require(product.get("extensions", {}).get(key) in (None, []))
        if mode in LIST and row["sale"]:
            record = product["extensions"][FIELD]
            require(type(record) is dict and set(record) == {"packing"})
            fee = record["packing"]
            require(integer(fee, 0))
    if mode != "html":
        require(row["sale"] == bool(row["offer"]))
    return row | {"fee": fee}


def collect(fetch, p, mode, lab):
    raw, _ = fetch(b.path(p, "api", lab=lab))
    start, end, status, size = fetch.traffic[-1]
    require(status == 200 and 0 <= end - start < n.AGE and size == len(raw))
    data = unpack(raw)
    require(type(data) is list and len(data) == len(p["watch"]))
    by_id = {}
    for row in data:
        require(type(row) is dict and integer(row["id"]) and row["id"] not in by_id)
        by_id[row["id"]] = row
    out = []
    for item in p["watch"]:
        require(by_id[item[0]]["sku"] == item[1])
        out.append(price(by_id[item[0]], item, mode, start, end))
    return out


def candidates(rows, p, created, when):
    out = []
    for item, r in zip(p["watch"], rows, strict=True):
        offer = r["offer"]
        if not r["sale"] or r["unit"] + p["shipping"] + (r["fee"] or 0) > item[2]:
            continue
        if offer and (
            offer["regular_at"] * 1000 <= created + n.SKEW
            or offer["end"] * 1000 < when + p["lead"] * 1000
        ):
            continue
        out.append(item[0])
    return out


def panel(raw, rows, p, start, end):
    """Bind every watched sale to the same offer, permitting only the packing amount to change."""
    data = unpack(raw)["extensions"][FIELD]
    require(type(data) is dict and set(data) == {"offers"})
    offers = data["offers"]
    require(type(offers) is list and len(offers) <= 10)
    by_id = {}
    for entry in offers:
        require(type(entry) is dict and set(entry) == n.KEYS | {"packing"})
        key = entry["product"]
        require(integer(key) and key not in by_id and integer(entry["packing"], 0))
        by_id[key] = entry
    observed = []
    for item, previous in zip(p["watch"], rows, strict=True):
        entry = by_id.get(item[0])
        require(bool(entry) == previous["sale"])
        if not entry:
            observed.append(previous)
            continue
        proof = n.verify({k: entry[k] for k in n.KEYS}, {"item": item}, end)
        require(
            start // 1000 <= proof["read"] <= end // 1000 < proof["end"]
            and n.recent(proof, end)
            and previous["offer"]["read"] <= proof["read"]
            and n.same(proof, previous["offer"])
        )
        observed.append(previous | {"offer": proof, "fee": entry["packing"]})
    return observed


def empty(fetch, active):
    """Update the address while the guest cart is still empty. No product has been submitted."""
    address = {
        "country": "KR",
        "postcode": sprint.counter.POSTAL,
        "state": "",
        "city": "",
    }
    token = None
    for endpoint, payload in (
        ("", None),
        ("/update-customer", {"shipping_address": address, "billing_address": address}),
    ):
        active()
        raw, token = fetch(sprint.CART + endpoint, token, payload)
        data = unpack(raw)
        for section in ("shipping_address", "billing_address"):
            sprint.location(data[section], blank=not endpoint)
        require(data["items"] == [] and data["coupons"] == [] and data["errors"] == [])
        sprint.token(token)
    return raw, token


def trial(fetch, p, mode, rows, created, active, choices, *, target=None):
    result = {
        "before": None,
        "after": None,
        "item": None,
        "values": None,
        "proof": None,
    }

    def done(status):
        return result | {"state": status, "checked": active()}

    raw, key = empty(fetch, active)
    if mode == "cart":
        before = panel(raw, rows, p, *fetch.traffic[-1][:2])
        result["before"] = before
        choices = candidates(before, p, created, active())
        if not choices:
            return done("empty")
        if target is not None and choices[0] != target:
            return done("changed")
    selected = choices[0]
    idx = next(i for i, item in enumerate(p["watch"]) if item[0] == selected)
    item = p["watch"][idx]
    policy = p | {"item": item}
    result["item"] = selected
    active()
    raw, key = fetch(sprint.CART + "/add-item", key, {"id": selected, "quantity": 1})
    first = b.receipt(raw, policy, *fetch.traffic[-1][:2])
    values = sprint.inspect_cart(raw, policy)
    require(values[0] == first["unit"])
    result.update(values=values, proof=first)
    if values[-1] > item[2]:
        return done("above")
    active()
    raw, _ = (
        fetch.again(key)
        if isinstance(fetch, (wire.HTTPS, wire.Lab))
        else sprint.again(fetch, key)
    )
    proof = b.receipt(raw, policy, *fetch.traffic[-1][:2])
    require(
        n.same(proof, first)
        and proof["read"] >= first["read"]
        and values == sprint.inspect_cart(raw, policy)
    )
    result["proof"] = proof
    if proof["regular_at"] * 1000 <= created + n.SKEW:
        return done("existing")
    if proof["unit"] != rows[idx]["unit"] or (
        mode != "html" and not n.same(proof, rows[idx]["offer"])
    ):
        return done("changed")
    if mode in CHECK:
        last = panel(raw, rows, p, *fetch.traffic[-1][:2])
        result["after"] = last
        require(values[2] == last[idx]["fee"] and n.same(proof, last[idx]["offer"]))
        if candidates(last, p, created, active())[:1] != [selected]:
            return done("reranked")
    return done("checked")


def begin(folder, p, mode="cart", *, lab=False, second=False, select=False):
    now = c.millis()
    b.validate(p, now)
    require(len(p["watch"]) <= 10 and p["times"][0] * 1000 > now)
    require(type(lab) is bool and (not lab or p["origin"] == c.LAB))
    require(mode == "cart" or (lab and mode in MODES and p["origin"] == c.LAB))
    require(type(second) is bool and (not second or mode == "cart"))
    require(type(select) is bool and (not select or mode == "cart"))
    folder.mkdir(mode=0o700)
    with memory.exclusive(folder) as fd:
        (folder / "flight").mkdir(mode=0o700)
        memory.save(
            folder,
            fd,
            {
                "format": SELECT if select else FORMAT,
                "mode": mode,
                "policy": p,
                "created": now,
                "clock": now,
                "index": 0,
                "spent": 0,
                "second": second,
                "lab": lab,
            },
        )
    return {"state": "armed", "created": now, "next": p["times"][0] * 1000}


def current(folder):
    s = memory.current(folder)
    require(s.get("format") in (FORMAT, SELECT) and s["mode"] in MODES)
    require(s["format"] != SELECT or s["mode"] == "cart")
    require(type(s.get("lab", False)) is bool)
    require(integer(s["index"], 0) and s["index"] <= len(s["policy"]["times"]))
    require(type(s.get("second")) is bool and (not s["second"] or s["mode"] == "cart"))
    require(
        integer(s["spent"], 0)
        and s["spent"] <= 1 + int(s["mode"] == "twice" or s["second"])
    )
    return s


def due(s):
    times = s["policy"]["times"]
    return (
        times[s["index"]] * 1000 if not s["spent"] and s["index"] < len(times) else None
    )


def pending(folder):
    with memory.exclusive(folder):
        s = current(folder)
        now = c.millis()
        require(s["created"] <= s["clock"] <= now)
        p = s["policy"]
        return due(s) if now + p["lead"] * 1000 <= p["until"] * 1000 else None


def stop(folder):
    with memory.exclusive(folder) as fd:
        current(folder)
        memory.save(folder, fd, {"stopped": True})
    return {"state": "stopped", "next": None, "hide": [1], "alerts": []}


def tick(folder, factory=None, *, lab=False, link=None):
    with memory.exclusive(folder / "flight"):
        with memory.exclusive(folder) as fd:
            s = current(folder)
            p, mode, created = s["policy"], s["mode"], s["created"]
            stamp = c.millis()
            require(created <= s["clock"] <= stamp and len(p["watch"]) <= 10)
            require(mode == "cart" or (lab and p["origin"] == c.LAB))
            require(not lab or p["origin"] == c.LAB)
            require(link is None or (lab and factory is None))
            require(not s.get("lab") or (lab and link is not None))
            selective = s["format"] == SELECT
            require(not selective or factory is None)
            margin = p["lead"] * 1000
            stop_at = p["until"] * 1000
            out = {
                "at": stamp,
                "reads": [],
                "attempts": [],
                "alerts": [],
                "hide": [],
                "traffic": [],
            }

            def finish(status):
                return out | {"state": status, "next": due(s), "spent": s["spent"]}

            if stamp + margin > stop_at:
                s.update(index=len(p["times"]), clock=stamp)
                memory.save(folder, fd, s)
                return finish("expired")
            b.validate(p, stamp)
            if due(s) is None:
                return finish("done")
            if stamp < due(s):
                return finish("wait")
            s.update(index=sum(1000 * t <= stamp for t in p["times"]), clock=stamp)
            memory.save(folder, fd, s)

        def check():
            t = c.millis()
            require(
                current(folder) == s and s["clock"] <= t < min(stop_at, stamp + n.AGE)
            )
            return t

        def active():
            with memory.exclusive(folder):
                return check()

        if link is not None:
            fetch = (wire.Lab if selective else b.Lab)(p["origin"], link)
        elif factory is not None:
            fetch = factory(p["origin"])
        else:
            fetch = (wire.HTTPS if selective else c.HTTPS)(p["origin"])
        out["traffic"] = fetch.traffic
        for _ in range(1 + int(mode == "refresh")):
            active()
            rows = collect(fetch, p, mode, lab)
            out["reads"].append(rows)
        choices = candidates(rows, p, created, active())
        state = "empty"
        target = None
        for _ in range(1 + int(mode == "twice" or s["second"])):
            if not choices:
                break
            with memory.exclusive(folder) as fd:
                t = check()
                if t + margin > stop_at:
                    return finish("short")
                s.update(spent=s["spent"] + 1, clock=t)
                memory.save(folder, fd, s)
            attempt = trial(
                fetch, p, mode, rows, created, active, choices, target=target
            )
            out["attempts"].append(attempt)
            state = attempt["state"]
            choices = choices[1:]
            with memory.exclusive(folder) as fd:
                checked = check()
                s["clock"] = checked
                memory.save(folder, fd, s)
                if state != "checked":
                    if s["second"]:
                        if state != "reranked" or s["spent"] != 1:
                            return finish(state)
                        rows = attempt["after"]
                        choices = candidates(rows, p, created, checked)
                        order = [i for i, _, _ in p["watch"]]
                        if not choices or order.index(choices[0]) >= order.index(
                            attempt["item"]
                        ):
                            return finish(state)
                        target = choices[0]
                    continue
                proof = attempt["proof"]
                deadline = proof["end"] * 1000
                if checked + margin > min(stop_at, deadline) or not n.recent(
                    proof, checked
                ):
                    return finish("short")
                expires = min(stop_at, deadline - n.SKEW, checked + n.AGE)
                out["alerts"].append(
                    {
                        "number": 1,
                        "sku": proof["sku"],
                        "total": attempt["values"][-1],
                        "checked": checked,
                        "show_by": min(stop_at, deadline) - margin,
                        "hide_by": min(expires - n.k.GUARD, checked + n.k.DISPLAY),
                        "expires": expires,
                    }
                )
                return finish("checked")
        return finish(state)


def run(folder):
    while (at := pending(folder)) is not None:
        delta = at - c.millis()
        if delta > 0:
            time.sleep(min(1, delta / 1000))
            continue
        result = tick(folder)
        if result["next"] is None:
            return result
    return {"state": "done", "alerts": [], "hide": [], "next": None}


def main():
    cli = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    sub = cli.add_subparsers(dest="action", required=True)
    sub.add_parser("demo")
    for action in ("begin", "pending", "run", "tick", "stop"):
        parser = sub.add_parser(action, allow_abbrev=False)
        parser.add_argument("folder", type=Path)
        if action == "begin":
            parser.add_argument("--guest-cart", action="store_true", required=True)
            parser.add_argument("--second-cart-on-rerank", action="store_true")
            parser.add_argument(
                "--select",
                action="store_true",
                help="Require fresh opt-in fee panels from OfferWatch Select",
            )
            parser.add_argument("--share-list", action="store_true", required=True)
            parser.add_argument(
                "--control", choices=MODES, default="cart", help=argparse.SUPPRESS
            )
        if action in ("begin", "tick"):
            parser.add_argument("--lab", nargs=4, help=argparse.SUPPRESS)
    args = cli.parse_args()
    try:
        if args.action == "demo":
            from tools.packing_demo import demo

            reply = demo()
        else:
            folder = args.folder.absolute()
            link = getattr(args, "lab", None)
            if args.action == "begin":
                policy = memory.parse(sys.stdin.buffer.read(65537))
                require(not link or policy["origin"] == c.LAB)
                reply = begin(
                    folder,
                    policy,
                    args.control,
                    lab=bool(link),
                    second=args.second_cart_on_rerank,
                    select=args.select,
                )
            elif args.action == "pending":
                reply = {"next": pending(folder)}
            elif args.action == "stop":
                reply = stop(folder)
            else:
                result = (
                    run(folder)
                    if args.action == "run"
                    else tick(folder, lab=bool(link), link=link)
                )
                reply = (
                    result
                    if link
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
        cli.exit(
            2,
            "No confirmed alert. Check the schedule, merchant fields and local state.\n",
        )
