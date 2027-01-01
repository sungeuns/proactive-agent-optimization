"""Offline three-policy Chromium replay from the pinned WooCommerce observations."""

import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from tools import offerwatch_catch_inbox as inbox
from tools import offerwatch_catch_preview as preview

from . import catch_preview as prior
from .lantern_forecast_trial import canonical
from .lantern_latch_pulse_http import ROOT, digest, need

FILE = ROOT / "results/measured/catch-card.json"
PLAN = ROOT / "research/catch-card-plan.ko.md"
PLAN_SHA = "adc7030fdcc3c0c504f22a29bd76918885bc551721983a1d27316c2990a41d68"
HOST = ROOT / "docs/catch-surface.js"
SCRIPT = ROOT / "optional/catch_card_run.cjs"
FORMS = ("html", "json", "table", "run")
POLICIES = ("before", "after", "surface")
ARMS = tuple(f"{k}_{p}" for p in FORMS for k in POLICIES)
CASES = {
    "direct": "direct",
    "hidden": "hidden",
    "before_send": "final_crash",
    "hidden_before": "hidden_crash",
    "no_ack": "no_ack",
    "hidden_no_ack": "hidden_no_ack",
    "owner_before": "direct",
    "owner_after": "direct",
    "equal": "equal",
    "shipping": "shipping",
    "withdrawn": "withdrawn",
    "late": "late",
}
SKU = prior.SKU


def sources():
    need(digest(PLAN.read_bytes()) == PLAN_SHA)
    return {
        "plan": PLAN_SHA,
        "fixture": prior.PIN,
        "source": digest(canonical(prior.run.sources())),
        "runner": digest(Path(__file__).read_bytes()),
        "browser": digest(SCRIPT.read_bytes()),
        "host": digest(HOST.read_bytes()),
    }


def initialize(folder, row):
    first, _, last = row["steps"]
    at = last["edit"][1]["at"] // 1000
    start = first["edit"][1]["at"] // 1000
    t0 = at * 1000
    quote = last["visit"]["carts"][SKU][1] | {
        "at": t0 + 120,
        "end": t0 + 160,
        "until": t0 + 12000,
    }
    requests = []
    for form in FORMS:
        user = row["users"]["late_" + form]
        first_ticket = None
        for k, policy in enumerate(POLICIES):
            path = folder / (policy + "_" + form + ".db")
            for step, when, settings in ((first, start, user), (last, at, None)):
                data = step["visit"]["public"][1][form]
                result = prior.run.receive(path, form, when, data, settings)
                need(result["status"] == "stored")
            test = preview.peek(path, at, at)
            ticket = test if test["status"] == "review" else None
            if k:
                need(ticket == first_ticket)
            first_ticket = ticket
        watch = {name: user[name] for name in ("series", "sku", "cap", "stop")}
        requests.append(
            {
                "series": watch["series"],
                "sku": watch["sku"],
                "cap": watch["cap"],
                "observed": at,
                "sale": t0 + 12000,
                "firm": t0 + 5000,
                "consent": last["visit"]["consent"],
                "ticket": first_ticket,
                "quote": quote,
            }
        )
    return {"watch": watch, "requests": requests}


def emit(doc):
    sys.stdout.buffer.write(inbox.client.encode(doc) + b"\n")
    sys.stdout.buffer.flush()


def caller():
    """One independent agent process. No browser, approval cache or screen feedback."""
    epoch, requests, code = inbox.client.decode(sys.stdin.buffer.readline(65536))
    need(code in (0, 71, 72))
    at = requests[0]["observed"]
    ready = time.time_ns() // 1_000_000 - epoch
    ms = at * 1000 + ready
    now = ms // 1000
    offers = []
    for i, key in enumerate(ARMS):
        r = requests[i // 3]
        path = Path(key + ".db")
        if not r["consent"]:
            result = inbox.handle(path, "withdraw")["status"]
        else:
            check = preview.peek(path, now, at)
            if check["status"] == "empty":
                result = "empty"
            else:
                need(check == r["ticket"])
                if key.startswith("before_"):
                    result = preview.claim(path, **r, clock=lambda: ms)
                else:
                    result = preview.gate.check(
                        **{k: v for k, v in r.items() if k != "series"}, now=ms
                    )
        offers.append(result)
    emit({"ready": ready, "offers": offers})
    if code == 71:
        os._exit(code)
    raw = sys.stdin.buffer.readline(2048)
    if code == 72:
        need(raw == b"stop\n")
        os._exit(code)
    ack = inbox.client.decode(raw)
    need(len(ack) == len(ARMS))
    remaining = []
    for i, key in enumerate(ARMS):
        path = Path(key + ".db")
        if not key.startswith("before_") and ack[i] in ("shown", "duplicate"):
            need(offers[i] == "ready")
            need(inbox.handle(path, "take", now, at) == requests[i // 3]["ticket"])
        remaining.append(preview.peek(path, now, at)["status"])
    emit(remaining)


def measure():
    sig = sources()
    doc = prior.read()
    prior.grade(doc)
    rows = {row["case"]: row for row in doc["cases"]}
    with tempfile.TemporaryDirectory() as tmp:
        jobs = []
        for name, source in CASES.items():
            folder = Path(tmp) / name
            folder.mkdir(mode=0o700)
            jobs.append(
                {"name": name, "source": source, **initialize(folder, rows[source])}
            )
        cmd = ["node", str(SCRIPT), sys.executable, str(ROOT), tmp]
        proc = subprocess.run(
            cmd, input=canonical(jobs), stdout=subprocess.PIPE, timeout=200, check=True
        )
        observed = json.loads(proc.stdout)
    need(sig == sources() and "sources" not in observed)
    return observed | {"sources": sig}


if __name__ == "__main__":
    need(sys.argv[1:] == ["--measure"] and FILE.resolve() == FILE and not FILE.exists())
    buf = canonical(measure())
    with FILE.open("xb") as stream:
        stream.write(buf)
    print(len(buf), digest(buf))
