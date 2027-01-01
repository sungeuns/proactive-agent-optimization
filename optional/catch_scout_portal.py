"""Build the standalone Korean comparison from the archived evidence and runnable CLI."""

import argparse
import hashlib
import re

from tools.offerwatch_catch_source_cli import sample

from . import catch_scout_history as history
from . import catch_scout_host as host
from . import catch_scout_shop as shop
from . import catch_scout_trial as trial
from .catch_finish_portal import b64
from .catch_kit import scout_app, source_app, sync_app
from .lantern_forecast_trial import canonical
from .lantern_latch_pulse_http import ROOT, digest, need

PAGE = ROOT / "docs/catch-scout.ko.html"


def merchant():
    app = source_app()
    examples = [
        sample(1767225600 + i * 60, fee) for i, fee in enumerate((4000, 7000, 4000))
    ]
    files = {
        "app": ["OfferWatch-Source.pyz", b64(app)],
        "example": ["Store.csv", b64(examples[0])],
    }
    for key, name in (("guide", "source"), ("cart", "source-cart")):
        path = ROOT / ("pilot/catch-" + name + ".ko.md")
        files[key] = ["START-" + name.upper() + ".ko.md", b64(path.read_bytes())]
    return {
        "sha": digest(app),
        "size": len(app),
        "downloads": files,
        "samples": [b64(row) for row in examples],
    }


def sync_kit():
    app = sync_app()
    guide = (ROOT / "pilot/catch-sync.ko.md").read_bytes()
    return {
        "sha": digest(app),
        "size": len(app),
        "downloads": {
            "app": ["OfferWatch-Sync.pyz", b64(app)],
            "guide": ["START-SYNC.ko.md", b64(guide)],
        },
    }


def bundle():
    screen = shop.grade(shop.read())
    cases = {}
    for key, prices in shop.run.CASES:
        rows = screen["cases"][key]
        runs = []
        for method in shop.ARMS:
            event = rows[method]
            passed = event["timely"]
            runs.append(
                {
                    "ms": event["ms"],
                    "timely": passed,
                    "entry": passed and event["cleared_from_entry_ms"] < 5000,
                    "arrival": event["from_entry_ms"],
                }
            )
        cases[key] = {
            "prices": prices,
            "eligible": rows[shop.ARMS[0]]["eligible"],
            "runs": runs,
        }
    stats = [
        {
            field: screen["methods"][key][field]
            for field in ("timely", "eligible", "entry_5s", "bytes")
        }
        for key in shop.ARMS
    ]
    h = history.read()
    tables = {}
    for cap, data in h["caps"].items():
        r = data["report"]
        tables[cap] = {
            "eligible": r["eligible"],
            "base": r["ordinary_first"],
            "fixed": r["trained_fixed"],
            "conditions": {
                condition: {
                    method: [
                        arm[metric] / arm["weight"]
                        for metric in ("rescued", "attempts", "signals")
                    ]
                    for method, arm in scenario["arms"].items()
                    if method
                    in {"private", "independent", "learned", r["trained_fixed"]}
                }
                for condition, scenario in r["scenarios"].items()
            },
        }
    app = scout_app()
    files = {"app": ["OfferWatch-Scout.pyz", b64(app)]}
    for key, source in (("guide", "scout"), ("host", "scout-host"), ("cart", "finish")):
        path = ROOT / ("pilot/catch-" + source + ".ko.md")
        files[key] = ["START-" + source.upper() + ".ko.md", b64(path.read_bytes())]
    trials = [trial.read(p)["summary"] for p in (trial.FILE, trial.REPEAT, trial.FINAL)]
    device = host.read()["checks"]["device"]
    need(device["existing"] == "fetch" and device["optout"] == "withdrawn")
    return {
        "source": merchant(),
        "sync": sync_kit(),
        "stats": stats,
        "cases": cases,
        "history": tables,
        "population": h["population"]["registrations"],
        "trials": trials,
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
