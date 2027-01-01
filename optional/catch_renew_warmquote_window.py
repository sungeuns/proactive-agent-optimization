"""Confirm scheduled discount impressions before the merchant's actual UTC expiry."""

import json
import subprocess
import sys
import tempfile
import time
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from . import catch_renew_warmquote as lab
from .catch_renew_warmquote import codec, need, plug, qp, screen

OUT = lab.DATA.with_name("catch-renew-warmquote-window.json")
RULES = Path(__file__).with_suffix(".php")
STARTS = [1, 14, 23, 35, 42, 53, 62, 75, 81, 94]
PCT = [5, 8, 15, 7, 12, 10, 6, 14, 9, 11]
ARMS = ("html", "json", "table")
PHASES = tuple("poll" + str(i) for i in range(5))


def sources(origin, tick):
    edges = [-60]
    for i in STARTS:
        edges.extend([i, i + 1])
    edges.append(160)
    before = max(e for e in edges if e <= tick)
    after = min(e for e in edges if e > tick)
    return origin + before * 1000, origin + after * 1000


def worker(browser, run, d, base):
    for name in PHASES:
        qp.init(d / name, qp.encode(screen.CONFIG))
    for name in ARMS:
        codec.init(d / name, screen.CONFIG, 30)
    counts = {name: 0 for name in (*ARMS, *PHASES)}
    records = []
    for tick in [-1, *range(100)]:
        aim = base + tick * 1000 + 45
        time.sleep(max(0, (aim - screen.stamp()) / 1000))
        initial = tick == -1
        active = tick in STARTS
        scheduled = initial or active or tick - 1 in STARTS
        selected = [*PHASES] if initial else [PHASES[tick % 5]]
        if scheduled:
            selected.extend(ARMS)
        # The endpoint is fixed to 20 lab routes. The host assigns per-reader revisions.
        kind = "html" if tick % 2 else "json"
        sampled = screen.stamp()
        quote = run("quote", 1, kind)
        data = codec.extract(quote["body"], kind)
        page = run("page", 1, "html")["body"]
        visible = lab.public(page, True)
        received = screen.stamp()
        start, stop = sources(base, tick)
        show = {}
        status = {}
        for name in selected:
            counts[name] += 1
            frame = {**data, "rev": counts[name]}
            if name in ARMS:
                if name == "html":
                    frame = codec.extract(codec.markup(frame), "html")
                elif name == "json":
                    frame = codec.extract(qp.encode(frame), "json")
                elif name == "table":
                    frame = screen.frame(
                        {"units": [96000, 97000]},
                        {
                            "lines": [[2, None, visible - 97000], [1, None, 97000]],
                            "total": visible,
                        },
                        counts[name],
                        received,
                    )
                packet = {
                    "now": screen.stamp(),
                    "window": {
                        "start": start,
                        "stop": stop,
                        "sampled": sampled,
                        "frame": frame,
                    },
                }
                with closing(qp.connect(d / name)) as c:
                    outcome = codec.apply(c, qp.encode(packet))
            else:
                packet = {"now": screen.stamp(), "frame": frame}
                with closing(qp.connect(d / name)) as c:
                    outcome = qp.apply(c, qp.encode(packet))
            status[name] = outcome["status"]
            if outcome["entered"]:
                show[name] = outcome["inbox"]["local"]["basket_minor"]
        end = base + (tick + 1) * 1000
        display = screen.paint(
            browser, {"order": [*ARMS, PHASES[tick % 5]], "show": show, "closeAt": end}
        )
        acknowledged = screen.stamp()
        records.append(
            {
                "tick": tick,
                "sampled": sampled,
                "received": received,
                "ack": acknowledged,
                "quote": quote["body"].decode(),
                "page": page.decode(),
                "status": status,
                "show": show,
                "view": display,
            }
        )
        if initial or scheduled or show:
            print(
                tick,
                visible,
                status,
                show,
                display["seen"],
                acknowledged - end,
                flush=True,
            )
    return records


def capture():
    config = {}
    with (
        patch.object(plug, "FIXTURE", RULES),
        lab.shop(True, config) as run,
        tempfile.TemporaryDirectory(dir=plug.ROOT / "artifacts") as folder,
        subprocess.Popen(
            ["node", str(screen.SCRIPT)], stdin=subprocess.PIPE, stdout=subprocess.PIPE
        ) as browser,
    ):
        try:
            version = json.loads(browser.stdout.readline())
            need(config["count"] == 10)
            for k in range(3):
                run("quote", 1, "json")
                run("page", 1, "html")
            base = config["base"] * 1000
            need(screen.stamp() < base - 1500)
            records = worker(browser, run, Path(folder), base)
        finally:
            browser.stdin.close()
            need(browser.wait(timeout=15) == 0)
    return {
        "site": config,
        "version": version,
        "script": plug.sha(RULES.read_bytes()),
        "records": records,
    }


PIN = "7f0a32889e28b3fe9fc806d2757e47170f40d97b73fbd6697014ac4630ffae1f"


def frozen():
    raw = OUT.read_bytes()
    need(plug.sha(raw) == PIN)
    return json.loads(raw)


def stream(data):
    base = data["site"]["base"] * 1000
    seq = 0
    for sample in data["records"]:
        tick = sample["tick"]
        if tick == -1 or tick in STARTS or tick - 1 in STARTS:
            seq += 1
            quote = codec.extract(
                sample["quote"].encode(), "html" if tick % 2 else "json"
            )
            start, stop = sources(base, tick)
            yield {
                "now": sample["received"],
                "window": {
                    "start": start,
                    "sampled": sample["sampled"],
                    "stop": stop,
                    "frame": {**quote, "rev": seq},
                },
            }


def score(data):
    need(data["script"] == plug.sha(RULES.read_bytes()) and data["site"]["count"] == 10)
    base = data["site"]["base"] * 1000
    profiles = {name: qp.initialize(screen.CONFIG) for name in PHASES}
    states = {name: codec.initialize(screen.CONFIG, 30) for name in ARMS}
    totals = {
        name: {"count": 0, "hit": 0, "wrong": 0, "late": 0} for name in (*ARMS, *PHASES)
    }
    ages = []
    for tick, row in zip(range(-1, 100), data["records"], strict=True):
        need(row["tick"] == tick)
        due = tick in STARTS
        low = 289000 - 1920 * PCT[STARTS.index(tick)] if due else 289000
        q = codec.extract(row["quote"].encode(), "html" if tick % 2 else "json")
        price = q["quote"]["basket_minor"]
        table = lab.public(row["page"].encode(), True)
        need(q["rev"] == 1 and price == table == low)
        need(
            base + tick * 1000
            <= row["sampled"]
            <= q["at"]
            <= row["received"]
            <= row["ack"]
        )
        need(row["view"]["foreground"] == "visible")
        end = base + (tick + 1) * 1000
        selected = list(PHASES) if tick == -1 else [PHASES[tick % 5]]
        if tick == -1 or due or tick - 1 in STARTS:
            selected.extend(ARMS)
        want = {}
        decision = {}
        for name in selected:
            summary = totals[name]
            summary["count"] += 1
            f = {**q, "rev": summary["count"]}
            if name in states:
                if name == "table":
                    f = {**f, "at": row["received"], "until": row["received"] + 60000}
                start, stop = sources(base, tick)
                event = {
                    "now": row["received"],
                    "window": {
                        "start": start,
                        "sampled": row["sampled"],
                        "stop": stop,
                        "frame": f,
                    },
                }
                out = codec.step(states[name], qp.encode(event))
            else:
                out = qp.step(
                    profiles[name], qp.encode({"now": row["received"], "frame": f})
                )
            decision[name] = out["status"]
            if out["entered"]:
                want[name] = out["inbox"]["local"]["basket_minor"]
        need(want == row["show"] and decision == row["status"])
        if due:
            ages.append(row["ack"] - (end - 1000))
        for name, value in row["view"]["seen"].items():
            need(want[name] == value)
            totals[name]["hit"] += due and low == value and row["ack"] < end
            totals[name]["wrong"] += not due or low != value
            totals[name]["late"] += row["ack"] >= end
    return {"ages": ages, "checks": totals}


if __name__ == "__main__":
    if sys.argv[1:] == ["--record"]:
        need(not OUT.exists())
        raw = qp.encode(capture())
        with OUT.open("xb") as dst:
            dst.write(raw)
        print(plug.sha(raw))

    elif sys.argv[1:] == ["--live"]:
        print(score(capture()))
    elif not sys.argv[1:]:
        print(score(frozen()))
    else:
        sys.exit("unknown mode")
