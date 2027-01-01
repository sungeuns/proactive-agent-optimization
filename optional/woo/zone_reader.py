"""Local paired monitors. See only the page, approval, and requested guest carts."""

import json
import re
import sys
import time
from pathlib import Path

from pao.core import Agent
from pao.demo import offer
from tools.zone_offer import COUNTRIES, START, STYLES, block, render, sentence

from .fresh_buyer import KEYS, emit
from .reader import CEILING, COUPON, SKU, price_of

# Matching pairs c/d and e/f use identical code with and without extra metadata.
MODES = ("price", "page", "region", "region", "known", "known", "always", "estimate")
TYPED = ("d", "f", "h")
LABELS = {
    key: method + ("_typed" if key in TYPED else "")
    for key, method in zip(KEYS, MODES, strict=True)
}


def visible(html):
    if not isinstance(html, str) or len(html) > 8192:
        raise ValueError("Unsupported page size")
    headers = re.findall(r"<h1>([^<]+)</h1>", html)
    stocks = re.findall(r"<b>([^<]+)</b>", html)
    lines = re.findall(r"<p>([^<]+)</p>", html)
    if (
        len(headers) != 1
        or stocks not in (["재고 있음"], ["In stock"])
        or len(lines) != 2
    ):
        raise ValueError("Unavailable item")
    heading = re.fullmatch(r"UTC · KRW ([1-9][0-9]{0,2}(?:,[0-9]{3}){0,2})", headers[0])
    if not heading:
        raise ValueError("Invalid offer")
    by_country = {s[:2]: " ".join(s.split()) for s in lines}
    if set(by_country) != set(COUNTRIES):
        raise ValueError("Incomplete zones")
    return int(heading[1].replace(",", "")), by_country


def adapt(html, price, lines):
    """Strong visible-only comparator, specific to these four complete templates."""
    for style in STYLES:
        zones = {}
        for country, line in lines.items():
            numbers = re.findall(r"[0-9][0-9,]*", line)
            if len(numbers) != 2:
                continue
            a, b = (int(part.replace(",", "")) for part in numbers)
            fee, floor = (b, a) if style.endswith("_alt") else (a, b)
            for before in (True, False):
                rule = {"fee": fee, "minimum": floor, "before_coupon": before}
                if sentence(country, rule, style) == line:
                    zones[country] = rule
        if len(zones) == 2:
            data = {"sku": SKU, "price": price, "stock": True, "zones": zones}
            if html == render(
                data, style=style, order=tuple(lines), typed=START in html
            ):
                return data
    raise ValueError("Unrecognized or inconsistent template")


def extract(html, method):
    price, lines = visible(html)
    rule = None
    if method == "known":
        source = adapt(html, price, lines)
        rule = source["zones"]["KR"]
    if method in ("region", "known", "estimate") and START in html:
        source = block(html)
        if source["sku"] != SKU or source["price"] != price or not source["stock"]:
            raise ValueError("Conflicting item")
        rule = source["zones"]["KR"]
    token = None
    if method == "page":
        token = list(lines.values())
    if method in ("known", "region", "estimate"):
        token = rule or lines["KR"]
    estimate = price - COUPON
    if method == "estimate":
        if not rule:
            raise ValueError("Missing rules")
        basis = price if rule["before_coupon"] else estimate
        if basis < rule["minimum"]:
            estimate += rule["fee"]
    return [price, token], estimate


def decide(html, method, previous, spent):
    if method not in MODES:
        raise ValueError("Unknown method")
    if method != "always" and spent >= 2:
        return None
    try:
        key, floor = extract(html, method)
    except ValueError:
        return None
    if floor <= CEILING and (method == "always" or previous != key):
        return key
    return None


def sessions(folder):
    for key in KEYS:
        dest = folder / key
        sid = (dest / "id").read_text(encoding="ascii")
        agent = Agent(dest / "watch.db", lambda: int(time.time()))
        state = agent.watch(sid)
        if (
            state["state"] != "active"
            or state["sku"] != SKU
            or state["ceiling"] != CEILING
            or state["expires"] <= time.time() + 32
        ):
            raise ValueError("Missing fresh approval")
        yield key, (agent, sid)


def run(folder, methods=MODES, policy=decide):
    store = dict(sessions(folder))
    previous = dict.fromkeys(KEYS)
    spent = dict.fromkeys(KEYS, 0)
    emit({"ready": True})
    for version, line in enumerate(sys.stdin, 2):
        pages = json.loads(line)
        if sorted(pages) != list(KEYS):
            raise ValueError("Missing page")
        requests = {}
        for key, method in zip(KEYS, methods, strict=True):
            if key in store:
                check = policy(pages[key], method, previous[key], spent[key])
                if check is not None:
                    spent[key] += 1
                    requests[key] = check
        began = int(time.time())
        emit(list(requests))
        carts = json.loads(input())
        if sorted(carts) != list(requests):
            raise ValueError("Unexpected cart response")
        receipts = {}
        for key, quote in carts.items():
            total = price_of(quote)
            if not total or int(time.time()) >= began + 3:
                continue
            previous[key] = requests[key]
            agent, sid = store[key]
            snapshot = offer(version, total=total, sku=SKU, until=began + 3)
            if agent.decide(sid, snapshot, version, str(version)) == "recorded":
                (row,) = agent.receipts()
                receipts[key] = {k: row[k] for k in ("total", "sku", "received")}
                del store[key]
        emit(receipts)


if __name__ == "__main__":
    run(Path(sys.argv[1]))
