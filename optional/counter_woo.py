"""Render an unmodified WordPress product page in a disposable Woo shop."""

import argparse
import hashlib
import json
import re
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from html.parser import HTMLParser
from threading import BoundedSemaphore, Lock
from unittest.mock import patch

from tools.sale_times import require
from tools.store_clock import hint

from . import unsignalled_woo as previous

ROLE = "if ($role==='counter_woo') {require __DIR__.'/../counter_woo.php';exit(1);}\n"
PHASES = previous.PHASES
IDS = previous.IDS
STEPS = previous.STEPS


@contextmanager
def fixture():
    """The original cart and product commands plus page:10 through page:14 as UTF-8 bytes."""
    native = previous.woo.native
    original = native.shop
    ask = None

    @contextmanager
    def capture():
        nonlocal ask
        with original() as entry:
            ask = entry[0]
            yield entry

    with (
        patch.object(native, "ROLE", native.ROLE + ROLE),
        patch.object(native, "shop", capture),
        previous.fixture() as f,
    ):
        gate = Lock()
        slots = BoundedSemaphore(4)

        def get(command):
            n = (
                4
                if isinstance(command, str)
                and command in (*STEPS, "packing:on", "packing:off")
                else 1
            )
            with gate:
                for _ in range(n):
                    slots.acquire()
            try:
                if command in ("packing:on", "packing:off"):
                    return ask("lead_woo", op="fee-" + command.split(":")[1])
                if isinstance(command, tuple) and command[:1] == ("insert",):
                    _, pid, folder = command
                    require(type(pid) is int and str(pid) in IDS)
                    return ask("counter_woo", id=pid, directory=str(folder))
                if not isinstance(command, str) or not command.startswith(
                    ("page:", "render:")
                ):
                    return f(command)
                mode, key = command.split(":", 1)
                if key not in IDS:
                    return None
                record = ask("counter_woo", id=int(key))
                raw = record["html"].encode()
                require(
                    record["bytes"] == len(raw)
                    and record["sku"] == "LEAD-" + chr(55 + int(key))
                    and record["sku"].encode() in raw
                )
                return raw if mode == "page" else record
            finally:
                for _ in range(n):
                    slots.release()

        yield get


REPORT = previous.REPORT.with_name("counter-woo.json")
QUANTITY = re.compile(rb"quantity_[a-f0-9]{8,}")


class Reading(HTMLParser):
    """Scan the theme's product price and SKU blocks without retaining any page content."""

    def __init__(self):
        super().__init__()
        self.amounts = []
        self.price = False
        self.sku = False
        self.skus = []
        self.after_sku = False
        self.ignore = False
        self.tokens = []
        self.recommendations = []
        self.ld = 0
        self.ld_body = ""
        self.in_ld = False

    def handle_starttag(self, tag, attrs):
        attr = dict(attrs)
        classes = (attr.get("class") or "").split()
        if tag in ("script", "style"):
            self.ignore = True
        if tag == "script" and attr.get("type") == "application/ld+json":
            self.ld += 1
            self.in_ld = True
        if "woocommerce-Price-amount" in classes:
            self.price = True
        if "sku" in classes:
            self.sku = True

    def handle_endtag(self, tag):
        if tag in ("script", "style"):
            self.ignore = False
            self.in_ld = False
        if tag == "span":
            self.price = False
            self.sku = False

    def handle_data(self, data):
        if self.in_ld:
            self.ld_body += data
        s = data.strip()
        if not s or self.ignore:
            return
        self.tokens.append(s)
        if self.sku:
            self.skus.append(s)
            self.after_sku = True
        if self.price and re.fullmatch("[0-9,]+", s):
            (self.recommendations if self.after_sku else self.amounts).append(
                int(s.replace(",", ""))
            )


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def nested(obj, key):
    if isinstance(obj, dict):
        for k, value in obj.items():
            if k == key:
                yield value
            yield from nested(value, key)
    elif isinstance(obj, list):
        for value in obj:
            yield from nested(value, key)


def read(record, key):
    raw = record["html"].encode()
    parser = Reading()
    parser.feed(raw.decode())
    parser.close()
    source, estimate, fingerprint = hint(raw, [int(key), record["sku"], 100000], "auto")
    require(parser.skus == [record["sku"]] and parser.amounts)
    other = " ".join(parser.tokens)
    masked, count = QUANTITY.subn(b"quantity_fixed", raw)
    graph = json.loads(parser.ld_body)
    details = list(nested(graph, "shippingDetails"))
    return {
        "bytes": len(raw),
        "raw": digest(raw),
        "masked": digest(masked),
        "text": fingerprint,
        "source": source,
        "estimate": estimate,
        "sku": parser.skus[0],
        "prices": parser.amounts,
        "other_prices": parser.recommendations,
        "quantity_ids": count,
        "nonce_literals": raw.lower().count(b"nonce"),
        "ld": parser.ld,
        "shipping_details": len(details),
        "ld_dest_kr": "KR" in nested(details, "addressCountry"),
        "ld_rates": len(list(nested(details, "shippingRate"))),
        "ld_valid_through": bool(list(nested(graph, "validThrough"))),
        "extra_text": len(
            re.findall(
                r"(?i)\b(?:shipping|delivery|packing)\b|배송비|포장비|(?<![\d,])(?:2,?500|4,?000|2,?200)(?![\d,])",
                other,
            )
        ),
        "summary_calls": record["summary_calls"],
    }


def measure():
    data = {}
    with fixture() as f, ThreadPoolExecutor(max_workers=6) as pool:
        for stage in STEPS:
            snap = f(stage)
            jobs = [pool.submit(f, "render:" + key) for key in IDS * 2]
            rows = {}
            for key, first, second in zip(IDS, jobs[:5], jobs[5:], strict=True):
                record = first.result()
                theme = record["theme"]
                template = record["template"]
                obs = [read(record, key), read(second.result(), key)]
                rows[key] = {"cart": snap["items"][key], "pages": obs}
            data[stage] = rows
            if stage == "shipping":
                for cmd, amount in (("packing:on", 2200), ("packing:off", 0)):
                    require(f(cmd) == {"fee": amount})
                    raw, detail, quote, cart = pool.map(
                        f, ["page:11", "detail:11", "quote:11", "cart:11"]
                    )
                    require(
                        cart["fee"] == amount and previous.summary(quote, "11") == cart
                    )
                    require(detail["sku"] == cart["sku"] and isinstance(raw, bytes))
                    data[cmd] = {
                        "cart": cart,
                        "text": hint(raw, [11, "LEAD-B", 100000], "auto")[2],
                        "raw": digest(raw),
                    }
            print(
                stage,
                rows["11"]["pages"][0]["prices"],
                rows["11"]["pages"][0]["bytes"],
                flush=True,
            )
        require(f("page:15") is None)
    return {"theme": theme, "template": template, "phases": data, "orders": 0}


def analyze(data):
    baseline = json.loads(previous.REPORT.read_bytes())
    previous.grade(baseline)
    require(
        data["orders"] == 0
        and data["theme"] == "ipsum"
        and data["template"] == "template-canvas.php"
    )
    phases = data["phases"]
    counts = Counter()
    signals = ("raw", "masked", "text", "prices")
    stats = {m: Counter() for m in signals}
    for key in IDS:
        last = None
        last_page = None
        checked = {s: None for s in signals}
        for stage in STEPS:
            row = phases[stage][key]
            cart = row["cart"]
            require(
                cart == baseline["phases"][stage]["checks"][key]["explicit"]
                and len(row["pages"]) == 2
            )
            under = cart["total"] <= 100000
            falls = last is not None and last > 100000 and under
            counts["drops"] += int(falls)
            for visit, page in enumerate(row["pages"]):
                require(
                    page["sku"] == cart["sku"] and page["prices"][-1] == cart["unit"]
                )
                require(
                    page["summary_calls"] == 1
                    and page["source"] == "text"
                    and page["estimate"] is None
                )
                require(
                    page["ld"] == 1
                    and page["shipping_details"] == 1
                    and page["ld_dest_kr"]
                    and page["ld_rates"] == 0
                )
                counts.update(
                    pages=1,
                    html_bytes=page["bytes"],
                    extra_text=page["extra_text"],
                    nonce=page["nonce_literals"],
                )
                for m in signals:
                    diff = not last_page or last_page[m] != page[m]
                    stats[m]["checks"] += int(diff)
                    stats[m]["changed_repeats"] += int(diff and visit == 1)
                    if diff and checked[m] is False and under:
                        if falls:
                            stats[m]["timely"] += 1
                        else:
                            stats[m]["late"] += 1
                    if diff:
                        checked[m] = under
                last_page = page
            last = cart["total"]
    on, off = (phases[k] for k in ("packing:on", "packing:off"))
    plain = phases["shipping"]["11"]
    require(on["cart"] == phases["fee"]["11"]["cart"] and off["cart"] == plain["cart"])
    require(on["text"] == off["text"] == plain["pages"][0]["text"])
    return {"counts": dict(counts), "signals": {k: dict(v) for k, v in stats.items()}}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--measure", action="store_true")
    if parser.parse_args().measure:
        result = measure()
        analyze(result)
        REPORT.write_text(json.dumps(result, indent=1) + "\n")
    print(json.dumps(analyze(json.loads(REPORT.read_bytes())), indent=2))
