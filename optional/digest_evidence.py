"""Rebuild the limited inputs and regrade the actual virtual screen traces."""

import json
from statistics import median

from pao.core import require
from tools import digest
from tools.basket_choice import verify_quote

from .digest_panel import (
    HIGH,
    KEYS,
    PLAN,
    RESULT,
    ROOT,
    SECONDS,
    SKU,
    group,
    layout,
    prices,
    publication,
)
from .inbox_lab import PIN
from .rule_evidence import screen_result
from .woo.rule_mail import wire

SAMPLE = ROOT / "examples/digest/measured.json"
BANDS = ("normal", "short", "full", "small", "extra")


def quote(row, name, price):
    require(row["sku"] == name and row["start"] <= row["end"])
    require(
        verify_quote(row["quote"], name, price, 10000, "required")
        == ("use", price - 10000)
    )


def audit(r, n):
    case = PLAN[n]
    mode, size, cap, pos, rank = case
    names, watch, cost, stated = group(case)
    cutoff = SECONDS * 1000 - 240
    require(r["case"] == list(case) and r["n"] == n and r["orders"] == 0)
    require(names[pos] == "UTC" and len(names) == size)
    if mode in BANDS[:4]:
        require(len(watch) == 4 and watch[rank] == SKU and stated == cost == 100000)
    require(watch == r["watch"])
    if mode.startswith("revoked"):
        require(r["revoked"] < 0)
        watch.remove(SKU)
    else:
        require(r["revoked"] is None)
    require(watch == r["active"])
    require(0 <= r["began"] <= r["released"] <= r["ready"] < cutoff)
    require(r["reset"] >= SECONDS * 1000 and r["reset"] <= r["after"]["start"])
    require(r["control"]["start"] >= 700 and r["control"]["end"] < SECONDS * 1000)
    quote(r["control"], SKU, cost)
    quote(r["after"], SKU, HIGH)
    current = prices(size, cost)
    expected = prices(size, stated)
    doc = publication(case, r["deadline"])
    require(doc["offers"] == [[name, expected[name]] for name in names])
    eligible = SKU in watch and cost == 100000
    result = {
        "band": mode if mode in BANDS else "extra",
        "case": r["case"],
        "eligible": eligible,
        "by": {},
    }
    require(all(k in KEYS for k, *_ in r["unknown"]))
    for field in ("calls", "receipts", "screens", "read", "sent"):
        require(set(r[field]) == set(KEYS))
    for i, k in enumerate(KEYS):
        sent = r["sent"][k]
        raw = r["read"][k]
        start, prepared, submitted, accepted, amount = sent
        require(r["ready"] <= start <= prepared <= submitted <= accepted)
        require(raw["ready"] < 0 and submitted <= raw["arrival"] <= raw["at"])
        fmt = layout(k)
        body = digest.render(doc, fmt)
        require(len(wire((i + n) % 8, body)) == amount == raw["inbox"] - 129)
        require(len(body) == raw["body"])
        terms = (
            digest.inspect(body, fmt, len(body) if k == "local" else cap)
            if k != "direct"
            else {}
        )
        require(list(terms) == names[: len(terms)])
        visible = {w: expected[w] for w in watch if w in terms}
        require(visible == raw["terms"] and len(terms) == raw["visible"])
        # A fixture has one possible approved price of 100000. Other watched
        # items have a known lower bound above the cap even after the coupon.
        require(all(current[w] > 110000 for w in watch if w != SKU))
        target = SKU if visible.get(SKU) == 100000 else None
        if k == "rescue" and target is None:
            target = next((w for w in watch if w not in terms), None)
        elif k == "direct":
            target = watch[0] if watch else None
        require(raw["candidate"] == target)
        calls = r["calls"][k]
        require(len(calls) == int(target is not None and raw["at"] < cutoff))
        commit = None
        if calls:
            (call,) = calls
            require(raw["at"] <= call["start"])
            quote(call, target, current[target])
            if call["end"] >= cutoff:
                require(call["status"] == "slow" and call["commit"] is None)
            else:
                good = target == SKU and eligible
                require(call["status"] == ("recorded" if good else "ineligible"))
                require(call["commit"] >= call["end"])
                if good:
                    commit = call["commit"]
        require(r["receipts"][k] == ([["UTC", 90000]] if commit is not None else []))
        request = r["screens"][k]["requested_ms"]
        if commit is not None and commit < cutoff:
            require(commit <= request < SECONDS * 1000)
        else:
            require(request is None)
        score, _ = screen_result(
            r, k, {"start": r["released"], "end": SECONDS * 1000, "eligible": eligible}
        )
        if score["brackets"]:
            require(request is not None and request <= score["brackets"][0]["by"])
        result["by"][k] = {
            "body": len(body),
            "mail": amount,
            "rows": len(terms),
            "found": int(SKU in visible),
            "read_ms": raw["at"] - submitted,
            "checks": len(calls),
            "saved": int(commit is not None),
            "confirmed": int(score["confirmed"]),
            "unknown": int(not score["coverage"]),
            "incorrect": int(
                score["outcome"]
                in ("incorrect", "duplicate", "early", "late", "unauthorized")
            ),
        }
    return result


def load():
    data = json.loads(RESULT.read_bytes())
    require(data["smtp"] == PIN and data["initial"] == prices(384, HIGH))
    require(
        data["versions"]
        == {
            "database": "11.8.6",
            "db_schema": "11.4.1",
            "php": "8.5.4",
            "timezone": "UTC",
            "woocommerce": "11.4.1",
            "wordpress": "7.2",
        }
    )
    require(len(data["rows"]) == len(PLAN))
    return [audit(row, n) for n, row in enumerate(data["rows"])]


def summary(rows):
    for band in BANDS:
        part = [r for r in rows if r["band"] == band]
        if not part:
            continue
        print(band, len(part), sum(row["eligible"] for row in part), "eligible")
        print(
            "method body mail visible_rows seen_target checks saved confirmed unknown bad median_ms"
        )
        for k in KEYS:
            arm = [r["by"][k] for r in part]
            print(
                k,
                arm[0]["body"],
                arm[0]["mail"],
                (min(b["rows"] for b in arm), max(b["rows"] for b in arm)),
                *(
                    sum(r[t] for r in arm)
                    for t in (
                        "found",
                        "checks",
                        "saved",
                        "confirmed",
                        "unknown",
                        "incorrect",
                    )
                ),
                median(r["read_ms"] for r in arm),
            )


if __name__ == "__main__":
    import argparse

    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--save", action="store_true")
    records = load()
    summary(records)
    if cli.parse_args().save:
        SAMPLE.write_text(json.dumps(records, separators=(",", ":")) + "\n")
