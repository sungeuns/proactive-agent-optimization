"""Lab-only post-save quote with a separate fresh process as a negative control."""

import json
import subprocess
import sys
import tempfile
import time
from contextlib import closing
from pathlib import Path

from tools import offerwatch_renew_quotepulse as qp

from . import catch_renew_quotepulse_plugin as plug
from .catch_renew_quotepulse_screen import (
    CAP,
    CONFIG,
    PLAN,
    SCRIPT,
    frame,
    need,
    paint,
    stamp,
)

WINDOW = 500
OUT = plug.OUT.with_name("catch-renew-quotepulse-fast.json")


EXTRA = [0, 23, 4, -6, 7, 18, 3, 21, 0, 8, 0, 17]
NEW = plug.OUT.with_name("catch-renew-quotepulse-refresh.json")


def trial(browser, tmp, enabled, refresh):
    path = tmp / str(int(enabled))
    qp.init(path, qp.encode(CONFIG))
    samples = []
    previous = 0
    with plug.shop(True, True) as run:
        need(run("configure", enabled))
        for i, pct in enumerate(PLAN + EXTRA if refresh else PLAN, 1):
            start = time.monotonic_ns()
            report, row = run(
                "refresh" if refresh else "immediate",
                [int(bool(pct)), 1 if pct < 0 else 2, abs(pct) or 10, int(enabled)],
            )
            events, *versions, t0 = report
            before = time.monotonic_ns()
            need(events == {"rule": 1, "product": 0} and start <= t0 <= before)
            deadline = stamp() + WINDOW - (before - t0) // 1000000
            with closing(qp.connect(path)) as db:
                dirty = qp.apply(
                    db, qp.encode({"now": deadline - WINDOW, "dirty": "rule"})
                )
                need(not dirty["inbox"] and dirty["status"] == "refresh")
                row.pop("table")
                read = time.monotonic_ns()
                at = stamp()
                f = frame(row, row["cart"], i, at)
                result = qp.apply(db, qp.encode({"now": at, "frame": f}))
                need(result["status"] == ("baseline" if i == 1 else "confirmed"))
            text = f"{row['cart']['total']:,}원"
            copy = int(text[:-1].replace(",", ""))
            show = {"copy": copy} if previous > CAP >= copy else {}
            previous = copy
            if result["entered"]:
                show["agent"] = result["inbox"]["local"]["basket_minor"]
            order = ["copy", "agent"]
            view = paint(
                browser,
                {
                    "order": order[::-1] if enabled else order,
                    "show": show,
                    "closeAt": deadline,
                },
            )
            ack = time.monotonic_ns()
            ref = run("read", int(not enabled))["cart"]
            time.sleep(max(0, 0.6 - (time.monotonic_ns() - t0) / 1e9))
            view.update(paint(browser, {}))
            elapsed = [
                (v - t0) // 1000 for v in (before, read, ack, time.monotonic_ns())
            ]
            samples.append(
                {
                    "row": row,
                    "result": result,
                    "ref": ref,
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
                ref["total"],
                view["seen"],
                elapsed,
                flush=True,
            )
    return {"tables": enabled, "versions": versions, "samples": samples}


def collect(refresh=False):
    with (
        tempfile.TemporaryDirectory(dir=plug.ROOT / "artifacts") as tmp,
        subprocess.Popen(
            ["node", str(SCRIPT)], stdin=subprocess.PIPE, stdout=subprocess.PIPE
        ) as browser,
    ):
        try:
            engine = json.loads(browser.stdout.readline())
            shops = [trial(browser, Path(tmp), x, refresh) for x in (False, True)]
        finally:
            browser.stdin.close()
            need(browser.wait(timeout=30) == 0)
    return {
        "browser": engine,
        "script": plug.sha(SCRIPT.read_bytes()),
        "shops": shops,
        "plan": PLAN + EXTRA if refresh else PLAN,
        "cap": CAP,
    }


STALE = "14dedfeabc590e49dc288007a88a2307df89f3dedfb8bc6fe5b8c98c651db88d"
REFRESHED = "370b44ea5785fc1a149c45be1e9159d0286c8944574702f94096069fdd8ae94e"


def frozen(refresh):
    raw = (NEW if refresh else OUT).read_bytes()
    need(plug.sha(raw) == (REFRESHED if refresh else STALE))
    return json.loads(raw)


def score(samples, plan, prior=0):
    counts = {
        k: 0
        for k in (
            "mismatch",
            "due",
            "exact",
            "late",
            "mistimed",
            "wrongPrice",
            "residual",
        )
    }
    previous = prior
    timings = []
    for m, pct in zip(samples, plan, strict=True):
        truth = 289000 - 1920 * max(0, pct)
        need(m["ref"]["total"] == truth)
        value = m["row"]["cart"]["total"]
        counts["mismatch"] += truth != value
        due = prior > CAP >= truth
        counts["due"] += due
        before, read, ack, post = m["us"]
        need(0 <= before <= read <= ack <= post and post >= 600000)
        view = m["view"]
        need(view["foreground"] == "visible")
        counts["residual"] += bool(view["after"])
        expected = {"copy": value, "agent": value} if previous > CAP >= value else {}
        need(
            m["show"] == expected
            and all(expected.get(k) == v for k, v in view["seen"].items())
        )
        need(bool(m["result"]["entered"]) == bool(expected))
        shown = view["seen"].get("agent")
        need(shown == view["seen"].get("copy"))
        if shown is not None:
            if ack >= WINDOW * 1000:
                counts["late"] += 1
            else:
                counts["exact"] += due and shown == truth
                counts["mistimed"] += not due
                counts["wrongPrice"] += shown != truth
        if due:
            timings.append(ack)
        previous = value
        prior = truth
    return {**counts, "dueUs": timings}


def check(data, refresh):
    need(data["script"] == plug.sha(SCRIPT.read_bytes()))
    need(data["plan"] == (PLAN + EXTRA if refresh else PLAN) and data["cap"] == CAP)
    need([s["tables"] for s in data["shops"]] == [False, True])
    output = []
    for shop in data["shops"]:
        rows = shop["samples"]
        need(len(rows) == len(data["plan"]))
        pair = [score(rows[: len(PLAN)], PLAN)]
        if refresh:
            pair.append(
                score(rows[len(PLAN) :], EXTRA, rows[len(PLAN) - 1]["ref"]["total"])
            )
        output.append(pair)
    return output


def compare():
    from statistics import median

    from . import catch_renew_quotepulse_screen as screen

    fast = check(frozen(True), True)
    cold = screen.check(screen.frozen())
    recent = [v for s in fast for v in s[0]["dueUs"]]
    old = [v for s in cold for v in s[WINDOW]["ack_us"]]
    need(len(recent) == len(old))
    return {
        "stale": check(frozen(False), False),
        "refresh": fast,
        "coldMedianUs": median(old),
        "refreshMedianUs": median(recent),
        "ratio": round(median(old) / median(recent), 3),
        "range": [
            round(f(a / b for a, b in zip(old, recent, strict=True)), 3)
            for f in (min, max)
        ],
    }


if __name__ == "__main__":
    if sys.argv[1:] == ["--refresh"]:
        need(not NEW.exists())
        raw = qp.encode(collect(True))
        with NEW.open("xb") as fd:
            fd.write(raw)
        print(plug.sha(raw))
    elif sys.argv[1:] == ["--record"]:
        need(not OUT.exists())
        raw = qp.encode(collect())
        with OUT.open("xb") as fd:
            fd.write(raw)
        print(plug.sha(raw))

    elif sys.argv[1:] in (["--live"], ["--live-refresh"]):
        reload_rules = sys.argv[1:] == ["--live-refresh"]
        print(check(collect(reload_rules), reload_rules))
    elif not sys.argv[1:]:
        print(compare())
    else:
        sys.exit("unknown mode")
