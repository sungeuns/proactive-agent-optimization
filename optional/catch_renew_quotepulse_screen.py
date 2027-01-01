"""Hook-to-screen instrument. The display window is artificial and independent of quote validity."""

import json
import subprocess
import sys
import tempfile
import time
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path

from tools import offerwatch_renew_quotepulse as qp

from . import catch_renew_quotepulse_plugin as plug
from . import catch_renew_quotepulse_table as table
from .catch_renew_quotepulse_plugin import need

WINDOW = 1500
CAP = 280000
PLAN = [0, 4, 5, 5, 0, 16, -9, 6, 4, 9, 2, 14, 0, 19, 1, 1, 5, -15, 4, 13]
SCRIPT = Path(__file__).with_suffix(".cjs")
OUT = plug.OUT.with_name("catch-renew-quotepulse-screen.json")
CONTEXT = {"series": "Lab1", "terms": qp.TERMS}
PAIR = {"shop": "Lab", "skus": ["A", "B"]}
CONFIG = {
    **PAIR,
    **CONTEXT,
    "watches": [{"id": "local", "cap": CAP, "fee": 0, "repeat": True}],
}


def stamp():
    return time.time_ns() // 1000000


def frame(row, cart, seq, at):
    lines = [[k, v[0], v[2]] for k, v in zip(PAIR["skus"], cart["lines"], strict=True)]
    day = datetime.fromtimestamp(at // 1000, timezone.utc).date().isoformat()
    return {
        **CONTEXT,
        "rev": seq,
        "at": at,
        "until": at + 60000,
        "quote": {
            **PAIR,
            "day": day,
            "price_minor": row["units"],
            "lines": lines,
            "basket_minor": cart["total"],
        },
    }


def paint(browser, payload):
    browser.stdin.write(qp.encode(payload) + b"\n")
    browser.stdin.flush()
    return json.loads(browser.stdout.readline())


def predict(row, enabled, previous):
    key = [row["units"], row["html"]]
    total = row["cart"]["total"]
    text = f"{total:,}원"
    values = {
        "unit": table.single_html(row),
        "change": total if previous.get("key") != key else previous["change"],
        "copy": int(text[:-1].replace(",", "")),
    }
    if enabled:
        values["table"] = table.amount(row["surface"], row["html"], enabled=True)
    show = {k: v for k, v in values.items() if previous.get(k, 0) > CAP >= v}
    previous.update(values, key=key)
    return values, show


def trial(browser, tmp, enabled):
    path = tmp / str(int(enabled))
    qp.init(path, qp.encode(CONFIG))
    samples = []
    previous = {}
    with plug.shop(True, True) as run:
        need(run("configure", enabled))
        for i, pct in enumerate(PLAN, 1):
            start = time.monotonic_ns()
            events, *versions, t0 = run(
                "write", [int(bool(pct)), 1 if pct < 0 else 2, abs(pct) or 10]
            )
            before = time.monotonic_ns()
            need(events == {"rule": 1, "product": 0} and start <= t0 <= before)
            deadline = stamp() + WINDOW - (before - t0) // 1000000
            with closing(qp.connect(path)) as db:
                dirty = qp.apply(db, qp.encode({"now": stamp(), "dirty": "rule"}))
                need(not dirty["inbox"] and dirty["status"] == "refresh")
                row = run("read", int(enabled))
                row.pop("table")
                read = time.monotonic_ns()
                at = stamp()
                f = frame(row, row["cart"], i, at)
                result = qp.apply(db, qp.encode({"now": at, "frame": f}))
                need(result["status"] == ("baseline" if i == 1 else "confirmed"))
            values, show = predict(row, enabled, previous)
            if result["entered"]:
                show["agent"] = result["inbox"]["local"]["basket_minor"]
            order = [*values, "agent"]
            view = paint(
                browser,
                {
                    "order": order[::-1] if enabled else order,
                    "show": show,
                    "closeAt": deadline,
                },
            )
            ack = time.monotonic_ns()
            time.sleep(max(0, 1.6 - (ack - t0) / 1e9))
            view.update(paint(browser, {}))
            elapsed = [
                (v - t0) // 1000 for v in (before, read, ack, time.monotonic_ns())
            ]
            samples.append(
                {
                    "row": row,
                    "result": result,
                    "values": values,
                    "show": show,
                    "view": view,
                    "deadline": deadline,
                    "us": elapsed,
                }
            )
            print(
                enabled,
                i,
                row["cart"]["total"],
                show,
                view["seen"],
                elapsed,
                flush=True,
            )
    return {"tables": enabled, "versions": versions, "samples": samples}


def collect():
    with (
        tempfile.TemporaryDirectory(dir=plug.ROOT / "artifacts") as tmp,
        subprocess.Popen(
            ["node", str(SCRIPT)], stdin=subprocess.PIPE, stdout=subprocess.PIPE
        ) as browser,
    ):
        try:
            engine = json.loads(browser.stdout.readline())
            shops = [trial(browser, Path(tmp), x) for x in (False, True)]
        finally:
            browser.stdin.close()
            need(browser.wait(timeout=30) == 0)
    return {
        "browser": engine,
        "script": plug.sha(SCRIPT.read_bytes()),
        "shops": shops,
        "plan": PLAN,
        "cap": CAP,
    }


PIN = "80be0755f7bd80682f0f9f37af5c807c24b0b208b6767c46070b01b4fef1bfa4"


def frozen():
    raw = OUT.read_bytes()
    need(plug.sha(raw) == PIN)
    return json.loads(raw)


def score(shop, deadline):
    enabled = shop["tables"]
    previous = {}
    prior = 0
    state = qp.initialize(CONFIG)
    counts = {k: [0, 0, 0] for k in ("unit", "change", "copy", "agent")}
    if enabled:
        counts["table"] = [0, 0, 0]
    opportunities = []
    acks = []
    for i, (pct, m) in enumerate(zip(PLAN, shop["samples"], strict=True), 1):
        row = m["row"]
        truth = 289000 - 1920 * max(0, pct)
        need(
            row["cart"]["total"] == truth
            and bool(row["surface"]) == bool(enabled and pct)
        )
        due = prior > CAP >= truth
        prior = truth
        values, show = predict(row, enabled, previous)
        need(values == m["values"])
        # Reconstruct only the decision, not latency. Non-entries have no stored quote clock.
        trigger = m["deadline"] - WINDOW
        t = trigger + 1
        if "local" in m["result"]["inbox"]:
            t = m["result"]["inbox"]["local"]["until"] - 60000
            need(trigger < t <= m["view"]["stamp"])
        need(
            qp.step(state, qp.encode({"now": trigger, "dirty": "rule"}))["status"]
            == "refresh"
        )
        payload = frame(row, row["cart"], i, t)
        decision = qp.step(state, qp.encode({"now": t, "frame": payload}))
        need(decision == m["result"])
        if decision["entered"]:
            show["agent"] = decision["inbox"]["local"]["basket_minor"]
        need(show == m["show"])
        v = m["view"]
        need(v["foreground"] == "visible" and not v["after"])
        before, read, ack, after = m["us"]
        need(0 <= before <= read <= ack <= after and after >= WINDOW * 1000)
        need(all(show.get(k) == value for k, value in v["seen"].items()))
        if due:
            opportunities.append(i)
            acks.append(ack)
        for method, stats in counts.items():
            price = v["seen"].get(method)
            if price is None:
                continue
            if ack >= deadline * 1000:
                stats[2] += 1
            elif due and price == truth:
                stats[0] += 1
            else:
                stats[1] += 1
    return {"due": opportunities, "ack_us": acks, "hitFalseLate": counts}


def check(data):
    need(data["plan"] == PLAN and data["cap"] == CAP)
    need(data["script"] == plug.sha(SCRIPT.read_bytes()))
    need([s["tables"] for s in data["shops"]] == [False, True])
    return [{n: score(s, n) for n in (500, 750, 1000, 1500)} for s in data["shops"]]


if __name__ == "__main__":
    if sys.argv[1:] == ["--record"]:
        need(not OUT.exists())
        raw = qp.encode(collect())
        with OUT.open("xb") as fd:
            fd.write(raw)
        print(plug.sha(raw))

    elif sys.argv[1:] == ["--live"]:
        print(check(collect()))
    elif not sys.argv[1:]:
        print(check(frozen()))
    else:
        sys.exit("unknown mode")
