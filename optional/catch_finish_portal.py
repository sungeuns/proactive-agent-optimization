"""Bundle a verified offline demo, a runnable zipapp and two local guides."""

import argparse
import base64
import hashlib
import re

from . import catch_finish_history as history
from . import catch_finish_return as recovery
from . import catch_finish_shop as shop
from .catch_kit import finish_app
from .lantern_forecast_trial import canonical
from .lantern_latch_pulse_http import ROOT, digest, need

PAGE = ROOT / "docs/catch-finish.ko.html"


def b64(raw):
    return base64.b64encode(raw).decode("ascii")


def bundle():
    study = shop.grade(shop.read())
    groups = study["groups"]
    totals = study["methods"]
    cohort = history.read()
    rows = cohort["matched"]["immediate"]
    restored = recovery.read()
    need(restored["products"] == cohort["population"]["products"])
    need(restored["caps"]["100"]["eligible"] == cohort["population"]["claims"])
    app = finish_app()
    need(rows["all"]["product_visits"] == rows["target"]["product_visits"])
    return {
        "groups": [
            [
                [
                    groups[group][arm][k]
                    for k in ("timely", "eligible", "median_decision_ms")
                ]
                for arm in shop.ARMS
            ]
            for group in ("natural", "medium", "slow")
        ],
        "controls": sum(r["trials"] for r in groups["controls"].values()),
        "unwanted": sum(r["unwanted"] for r in totals.values()),
        "requests": [totals[k]["quotes"] for k in ("early", "only")],
        "products": cohort["population"]["products"],
        "prices": [rows[k]["prices"] for k in ("all", "target")],
        "visits": rows["target"]["product_visits"],
        "caps": restored["caps"],
        "parsed": restored["parsed"],
        "size": len(app),
        "sha": digest(app),
        "downloads": {
            "app": ["OfferWatch-Finish.pyz", b64(app)],
            "guide": [
                "START-FINISH.ko.md",
                b64((ROOT / "pilot/catch-finish.ko.md").read_bytes()),
            ],
            "mcp": [
                "START-FINISH-MCP.ko.md",
                b64((ROOT / "pilot/catch-finish-mcp.ko.md").read_bytes()),
            ],
        },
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
