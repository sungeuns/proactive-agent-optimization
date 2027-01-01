"""Move the local reservation across receiver startup and observed paint."""

import json
import os
import random
import signal
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path

from . import catch_renew_watchtray as t
from .catch_renew_watchtray import (
    CAP,
    CHANNEL,
    HERE,
    JS,
    ROOT,
    need,
    plug,
    qp,
    stamp,
    tray,
    ui,
    wait,
    wire,
    write,
)

ORIGIN = "4ebd6fdff9d2fc311ec1fce9a5142785fcd4ef183972c9d33de4f3d9e0fceb97"
DATA = t.DATA.with_name("catch-renew-watchtray-ready.json")
WORKER = "optional.catch_renew_watchtray_ready_worker"
PY = JS.with_name("catch_renew_watchtray_ready_worker.py")
MODES = ("start", "ready", "after")
STOPS = ("opening", "reserve", "paint", "finish")
PATHS = ("same", "lower", "inside")


def plan():
    tasks = [(k, s, r) for k in MODES for s in STOPS for r in PATHS]
    random.Random(34423).shuffle(tasks)
    return tasks


def inputs():
    raw = t.DATA.read_bytes()
    need(plug.sha(raw) == ORIGIN)
    data = json.loads(raw)
    need(data["sources"] == t.sources())
    return {
        v["route"]: v
        for v in data["trials"]
        if v["cut"] == "saved" and v["route"] in PATHS
    }


def move(probe, at):
    e = probe["event"]
    article = wire.read(e["article"].encode())
    # Immutable public articles keep the original issue time across fresh checks.
    need(article["at"] <= at)
    q = e["quote"]
    day = datetime.fromtimestamp(at // 1000, timezone.utc).date().isoformat()
    return {
        "article": wire.article(article).decode(),
        "quote": {
            **q,
            "at": at,
            "until": at + 60000,
            "quote": {**q["quote"], "day": day},
        },
    }


def launch(browser, path, probe, mode, stop):
    start = stamp()
    record = {"start": start, "events": []}
    with subprocess.Popen(
        [sys.executable, "-B", "-S", "-m", WORKER, str(path)],
        cwd=ROOT,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
    ) as child:

        def prepare():
            write(child, move(probe, stamp()))
            result = wait(child)
            need(result["phase"] == "prepared")
            record["events"].append(result)
            return result["view"]

        def save():
            write(child, {})
            saved = wait(child)
            need(saved["phase"] == "saved")
            record["events"].append(saved)

        try:
            if mode == "start":
                view = prepare()
                save()
            record["open"] = ui(browser, "open")
            if stop != "opening":
                if mode != "start":
                    view = prepare()
                    if mode == "ready":
                        save()
                if stop != "reserve":
                    record["seen"] = ui(browser, "paint", view=view)
                    record["ack"] = stamp()
                    if mode == "after" and stop != "paint":
                        save()
            if stop:
                child.kill()
            else:
                write(child, {})
            record["stop"] = ui(browser, "stop", force=bool(stop))
            record["exit"] = child.wait(timeout=5)
            need(record["exit"] == (-signal.SIGKILL if stop else 0))
        finally:
            if child.poll() is None:
                child.kill()
                child.wait(timeout=5)
    record["state"] = t.state(path)
    record["done"] = stamp()
    return record


def capture():
    HERE.mkdir(exist_ok=True, parents=True)
    data = inputs()
    pairs = []
    with (
        tempfile.TemporaryDirectory(dir=HERE) as tmp,
        subprocess.Popen(
            ["node", str(JS)],
            cwd=ROOT,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            env={**os.environ, "TMPDIR": tmp},
        ) as browser,
    ):
        try:
            for i, (mode, stop, route) in enumerate(plan()):
                path = Path(tmp) / (str(i) + ".db")
                source = data[route]
                tray.apply(
                    path,
                    "enroll",
                    {
                        "channel": CHANNEL,
                        "cap": CAP,
                        **move(source["setup"], stamp() - 100),
                    },
                )
                registered = t.state(path)
                first = launch(browser, path, source["lost"]["probe"], mode, stop)
                back = launch(browser, path, source["back"]["probe"], "ready", None)
                pairs.append(
                    {
                        "mode": mode,
                        "cut": stop,
                        "route": route,
                        "initial": registered,
                        "first": first,
                        "back": back,
                    }
                )
                print(
                    i,
                    mode,
                    stop,
                    route,
                    first.get("seen", {}).get("banner"),
                    back["seen"]["banner"],
                    flush=True,
                )
        finally:
            browser.stdin.close()
            try:
                browser.wait(timeout=6)
            except subprocess.TimeoutExpired:
                browser.terminate()
                browser.wait(timeout=4)
    need(browser.returncode == 0)
    return {"source": ORIGIN, "worker": plug.sha(PY.read_bytes()), "runs": pairs}


def keep():
    raw = qp.encode(capture()) + b"\n"
    path = HERE / ("ready-" + str(time.time_ns()) + ".json")
    with path.open("xb") as f:
        f.write(raw)
    print(path.name, plug.sha(raw), flush=True)


PIN = "d2f4da409b7184178128a80d1836f53d0e7688c0f9af1ed0d70d7f383b30d468"


def frozen():
    raw = DATA.read_bytes()
    need(plug.sha(raw) == PIN)
    return json.loads(raw)


def score(data):
    from copy import deepcopy

    need(data["source"] == ORIGIN and data["worker"] == plug.sha(PY.read_bytes()))
    rows = inputs()
    stats = {
        k: {
            "hits": 0,
            "duplicate": 0,
            "cards": 0,
            "interval": [],
            "late": 0,
            "missed": [],
        }
        for k in MODES
    }
    cursor = 0
    for run, case in zip(data["runs"], plan(), strict=True):
        mode, stop, route = case
        need(tuple(run[k] for k in ("mode", "cut", "route")) == case)
        sample = rows[route]
        initial = run["initial"]["watch"]
        event = move(sample["setup"], initial["at"])
        s = tray.initial({"channel": CHANNEL, "cap": CAP, **event}, initial["now"])
        need(s == run["initial"])
        alerts = cards = 0
        stat = stats[mode]
        for i, name in enumerate(("first", "back")):
            obs = run[name]
            causes = obs["events"]
            pre = not i and mode == "start"
            post = not i and mode == "after"
            prepared = i or stop != "opening" or pre
            saved = prepared and (not post or stop == "finish")
            need(
                [e["phase"] for e in causes]
                == (
                    ["prepared", "saved"] if saved else ["prepared"] if prepared else []
                )
            )
            need(cursor <= obs["start"])
            opened = obs["open"]["first"]
            t.check_screen(opened, {"status": "waiting"})
            line = [obs["start"]]
            if not pre:
                line.append(opened["stamp"])
            if prepared:
                first = causes[0]
                view = first["view"]
                event = move(
                    sample["lost" if not i else "back"]["probe"], view["until"] - 60000
                )
                need(obs["start"] <= event["quote"]["at"] <= first["at"])
                candidate = deepcopy(s)
                now = obs["state"]["watch"]["now"] if saved else first["at"]
                need(event["quote"]["at"] <= now <= first["at"])
                need(tray.step(candidate, "check", event, now) == view)
                line.append(first["at"])
                if saved:
                    need(causes[1]["view"] == view)
                    if not post:
                        line.append(causes[1]["at"])
                    s = candidate
            if pre:
                line.append(opened["stamp"])
            if i or stop in ("paint", "finish"):
                t.check_screen(obs["seen"], view)
                line.extend([obs["seen"]["stamp"], obs["ack"]])
                if obs["ack"] >= min(obs["start"] + 2000, view["until"]):
                    stat["late"] += 1
                else:
                    alerts += int(obs["seen"]["banner"])
                    cards += int(obs["seen"]["shown"] is not None)
                if not i and saved:
                    stat["interval"].append(obs["ack"] - causes[1]["at"])
                if post and saved:
                    line.append(causes[1]["at"])
            else:
                need("seen" not in obs)
            line.extend([obs["stop"]["stamp"], obs["done"]])
            need(line == sorted(line) and s == obs["state"])
            need(
                obs["exit"] == (0 if i else -9)
                and obs["stop"]["signal"] == (None if i else "SIGKILL")
            )
            cursor = obs["done"]
        stat["hits"] += int(alerts > 0)
        stat["duplicate"] += max(0, alerts - 1)
        stat["cards"] += int(cards > 0)
        if not alerts:
            stat["missed"].append([stop, route])
    return stats


if __name__ == "__main__":
    import sys

    need(sys.argv[1:] in ([], ["--live"]))
    print(json.dumps(score(capture() if sys.argv[1:] else frozen())))
