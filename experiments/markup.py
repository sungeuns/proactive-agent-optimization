"""Pair identical visible pages, adding only a Product/Offer script to B."""

import argparse
import json
import subprocess
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from functools import cache
from html.parser import HTMLParser
from itertools import product
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
REPORT = ROOT / "results" / "markup.json"
EPOCH = datetime(2030, 1, 1, tzinfo=timezone.utc)
LAYOUTS = {
    "stable": ("current", "배송 포함 총액"),
    "class": ("payable", "배송 포함 총액"),
    "relabel": ("payable", "최종 결제금액"),
}
READERS = ("blind", "selector", "label", "both_labels", "visible_first")
REPAIRS = ("page_copy", "catalog")
PHASES = range(0, 1200, 100)
DELAYS = (0, 15, 240, 900)

# Checkout ledger for the test region. Each pair is (exclusive end, payable
# total). None within a timeline means out of stock. The page never reads it.
NORMAL = [(600, 900000), (2400, 700000), (3600, 900000)]
FREIGHT = [(600, 900000), (2400, 710000), (3600, 900000)]
SOLD_OUT = [(600, 900000), (2400, None), (3600, 900000)]
REOPEN = [(600, 900000), (915, 700000), (2100, 900000), (2400, 690000), (3600, 900000)]
CHECKOUT = {
    "normal": NORMAL,
    "flash": [(600, 900000), (720, 700000), (3600, 900000)],
    "rollback": [(600, 900000), (915, 700000), (3600, 900000)],
    "reopen": REOPEN,
    "freight": FREIGHT,
    "undisclosed": NORMAL,
    "sold_out": SOLD_OUT,
    "unchanged": [(3600, 900000)],
    "stale_high": NORMAL,
    "stale_fee": FREIGHT,
    "stale_stock": SOLD_OUT,
    "stale_reopen": REOPEN,
    "page_lag": NORMAL,
    "both_stale": [(3600, 900000)],
    "interest": NORMAL,
    "browse": NORMAL,
    "revoked": NORMAL,
    "queued_stop": NORMAL,
    "lost_capture": NORMAL,
    "lost_ledger": None,
}


@dataclass(frozen=True)
class Offer:
    price: int = 680000
    shipping: int | None = 20000
    stock: bool = True
    end: int = 2400

    @property
    def expires(self):
        return (EPOCH + timedelta(seconds=self.end)).isoformat()


REGULAR = Offer(price=880000, end=3600)


def catalog(case, at):
    """Origin at read time. Withdrawal is a surprise even for a fresh read."""
    if not 600 <= at < 2400 or case in ("unchanged", "both_stale"):
        return REGULAR
    if case == "flash":
        return Offer(end=720) if at < 720 else REGULAR
    if case in ("rollback", "reopen", "stale_reopen") and at >= 915:
        if case != "rollback" and at >= 2100:
            return Offer(price=670000)
        return REGULAR
    if case in ("freight", "stale_fee"):
        return Offer(shipping=30000)
    if case in ("sold_out", "stale_stock"):
        return Offer(stock=False)
    if case == "undisclosed":
        return Offer(shipping=None)
    return Offer()


def publication(case, at, origin):
    """Apply publication faults independently to the visible page and script."""
    if not 600 <= at < 2400:
        return origin, origin
    if case == "stale_high":
        return origin, REGULAR
    if case in ("stale_fee", "stale_stock") or (case == "stale_reopen" and 915 <= at < 2100):
        return origin, Offer()
    if case == "page_lag":
        return REGULAR, origin
    if case == "both_stale":
        return Offer(), Offer()
    return origin, origin


def pages(layout, visible, structured):
    css, label = LAYOUTS[layout]
    total = "배송비 미정"
    fee = "미정"
    if visible.shipping is not None:
        fee = f"₩{visible.shipping:,}"
        total = f"₩{visible.price + visible.shipping:,}"
    stock = "재고 있음" if visible.stock else "품절"
    page = f"""<!doctype html><html lang="ko"><head><meta charset="utf-8">
<title>테스트 매트리스</title></head><body><main>
<h1>테스트 매트리스 퀸</h1><p>옵션 Q / {stock}</p>
<del>₩1,000,000</del><p>월 ₩58,334</p>
<p>배송 지역 KR / 통화 KRW / 상품가 ₩{visible.price:,} / 배송비 {fee}</p>
<p>{label} <span class="{css}">{total}</span></p>
<p>유효 기한 <time>{visible.expires}</time></p></main></body></html>"""
    offer = {
        "@type": "Offer",
        "price": str(structured.price),
        "priceCurrency": "KRW",
        "availability": "https://schema.org/" + ("InStock" if structured.stock else "OutOfStock"),
        "validThrough": structured.expires,
    }
    if structured.shipping is not None:
        offer["shippingDetails"] = {
            "@type": "OfferShippingDetails",
            "shippingDestination": {"@type": "DefinedRegion", "addressCountry": "KR"},
            "shippingRate": {
                "@type": "MonetaryAmount",
                "currency": "KRW",
                "value": str(structured.shipping),
            },
        }
    item = {
        "@context": "https://schema.org",
        "@type": "Product",
        "sku": "Q",
        "name": "테스트 매트리스 퀸",
        "offers": offer,
    }
    script = '<script type="application/ld+json">' + json.dumps(item) + "</script>"
    return page, page.replace("</head>", script + "</head>")


def quote(sku, currency, total, stock, expires):
    end = datetime.fromisoformat(expires) - EPOCH
    return {
        "sku": sku,
        "currency": currency,
        "total": total,
        "stock": stock,
        "valid_until": int(end.total_seconds()),
    }


class Reader(HTMLParser):
    """Extract only this fixture's vocabulary, with no access to case labels."""

    def __init__(self, html):
        super().__init__()
        self.structured = self.selector = self.label = self.both_labels = "unreadable"
        self.tag = self.css = self.previous = None
        self.feed(html)
        self.close()

    def handle_starttag(self, tag, attrs):
        self.tag, self.css = tag, dict(attrs).get("class")

    def handle_data(self, text):
        if self.tag == "script":
            item = json.loads(text)
            offer = item["offers"]
            fee = offer.get("shippingDetails", {}).get("shippingRate")
            total = None if fee is None else int(offer["price"]) + int(fee["value"])
            self.structured = quote(
                item["sku"],
                offer["priceCurrency"],
                total,
                offer["availability"] == "https://schema.org/InStock",
                offer["validThrough"],
            )
        elif self.tag == "p" and text.startswith("옵션 "):
            option, state = text.split(" / ")
            self.sku = option.split()[1]
            self.stock = state == "재고 있음"
        elif self.tag == "span":
            total = None if text == "배송비 미정" else int(text[1:].replace(",", ""))
            if self.css == "current":
                self.selector = total
            if self.previous == "배송 포함 총액":
                self.label = total
            if self.previous in ("배송 포함 총액", "최종 결제금액"):
                self.both_labels = total
        elif self.tag == "time":
            self.expires = text
        self.previous = text.strip()

    def handle_endtag(self, tag):
        self.tag = None

    def read(self, reader):
        if reader == "selector":
            value = self.selector
        elif reader in ("blind", "both_labels"):
            value = self.both_labels
        else:
            value = self.label
        visible = "unreadable"
        if value != "unreadable":
            visible = quote(self.sku, "KRW", value, self.stock, self.expires)
        if reader == "blind" or self.structured == "unreadable":
            return visible
        if reader == "visible_first" and visible != "unreadable":
            return visible
        return self.structured


@cache
def parse(layout, visible, structured):
    return tuple(Reader(html) for html in pages(layout, visible, structured))


def watch(case, layout, phase, reader, repair=None):
    windows, start = [], 0
    for end, total in CHECKOUT[case] or []:
        if total is not None:
            windows.append({"start": start, "end": end, "total": total})
        start = end
    checks = []
    for at in range(phase, 3600, 1200):
        origin = catalog(case, at)
        visible, structured = publication(case, at, origin)
        first, second = parse(layout, visible, structured)
        if repair:
            # Hold the visible HTML fixed. Regenerate B from a named source.
            first = second
            source = visible if repair == "page_copy" else origin
            _, second = parse(layout, visible, source)
        before = first.read(reader)
        after = second.read(reader)
        if case == "lost_capture" and not checks:
            after = None
            if repair:
                before = None
        checks.append({"at": at, "before": before, "after": after})
    return {
        "id": f"{case}.{layout}.{phase}",
        "sku": "Q",
        "currency": "KRW",
        "ceiling": 700000,
        "intent": case if case in ("browse", "interest") else "watch",
        "until": 3600,
        "revoked_at": {"revoked": 600, "queued_stop": 615}.get(case),
        "windows": None if CHECKOUT[case] is None else windows,
        "checks": checks,
    }


def replay(rows, delay):
    result = subprocess.run(
        ["node", "tools/replay.cjs", "--delay", str(delay), "-"],
        cwd=ROOT,
        input=json.dumps(rows, separators=(",", ":")),
        text=True,
        stdout=subprocess.PIPE,
        check=True,
    )
    return json.loads(result.stdout)


def sample():
    return [
        watch(case, layout, phase, "label")
        for case, layout, phase in (
            ("normal", "stable", 600),
            ("normal", "relabel", 600),
            ("stale_high", "stable", 600),
            ("stale_fee", "stable", 600),
            ("stale_reopen", "stable", 1000),
            ("rollback", "stable", 900),
            ("flash", "stable", 800),
            ("queued_stop", "stable", 600),
            ("sold_out", "class", 600),
            ("interest", "stable", 600),
            ("lost_capture", "stable", 600),
        )
    ]


def run():
    report = {
        "kind": "synthetic paired HTML, simulated display",
        "phases": list(PHASES),
        "layouts": list(LAYOUTS),
        "cases": list(CHECKOUT),
        "runs": {},
    }
    for run_name in (*READERS, *REPAIRS):
        repair = run_name if run_name in REPAIRS else None
        reader = "label" if repair else run_name
        rows = [
            watch(case, layout, phase, reader, repair)
            for case, layout, phase in product(CHECKOUT, LAYOUTS, PHASES)
        ]
        runs = {}
        for delay in DELAYS:
            scored = replay(rows, delay)
            details = scored.pop("details")
            runs[str(delay)] = scored
            if delay == 15:
                counts = {}
                for detail in details:
                    case = rows[detail["row"] - 1]["id"].split(".")[0]
                    outcome = detail["before"]["outcome"] + "/" + detail["after"]["outcome"]
                    cell = counts.setdefault(case, {})
                    cell[outcome] = cell.get(outcome, 0) + 1
                runs[str(delay)]["pairedOutcomesByCase"] = counts
        # The main clock lands exactly 15 s before an unannounced correction.
        # Test how much of that result survives a half-step offset.
        shifted = [
            watch(case, layout, phase + 50, reader, repair)
            for case, layout, phase in product(CHECKOUT, LAYOUTS, PHASES)
        ]
        sensitivity = replay(shifted, 15)
        sensitivity.pop("details")
        runs["15_shifted_50"] = sensitivity
        report["runs"][run_name] = runs
    return report


def serialize(report):
    return (json.dumps(report, sort_keys=True, indent=2) + "\n").encode()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--sample", action="store_true", help="Print replay JSON on stdout")
    mode.add_argument("--check", action="store_true", help="Compare with the stored report")
    args = parser.parse_args()
    if args.sample:
        print(json.dumps(sample(), indent=2))
    else:
        data = serialize(run())
        if args.check:
            if not REPORT.exists() or REPORT.read_bytes() != data:
                raise SystemExit("Stored paired markup report missing or inconsistent")
        else:
            REPORT.write_bytes(data)
        print(f"Markup replay {'verified' if args.check else 'generated'}")
