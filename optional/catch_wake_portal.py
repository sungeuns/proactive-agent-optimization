"""Generate an offline Korean lab from verified screen, helper and fan-out receipts."""

import argparse
import hashlib
import re

from . import catch_wake_history as history
from . import catch_wake_share as share
from . import catch_wake_shop as shop
from .catch_finish_portal import b64
from .catch_kit import wake_app
from .lantern_forecast_trial import canonical
from .lantern_latch_pulse_http import ROOT, digest, need

PAGE = ROOT / "docs/catch-wake.ko.html"


def bundle():
    screen = shop.grade(shop.read())
    volumes = share.read()
    ledger = history.read()
    tables = {}
    for cap, group in ledger["caps"].items():
        doc = group["report"]
        data = {}
        for key, scenario in doc["scenarios"].items():
            data[key] = [
                [
                    scenario["arms"][method][metric] / scenario["weight"]
                    for metric in ("rescued", "attempts")
                ]
                for method in history.METHODS
            ]
        tables[cap] = {
            "baseline": doc["ordinary_first"],
            "eligible": doc["eligible"],
            "cases": data,
        }
    cases = {}
    for name, prices in shop.run.CASES:
        cells = screen["cases"][name]
        cases[name] = {
            "prices": prices,
            "eligible": cells[shop.ARMS[0]]["eligible"],
            "runs": [
                [cells[key][metric] for metric in ("visit", "timely", "ms", "ticket")]
                for key in shop.ARMS
            ],
        }
    stats = [
        [
            screen["methods"][key][metric]
            for metric in ("timely", "eligible", "entry_5s", "bytes")
        ]
        for key in shop.ARMS
    ]
    traffic = []
    for count in share.COUNTS:
        rows = [t["summary"][str(count)] for t in volumes["trials"]]
        need(
            len({r["bytes"] for r in rows}) == 1
            and all(len(r["claim_latency_ms"]) == 13 and r["late"] == 0 for r in rows)
        )
        traffic.append([count, rows[0]["bytes"], rows[0]["journals"]])
    app = wake_app()
    files = {"app": ["OfferWatch-Wake.pyz", b64(app)]}
    for key, source in (("guide", "wake"), ("mcp", "wake-mcp"), ("cart", "finish")):
        path = ROOT / ("pilot/catch-" + source + ".ko.md")
        files[key] = ["START-" + source.upper() + ".ko.md", b64(path.read_bytes())]
    return {
        "stats": stats,
        "cases": cases,
        "traffic": traffic,
        "history": tables,
        "downloads": files,
        "sha": digest(app),
        "size": len(app),
    }


def refresh(text):
    payload = b64(canonical(bundle()))
    text, n = re.subn('data-kit="[A-Za-z0-9+/=]+"', 'data-kit="' + payload + '"', text)
    need(n == 1)
    for tag in ("style", "script"):
        (body,) = re.findall("<" + tag + ">(.*?)</" + tag + ">", text, re.DOTALL)
        sha = b64(hashlib.sha256(body.encode()).digest())
        key = tag + "-src 'sha256-"
        text, n = re.subn(key + "[^']+'", key + sha + "'", text)
        need(n == 1)
    return text


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--refresh", action="store_true")
    args = cli.parse_args()
    raw = PAGE.read_bytes()
    current = refresh(raw.decode()).encode()
    if args.refresh and current != raw:
        need(PAGE.resolve() == PAGE)
        PAGE.write_bytes(current)
    need(PAGE.read_bytes() == current)
    print(len(current), digest(current))
