"""Standalone merchant study and local exercises. Always derive from audited input."""

import argparse
import base64
import hashlib
import re

from . import catch_kit as kit
from . import catch_signal as audit
from . import catch_signal_history as history
from .lantern_forecast_trial import canonical
from .lantern_latch_pulse_http import ROOT, digest, need

PAGE = ROOT / "docs/catch-signal.ko.html"
ORDERS = {
    "solo": ("cold-1", "poll-1", "event-1", "echo-1"),
    "ten": ("cold-10", "poll-10", "event-10", "echo-10"),
    "ready": ("poll-one", "poll-ready", "echo-one", "echo-ready"),
}


def b64(data):
    return base64.b64encode(data).decode("ascii")


def spot():
    table = history.read()["total"]
    columns = (
        "hours",
        "cold_posts",
        "stream_posts",
        "p50",
        "p95",
        "peak",
        "above_59",
        "above_167",
    )
    return {
        str(n): {k: table[str(n)][k] for k in columns}
        for n in sorted(history.SIZES + history.EXTRA)
    }


def delay_boundary(change, wave, score, frame):
    """First added millisecond that violates one immutable clock bound."""
    if not score["timely"]:
        return 0
    drop = wave["drop"]
    limit = min(drop["sale"], drop["saved"] + audit.audit.WINDOW)
    cutoff = limit - audit.audit.RESERVE
    ((started, _, _),) = frame["sends"]
    need(limit <= wave["start"] + audit.PERIOD)
    need(change["received"] <= change["watch"]["claimed_ms"] <= started)
    need(change["quote"]["start_before_ms"] == cutoff)
    need(score["margin_ms"] == limit - frame["clear"])
    claim = change["end"] * 1000 + audit.audit.WINDOW - audit.audit.RESERVE
    first_fail = min(
        claim - change["watch"]["claimed_ms"],
        cutoff - started,
        limit - frame["clear"],
    )
    need(0 < first_fail <= 1370)
    return first_fail


def summaries(doc, ready):
    result = audit.grade(doc, ready)
    meta = audit.audit.merchant(doc)
    by_clock = {record["saved"]: rev for rev, record in meta.items()}
    records = {
        label: audit.expand(device)["rounds"]
        for label, device in doc["devices"].items()
    }
    groups = result["groups"]
    frames = [audit.expand(wave["frames"]) for wave in doc["waves"]]
    for group, stats in groups.items():
        runs = []
        for j, wave in enumerate(doc["waves"]):
            saved = wave["drop"]["saved"]
            number = by_clock.get(saved)
            scores = wave["scores"]
            row = []
            for i in range(stats["opportunities"] // 12):
                label = f"{group}-{i}"
                updates = records[label][j]["changes"]
                current = next((x for x in updates if x["rev"] == number), None)
                status = "unpublished" if not number else "missing"
                received = None
                if current:
                    received = current["received"] - saved
                    last = (
                        current.get("quote")
                        or current.get("confirm")
                        or current["watch"]
                    )
                    status = "hold" if "hold" in current else last["status"]
                score = scores[label]
                boundary = delay_boundary(current, wave, score, frames[j][label])
                row.append(
                    {
                        **score,
                        "received": received,
                        "status": status,
                        "boundary": boundary,
                    }
                )
            need(sum(x["timely"] for x in row) == stats["counts"][j])
            runs.append(row)
        stats["runs"] = runs
    return result


def bundle():
    downloads = {}
    for key, ext, body in (
        ("app", "pyz", kit.signal_app()),
        ("zip", "zip", kit.signal_starter()),
    ):
        downloads[key] = {
            "name": f"OfferWatch-Signal.{ext}",
            "size": len(body),
            "sha": digest(body),
            "data": b64(body),
        }
    return {
        "downloads": downloads,
        "orders": ORDERS,
        "example": kit.signal_examples()["Store.jsonl"].decode("ascii"),
        "spot": spot(),
        "initial": summaries(audit.read(False), False),
        "staged": summaries(audit.read(True), True),
    }


def refresh(text, content=None):
    if content is None:
        content = bundle()
    payload = b64(canonical(content))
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
