"""One approved Korean test product. No customer login, checkout, messages or seller commands."""

import argparse
import hashlib
import http.client
import json
import re
import socket
import ssl
import sys
import time
from html.parser import HTMLParser
from pathlib import Path

from tools import revisit as memory
from tools.lead_reader import distinct, integer, require
from tools.woo_watch import public_price

API = "/wp-json/wc/store/v1/"
SCHEMA = "https://schema.org"
LAB = "https://offerwatch.invalid"
FORMAT = "offerwatch-clock-1"
LIMIT = 512 * 1024


def millis():
    return time.time_ns() // 1000000


def compact(data):
    return json.dumps(data, ensure_ascii=False, separators=(",", ":")).encode()


def money(value):
    require(type(value) is str and re.fullmatch(r"0|[1-9][0-9]{0,11}", value))
    return int(value)


def snippet(sku, unit, freight, style):
    """A narrow sample for a known fixed shipping charge, not an arbitrary schema mapper."""
    require(type(sku) is str and re.fullmatch("[a-zA-Z0-9][a-zA-Z0-9._-]{0,47}", sku))
    require(integer(unit) and integer(freight, 0) and integer(unit + freight))
    if style == "line":
        return f"<p>한국 비회원 1개 · {sku} · 배송 포함 {unit + freight:,}원</p>"
    require(style == "schema")
    data = {
        "@context": SCHEMA,
        "@type": "Product",
        "name": sku,
        "sku": sku,
        "offers": {
            "@type": "Offer",
            "priceCurrency": "KRW",
            "price": str(unit),
            "availability": SCHEMA + "/InStock",
            "shippingDetails": {
                "@type": "OfferShippingDetails",
                "shippingDestination": {
                    "@type": "DefinedRegion",
                    "addressCountry": "KR",
                },
                "shippingRate": {
                    "@type": "MonetaryAmount",
                    "currency": "KRW",
                    "value": freight,
                },
            },
        },
    }
    return '<script type="application/ld+json">' + compact(data).decode() + "</script>"


class Page(HTMLParser):
    """Read a limited public hint. Never evaluate scripts, URLs or document instructions."""

    def __init__(self):
        super().__init__()
        self.script = False
        self.schema = False
        self.blocks = []
        self.words = []

    def handle_starttag(self, tag, attrs):
        if tag == "script":
            self.script = True
            self.schema = dict(attrs).get("type") == "application/ld+json"
            if self.schema:
                self.blocks.append("")

    def handle_endtag(self, tag):
        if tag == "script":
            self.script = self.schema = False

    def handle_data(self, data):
        if self.schema:
            self.blocks[-1] += data
        elif not self.script and data.strip():
            self.words.append(" ".join(data.split()))


def schema_price(data, sku):
    require(
        data["@context"] in (SCHEMA, SCHEMA + "/")
        and data["@type"] == "Product"
        and data["sku"] == sku
    )
    offer = data["offers"]
    require(
        offer["@type"] == "Offer"
        and offer["availability"] == SCHEMA + "/InStock"
        and offer["priceCurrency"] == "KRW"
    )
    rate = offer["shippingDetails"]
    require(set(rate) == {"@type", "shippingDestination", "shippingRate"})
    require(
        rate["@type"] == "OfferShippingDetails"
        and rate["shippingDestination"]
        == {"@type": "DefinedRegion", "addressCountry": "KR"}
    )
    cost = rate["shippingRate"]
    require(
        set(cost) == {"@type", "currency", "value"}
        and cost["@type"] == "MonetaryAmount"
        and cost["currency"] == "KRW"
    )
    value = cost["value"]
    if type(value) is str:
        value = money(value)
    unit = money(offer["price"])
    require(integer(value, 0) and integer(unit) and integer(unit + value))
    return unit + value


def formatted(s):
    n = money(s.replace(",", ""))
    require(s == f"{n:,}")
    return n


def hint(raw, item, method):
    """Return an estimated total when known, plus a change detector for ordinary text."""
    i, sku, _ = item
    require(0 < len(raw) <= LIMIT)
    if method == "unit":
        row = json.loads(raw.decode(), object_pairs_hook=distinct)
        require(integer(row["id"]) and row["id"] == i)
        observed = public_price(row, sku)
        require(observed and observed[1])
        return "unit", None, str(observed[0])
    reader = Page()
    reader.feed(raw.decode())
    reader.close()
    text = "\n".join(reader.words)
    require(
        re.search(r"(?<![a-zA-Z0-9._-])" + re.escape(sku) + r"(?![a-zA-Z0-9._-])", text)
    )
    fingerprint = hashlib.sha256(text.encode()).hexdigest()
    if method == "template":
        (unit,) = re.findall(r"^판매가 ([0-9,]+)원$", text, re.MULTILINE)
        ((cost, free),) = re.findall(
            r"^배송비 ([0-9,]+)원 · ([0-9,]+)원 이상 무료$", text, re.MULTILINE
        )
        fee = re.findall(r"^포장비 ([0-9,]+)원$", text, re.MULTILINE)
        require(len(fee) <= 1)
        amount = formatted(unit)
        total = (
            amount
            + (0 if amount >= formatted(free) else formatted(cost))
            + (formatted(fee[0]) if fee else 0)
        )
        return "template", total, fingerprint
    lines = re.findall(
        r"^한국 비회원 1개 · " + re.escape(sku) + r" · 배송 포함 ([0-9,]+)원$",
        text,
        re.MULTILINE,
    )
    require(len(lines) <= 1)
    if lines:
        total = formatted(lines[0])
        require(integer(total))
        return "line", total, fingerprint
    if len(reader.blocks) == 1:
        try:
            return (
                "schema",
                schema_price(memory.parse(reader.blocks[0].encode()), sku),
                fingerprint,
            )
        except (KeyError, TypeError, ValueError, RecursionError):
            pass
    return "text", None, fingerprint


def decode_cart(data, item, postal):
    """Reject incomplete, foreign or personalized anonymous Store API responses."""
    i, sku, _ = item
    require(
        data["errors"] == []
        and data["coupons"] == []
        and data["needs_shipping"] is True
        and data["has_calculated_shipping"] is True
    )
    address = data["shipping_address"]
    require(address["country"] == "KR" and address["postcode"] == postal)
    require(
        integer(data["items_count"])
        and data["items_count"] == 1
        and len(data["items"]) == 1
    )
    line = data["items"][0]
    require(
        integer(line["id"])
        and line["id"] == i
        and line["sku"] == sku
        and integer(line["quantity"])
        and line["quantity"] == 1
    )
    require(
        line["type"] == "simple"
        and line["variation"] == []
        and line.get("backorders_allowed") is False
    )
    totals = data["totals"]
    for info in (totals, line["totals"]):
        require(
            info["currency_code"] == "KRW"
            and type(info["currency_minor_unit"]) is int
            and info["currency_minor_unit"] == 0
        )
    require(
        not any(
            money(totals["total_" + k])
            for k in (
                "fees_tax",
                "tax",
                "discount",
                "items_tax",
                "shipping_tax",
                "discount_tax",
            )
        )
    )
    unit = money(totals["total_items"])
    freight = money(totals["total_shipping"])
    fee = money(totals["total_fees"])
    total = money(totals["total_price"])
    require(
        integer(unit)
        and total == unit + freight + fee
        and money(line["totals"]["line_total"]) == unit
    )
    (package,) = data["shipping_rates"]
    (selected,) = [r for r in package["shipping_rates"] if r["selected"] is True]
    require(
        package["destination"]["country"] == "KR"
        and package["destination"]["postcode"] == postal
        and selected["currency_code"] == "KRW"
        and type(selected["currency_minor_unit"]) is int
        and selected["currency_minor_unit"] == 0
        and money(selected["taxes"]) == 0
        and money(selected["price"]) == freight
        and selected["method_id"] in ("flat_rate", "free_shipping")
    )
    return [unit, freight, fee, total]


class HTTPS:
    def __init__(self, origin, lab=None):
        self.host = origin.removeprefix("https://")
        self.lab = lab
        self.traffic = []
        if lab:
            require(origin == LAB and 1024 <= lab[0] <= 65535)
        self.ssl = ssl.create_default_context(cafile=lab[1] if lab else None)

    def __call__(self, path, token=None, payload=None, *, html=False):
        # One origin. No redirects, no ambient proxies, cookie store or credentials.
        headers = {
            "Accept": "text/html" if html else "application/json",
            "Cache-Control": "no-cache",
        }
        if token is not None:
            require(
                type(token) is str
                and re.fullmatch("[A-Za-z0-9._=-]{1,4096}", token)
                and payload is not None
            )
            headers.update({"Cart-Token": token, "Content-Type": "application/json"})
        conn = http.client.HTTPSConnection(self.host, context=self.ssl, timeout=5)
        try:
            if self.lab:
                sock = socket.create_connection(("127.0.0.1", self.lab[0]), timeout=5)
                conn.sock = self.ssl.wrap_socket(sock, server_hostname=self.host)
            began = millis()
            conn.request(
                "POST" if payload else "GET",
                path,
                compact(payload) if payload else None,
                headers,
            )
            with conn.getresponse() as resp:
                require(
                    resp.status in ((200, 201) if payload else (200,))
                    and resp.headers.get_content_type() == headers["Accept"]
                )
                raw = resp.read(LIMIT + 1)
                require(0 < len(raw) <= LIMIT)
                self.traffic.append([began, millis(), resp.status, len(raw)])
                return raw, resp.getheader("Cart-Token")
        finally:
            conn.close()


def fresh(fetch, policy, authorized):
    item = policy["item"]
    address = {"country": "KR", "postcode": policy["postal"], "state": "", "city": ""}
    token = None
    for endpoint, payload in (
        ("", None),
        ("/update-customer", {"shipping_address": address, "billing_address": address}),
        ("/add-item", {"id": item[0], "quantity": 1}),
    ):
        authorized()
        raw, token = fetch(API + "cart" + endpoint, token, payload)
        data = json.loads(raw.decode(), object_pairs_hook=distinct)
        if not endpoint:
            for section in ("shipping_address", "billing_address"):
                require(not any(v for k, v in data[section].items() if k != "country"))
        if endpoint != "/add-item":
            require(
                token
                and not data["items"]
                and data["errors"] == []
                and data["coupons"] == []
            )
    return decode_cart(data, item, policy["postal"])


def validate(p):
    require(
        set(p)
        == {"origin", "until", "item", "path", "postal", "budget", "interval", "method"}
    )
    grant = {"origin": p["origin"], "until": p["until"], "watch": [p["item"]]}
    memory.check_grant(grant, millis() // 1000)
    require(re.fullmatch(r"/product/[a-z0-9][a-z0-9_-]{0,95}/", p["path"]))
    require(
        re.fullmatch("[0-9]{5}", p["postal"])
        and p["method"] in ("auto", "template", "unit", "reconcile", "last")
    )
    require(
        integer(p["budget"])
        and p["budget"] <= 100
        and integer(p["interval"])
        and p["interval"] <= 86400
    )
    return grant


def begin(folder, policy, twice):
    grant = validate(policy)
    folder.mkdir(mode=0o700)
    with memory.exclusive(folder) as fd:
        (folder / "flight").mkdir(mode=0o700)
        memory.run(
            folder / "private", "start", compact(grant), twice=twice, direct=True
        )
        memory.save(
            folder,
            fd,
            {
                "format": FORMAT,
                "policy": policy,
                "spent": 0,
                "last": 0,
                "fingerprint": None,
            },
        )
    return {"active": True, "limit": 2 if twice else 1}


def get(folder):
    state = memory.current(folder)
    require(state.get("format") == FORMAT)
    return state


def end(folder):
    with memory.exclusive(folder) as fd:
        get(folder)
        memory.run(folder / "private", "stop")
        memory.save(folder, fd, {"stopped": True})
    return {"stopped": True}


def tick(folder, factory=HTTPS):
    # Serialize quote reservations, leaving stop free to cancel an in-flight request.
    with memory.exclusive(folder / "flight"):
        return _tick(folder, factory)


def _tick(folder, factory):
    def active():
        require(
            get(folder)["last"] == stamp
            and stamp <= millis() < min(p["until"] * 1000, stamp + 30000)
        )

    with memory.exclusive(folder) as fd:
        s = get(folder)
        p = s["policy"]
        validate(p)
        stamp = millis()
        i, sku, cap = p["item"]
        consent = memory.current(folder / "private")
        require(
            consent["grant"]
            == {"origin": p["origin"], "until": p["until"], "watch": [p["item"]]}
        )
        side, used, _ = consent["history"][str(i)]
        if used >= consent["limit"] or s["spent"] >= p["budget"]:
            return {"state": "done", "alerts": []}
        if stamp < s["last"] + p["interval"] * 1000:
            return {"state": "wait", "alerts": []}
        s["last"] = stamp
        memory.save(folder, fd, s)
    fetch = factory(p["origin"])
    active()
    unit = p["method"] == "unit"
    raw, _ = fetch(API + "products/" + str(i) if unit else p["path"], html=not unit)
    source, value, fingerprint = hint(raw, p["item"], p["method"])
    check = side is None or (
        fingerprint != s["fingerprint"] if value is None else (value <= cap) != side
    )
    # The last possible authorized visit depends on the user's deadline,
    # never on seller timing, a small --count or a process shutdown.
    if p["method"] == "last" and side is False:
        check |= stamp + p["interval"] * 1000 >= p["until"] * 1000
    # Only retry on a changed *amount*. A banner, clock or tracking string
    # cannot spend an extra cart while a numeric hint is available.
    if p["method"] == "reconcile" and value is not None:
        disputed = s.get("disputed")
        check |= disputed is not None and value != disputed
    result = {
        "state": "skip",
        "source": source,
        "alerts": [],
        "traffic": fetch.traffic,
        "spent": s["spent"],
        "digest": hashlib.sha256(raw).hexdigest(),
    }
    with memory.exclusive(folder) as fd:
        active()
        if not check:
            s["fingerprint"] = fingerprint
            memory.save(folder, fd, s)
            return result
        s["spent"] += 1
        memory.save(folder, fd, s)
        batch = memory.run(folder / "private", "plan", direct=True)
        require(batch["items"] == [[i, sku]])
    values = fresh(fetch, p, active)
    checked = millis()
    receipt = {
        "context": memory.CONTEXT,
        "origin": p["origin"],
        "token": batch["token"],
        "quotes": [[i, sku, checked, *values]],
    }
    with memory.exclusive(folder) as fd:
        active()
        data = memory.run(folder / "private", "confirm", compact(receipt))
        if p["method"] == "reconcile":
            # Remember just the contested public hint. No cart ID, cookie or token.
            s["disputed"] = value if value != values[-1] else None
        s["fingerprint"] = fingerprint
        memory.save(folder, fd, s)
        result.update(
            state="checked", spent=s["spent"], values=values, alerts=data["alerts"]
        )
        return result


def example():
    sku = "LEAD-B"
    line = snippet(sku, 97500, 2500, "line")
    scheme = snippet(sku, 97500, 2500, "schema")
    for content in (line, scheme):
        require(hint((sku + content).encode(), [11, sku, 100000], "auto")[1] == 100000)
    return {"html": line, "json_ld": scheme, "watch": memory.demo()}


def main():
    cli = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    sub = cli.add_subparsers(dest="action", required=True)
    sub.add_parser("demo", help="Offline seller and agent example")
    for action in ("start", "tick", "follow", "stop"):
        command = sub.add_parser(action, allow_abbrev=False)
        command.add_argument("path", type=Path)
        if action == "start":
            command.add_argument("--guest-cart", action="store_true", required=True)
            command.add_argument("--twice", action="store_true")
        if action in ("tick", "follow"):
            command.add_argument(
                "--lab",
                nargs=2,
                metavar=("PORT", "CA"),
                help="Local TLS lab only, restricted to offerwatch.invalid on loopback",
            )
        if action == "follow":
            command.add_argument(
                "--count", type=int, required=True, help="Maximum scheduled ticks"
            )
            command.add_argument(
                "--begin-ms", type=int, help="Optional first tick, Unix milliseconds"
            )
    try:
        args = cli.parse_args()
        if args.action == "demo":
            reply = example()
        elif args.action == "start":
            reply = begin(
                args.path.absolute(),
                memory.parse(sys.stdin.buffer.read(65537)),
                args.twice,
            )
        elif args.action == "stop":
            reply = end(args.path.absolute())
        else:
            folder = args.path.absolute()

            def factory(origin):
                return HTTPS(
                    origin, (int(args.lab[0]), args.lab[1]) if args.lab else None
                )

            count = getattr(args, "count", 1)
            require(1 <= count <= 10000)
            start = getattr(args, "begin_ms", None) or millis()
            with memory.exclusive(folder):
                p = get(folder)["policy"]
                validate(p)
                require(start <= p["until"] * 1000)
            for index in range(count):
                due = start + index * p["interval"] * 1000
                if index:
                    due = max(due, get(folder)["last"] + p["interval"] * 1000)
                while millis() < due:
                    get(folder)
                    time.sleep(max(0, min(1, (due - millis()) / 1000)))
                began = millis()
                if began >= p["until"] * 1000:
                    print('{"state":"done","alerts":[]}', flush=True)
                    return
                internal = tick(folder, factory)
                reply = (
                    internal | {"at": began, "finished": millis()}
                    if args.lab
                    else {k: internal[k] for k in ("state", "alerts")}
                )
                with memory.exclusive(folder):
                    get(folder)
                    require(
                        millis() < p["until"] * 1000
                        and all(millis() < a["expires"] for a in internal["alerts"])
                    )
                    print(compact(reply).decode(), flush=True)
                if internal["state"] == "done":
                    break
            return
        print(compact(reply).decode())
    except (
        OSError,
        ValueError,
        TypeError,
        IndexError,
        KeyError,
        AttributeError,
        OverflowError,
        RecursionError,
        http.client.HTTPException,
    ):
        cli.exit(
            2, "Check local approval, timing, test store and cart. No notification.\n"
        )


if __name__ == "__main__":
    main()
