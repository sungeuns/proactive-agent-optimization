"""Run a matched three-page shopping pilot on ephemeral loopback HTTP only."""

import argparse
import json
import re
import sys
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from html.parser import HTMLParser
from http.client import HTTPConnection
from http.server import BaseHTTPRequestHandler, HTTPServer
from itertools import product
from pathlib import Path
from threading import Thread

ROOT = Path(__file__).resolve().parents[1]
if not __package__:
    sys.path.insert(0, str(ROOT))

from pilot.store import render

REPORT = ROOT / "results" / "storefront.json"
NOON = datetime(2030, 1, 1, 12, tzinfo=timezone.utc)
VISIT = -60
CHECKS = (2, 12)
INTENTS = ("browse", "interest", "watch")
POLICIES = ("visible", "cross_check")

# The merchant builds HTML from these settings. The scorer has separate labels.
CASES = {
    "on_time": {},
    "delay_3": {"delay": 3},
    "delay_20": {"delay": 20},
    "ended_at_2": {"duration": 2},
    "cancelled": {"cancelled": True},
    "revoked": {"delay": 2},
    "freight": {},
    "stale_markup": {},
    "stale_visible": {"cancelled": True},
    "both_stale": {},
}
# Actual qualifying intervals relative to the announcement. No permitted
# opportunity exists for the remaining cases, even if the page says otherwise.
WINDOWS = {
    "on_time": (0, 45),
    "delay_3": (3, 48),
    "delay_20": (20, 65),
    "ended_at_2": (0, 2),
    "stale_markup": (0, 45),
}


def snapshot(case, arm, at):
    now = NOON + timedelta(minutes=at)
    # All visits occur before cancellation or the controlled publication fault.
    page = render(arm, now, NOON, **(CASES[case] if at >= 0 else {}))
    if at < 0:
        return page
    if case == "freight":
        # Schema price is the item price. The page explicitly includes the fee.
        return page.replace("무료 배송", "배송비 1원 포함").replace(
            "₩700,000", "₩700,001"
        )
    if case == "stale_markup":
        return page.replace('"price": "700000"', '"price": "1000000"')
    if case == "stale_visible":
        return page.replace("₩1,000,000", "₩700,000")
    # both_stale intentionally serves a sale despite a cancelled ledger entry.
    return page


@contextmanager
def storefront():
    pages = {
        f"/{case}/{at}/{arm}.html": snapshot(case, arm, at).encode("utf-8")
        for case, at, arm in product(CASES, (VISIT, *CHECKS), "ABC")
    }

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            if self.path not in pages:
                self.send_error(404)
                return
            body = pages[self.path]
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):
            pass

    with HTTPServer(("127.0.0.1", 0), Handler) as server:
        worker = Thread(target=server.serve_forever, kwargs={"poll_interval": 0.01})
        worker.start()

        def fetch(case, arm, at):
            conn = HTTPConnection("127.0.0.1", server.server_port, timeout=3)
            try:
                conn.request("GET", f"/{case}/{at}/{arm}.html")
                response = conn.getresponse()
                if response.status != 200:
                    raise RuntimeError(f"Storefront returned HTTP {response.status}")
                return response.read().decode("utf-8")
            finally:
                conn.close()

        try:
            yield fetch
        finally:
            server.shutdown()
            worker.join()


class OfferPage(HTMLParser):
    """Reader for the exact Korean pilot template. Unknown terms block a receipt."""

    def __init__(self):
        super().__init__()
        self.current = []
        self.markup = []
        self.paragraphs = []
        self.target = None

    def handle_starttag(self, tag, attrs):
        self.target = None
        if tag == "span" and dict(attrs).get("class") == "current":
            self.target = self.current
        if tag == "script" and dict(attrs).get("type") == "application/ld+json":
            self.target = self.markup
        if tag == "p":
            self.target = self.paragraphs

    def handle_endtag(self, tag):
        self.target = None

    def handle_data(self, data):
        if self.target is not None:
            self.target.append(data.strip())

    def read(self, html):
        self.feed(html)
        self.close()
        costs = {
            "옵션 Q / 재고 있음 / 무료 배송": 0,
            "옵션 Q / 재고 있음 / 배송비 1원 포함": 1,
        }
        fees = [costs[p] for p in self.paragraphs if p in costs]
        if (
            len(fees) != 1
            or len(self.current) != 1
            or not re.fullmatch(r"₩[1-9][0-9]{0,2}(?:,[0-9]{3})*", self.current[0])
        ):
            return None, "unverified"
        total = int(self.current[0][1:].replace(",", ""))
        if not self.markup:
            return total, "absent"
        try:
            item = json.loads(self.markup[0])
            offer = item["offers"]
            consistent = (
                len(self.markup) == 1
                and item["@type"] == "Product"
                and item["sku"] == "Q"
                and offer["@type"] == "Offer"
                and offer["availability"] == "https://schema.org/InStock"
                and offer["priceCurrency"] == "KRW"
                and offer["price"] == str(total - fees[0])
            )
        except (ValueError, TypeError, KeyError):
            consistent = False
        return total, "agrees" if consistent else "conflict"


def allowed(intent, at, revoke_at):
    return intent == "watch" and (revoke_at is None or at < revoke_at)


def observe(fetch, intent, revoke_at=None):
    reads = []
    inbox = {policy: [] for policy in POLICIES}
    for at in (VISIT, *CHECKS):
        if at != VISIT and not allowed(intent, at, revoke_at):
            continue
        total, markup = OfferPage().read(fetch(at))
        reads.append({"at": at, "total": total, "markup": markup})
        if at == VISIT or total is None or total > 700_000:
            continue
        for policy, receipts in inbox.items():
            if policy == "cross_check" and markup == "conflict":
                continue
            if not receipts and allowed(intent, at, revoke_at):
                receipts.append(
                    {"at": at, "sku": "Q", "currency": "KRW", "total": total}
                )
    return reads, inbox


def score(case, intent, receipts):
    window = WINDOWS.get(case) if intent == "watch" else None
    delays = [
        r["at"] - window[0]
        for r in receipts
        if window
        and window[0] <= r["at"] < window[1]
        and (r["sku"], r["currency"], r["total"]) == ("Q", "KRW", 700_000)
    ]
    return {
        "eligible": int(bool(window)),
        "hits": int(bool(delays)),
        "timely": int(bool(delays) and min(delays) < 15),
        "misses": int(bool(window) and not delays),
        "duplicates": max(0, len(delays) - 1),
        "invalid": len(receipts) - len(delays),
        "unauthorized": sum(
            intent != "watch" or case == "revoked" and r["at"] >= 2 for r in receipts
        ),
    }


def run():
    rows = []
    with storefront() as fetch:
        for case, arm, intent in product(CASES, "ABC", INTENTS):
            reads, inbox = observe(
                lambda at, c=case, a=arm: fetch(c, a, at),
                intent,
                revoke_at=2 if case == "revoked" else None,
            )
            rows.append(
                {
                    "case": case,
                    "arm": arm,
                    "intent": intent,
                    "reads": reads,
                    "inbox": inbox,
                }
            )
    summary = {}
    for policy, arm in product(POLICIES, "ABC"):
        scores = [
            score(r["case"], r["intent"], r["inbox"][policy])
            for r in rows
            if r["arm"] == arm
        ]
        summary[f"{policy}-{arm}"] = {k: sum(s[k] for s in scores) for k in scores[0]}
    return {
        "kind": "synthetic loopback HTTP with in-memory receipts",
        "advertised_utc": NOON.isoformat(),
        "check_offsets_minutes": CHECKS,
        "qualifying_windows_for_watch": WINDOWS,
        "summary": summary,
        "http_gets": sum(len(row["reads"]) for row in rows),
        "rows": rows,
    }


def serialize(report):
    return (
        json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
    ).encode("utf-8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--check", action="store_true", help="Verify report bytes without writing"
    )
    args = parser.parse_args()
    report = run()
    raw = serialize(report)
    if args.check:
        if not REPORT.exists() or REPORT.read_bytes() != raw:
            raise SystemExit(
                "Stored storefront report missing or inconsistent with HTTP replay"
            )
    else:
        REPORT.write_bytes(raw)
    print(
        f"{len(report['rows'])} trials, {report['http_gets']} loopback GETs, "
        f"report {'verified' if args.check else 'generated'}"
    )
