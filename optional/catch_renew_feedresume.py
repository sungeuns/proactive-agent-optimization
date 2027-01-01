"""Crash a separate buyer process at a controlled boundary in a private WP fixture."""

import json
import os
import random
import re
import signal
import subprocess
import sys
import tempfile
import time
from contextlib import closing
from pathlib import Path

from tools import offerwatch_renew_feedresume as agent

from . import catch_renew_nowfeed as m
from .catch_renew_nowfeed import CAP, CHANNEL, codec, fb, lab, need, plug, qp, rss, wire

ROOT = m.ROOT
HERE = ROOT / "artifacts/ow-feedresume"
DATA = m.DATA.with_name("catch-renew-feedresume.json")
WORKER = "optional.catch_renew_feedresume_worker"
JS = Path(__file__).with_name("catch_renew_feedresume_screen.cjs")
PY = JS.with_name("catch_renew_feedresume_worker.py")
CUTS = ("read", "staged", "saved", "painted", "settled")
PATHS = {
    "same": [5],
    "lower": [9],
    "inside": [6, 5],
    "end": [0],
    "return": [0, 5],
    "other": [0, 9],
}
ARMS = ("scan", "latest", "price", "commit", "retry", "screen")
stamp = agent.stamp


def plan():
    cases = [(cut, k) for cut in CUTS for k in PATHS]
    random.Random(34319).shuffle(cases)
    return cases


def sources():
    return m.sources() | {
        p.name: plug.sha(p.read_bytes())
        for p in (PY, JS, Path(agent.__file__), Path(agent.qp.__file__))
    }


def head(server):
    raw = m.fetch(server, "/both/atom.xml")
    matched = re.search(rb'/(offer-[1-9][0-9]{0,14}\.html)"', raw)
    need(matched)
    article = m.fetch(server, "/both/" + matched[1].decode())
    row = wire.read(article)
    need(wire.atom(server.base + "both/", row) == raw)
    return row


def post(run, history, site, pct):
    start = stamp()
    event = run("save", lab.PLAN.index(pct) + 1)
    need(event["body"] == b"ok|refresh")
    page = run("page", 1, "html")["body"]
    q = codec.extract(run("quote", 1)["body"], "json")
    total = lab.public(page, True)
    need(q["quote"]["basket_minor"] == total)
    published = history.record(q["at"], total)
    if published:
        m.publish(site, published)
    return {
        "start": start,
        "pct": pct,
        "page": page.decode(),
        "q": q,
        "published": published,
        "ready": stamp(),
    }


def read(run, folder, site, first):
    start = stamp()
    cursor = len(site.log)
    scan = m.one(site, folder, "hermes", "both", first)
    now = head(site)
    need(scan["row"] in (None, now))
    fresh = codec.extract(run("quote", 1)["body"], "json")
    event = {"article": wire.article(now).decode(), "quote": fresh}
    return {
        "start": start,
        "scan": scan,
        "log": site.log[cursor:],
        "event": event,
        "ready": stamp(),
    }


def inspect(path):
    with closing(agent.connect(path, False)) as db:
        need(db.execute("PRAGMA quick_check").fetchall() == [("ok",)])
        return agent.load(db)


def choices(row, scan, old, result):
    if row["amount"] > CAP:
        return {}
    e = agent.episode(row, CAP)
    need(e)
    fresh = {"entry": e, "amount": row["amount"]}
    cards = {"latest": fresh}
    if scan["row"]:
        cards["scan"] = fresh
    if not old or not old["view"]["visible"].get("price"):
        cards["price"] = fresh
    if not old or old["state"]["row"]["rev"] < e:
        cards["commit"] = fresh
    if result["status"] == "pending":
        need(result["ticket"]["entry"] == e and result["amount"] == row["amount"])
        cards["retry"] = cards["screen"] = fresh
    return cards


def work(path, probe, begin, browser, old=None, cut=None):
    row = wire.read(probe["event"]["article"].encode())
    timeline = []
    result = None
    view = {"visible": {}}
    cards = {}
    process = subprocess.Popen(
        [sys.executable, "-B", "-S", "-m", WORKER, str(path)],
        cwd=ROOT,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
    )

    def write(msg):
        process.stdin.write(qp.encode(msg) + b"\n")
        process.stdin.flush()

    try:
        write(probe["event"])
        for stage in ("read", "staged", "saved", "offer", "settled"):
            message = json.loads(process.stdout.readline())
            need(message["point"] == stage)
            timeline.append(message)
            if stage == cut:
                process.kill()
                break
            if stage == "offer":
                result = message["result"]
                cards = choices(row, probe["scan"], old, result)
                view = fb.paint(
                    browser, {"cards": cards, "until": begin + 1500, "reset": False}
                )
                view["ack"] = stamp()
                if cut == "painted":
                    process.kill()
                    break
                seen = bool("screen" in view["visible"] or view["repeats"])
                write({"seen": seen})
                if not seen:
                    break
            else:
                write({})
        rc = process.wait(timeout=4)
        need(rc == (-signal.SIGKILL if cut else 0))
    finally:
        if process.poll() is None:
            process.kill()
            process.wait(timeout=4)
        process.stdin.close()
        process.stdout.close()
    db = inspect(path)
    need(fb.paint(browser, {"cards": None, "reset": False}) == {"clear": True})
    return {
        "start": begin,
        "probe": probe,
        "timeline": timeline,
        "cards": cards,
        "view": view,
        "code": rc,
        "state": db,
        "done": stamp(),
    }


def capture(cases=None):
    HERE.mkdir(exist_ok=True, parents=True)
    m.HERE.mkdir(exist_ok=True, parents=True)
    history = wire.History(CHANNEL)
    trials = []
    with (
        tempfile.TemporaryDirectory(dir=HERE) as tmp,
        m.shop() as run,
        rss.local() as site,
        subprocess.Popen(
            ["node", str(JS)],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            env={**os.environ, "TMPDIR": tmp},
        ) as browser,
    ):
        try:
            version = json.loads(browser.stdout.readline())
            folder = Path(tmp) / "sub"
            m.init(folder)
            run("page", 1, "html")
            run("quote", 1)
            for i, (cut, route) in enumerate(plan() if cases is None else cases):
                need(
                    fb.paint(browser, {"cards": None, "reset": True}) == {"clear": True}
                )
                path = Path(tmp) / (str(i) + ".db")
                base = post(run, history, site, 0)
                setup = read(run, folder, site, i == 0)
                initial = agent.apply(
                    path, "enroll", {"channel": CHANNEL, "cap": CAP, **setup["event"]}
                )
                need(initial == {"status": "registered"})
                start = stamp()
                first = post(run, history, site, 5)
                probe = read(run, folder, site, False)
                need(probe["scan"]["row"])
                lost = work(path, probe, start, browser, cut=cut)
                middle = [post(run, history, site, p) for p in PATHS[route]]
                start = stamp()
                probe = read(run, folder, site, False)
                back = work(path, probe, start, browser, old=lost)
                trials.append(
                    {
                        "cut": cut,
                        "route": route,
                        "base": base,
                        "setup": setup,
                        "first": first,
                        "lost": lost,
                        "middle": middle,
                        "back": back,
                    }
                )
                print(
                    i,
                    cut,
                    route,
                    lost["code"],
                    list(back["view"]["visible"]),
                    back["view"]["ack"] - start,
                    flush=True,
                )
            finish = post(run, history, site, 0)
        finally:
            browser.stdin.close()
            try:
                browser.wait(timeout=5)
            except subprocess.TimeoutExpired:
                browser.terminate()
                browser.wait(timeout=4)
    need(browser.returncode == 0)
    return {
        "browser": version,
        "sources": sources(),
        "tools": m.DIGESTS,
        "plugin": plug.ZIP,
        "trials": trials,
        "finish": finish,
    }


def keep():
    raw = qp.encode(capture()) + b"\n"
    path = HERE / ("sample-" + str(time.time_ns()) + ".json")
    with path.open("xb") as f:
        f.write(raw)
    print(path.name, plug.sha(raw), flush=True)


PIN = "6969d9ee73d32df7622f3713d5d51d3bf9c4619835bc5289d27eeb7a1338204a"


def frozen():
    raw = DATA.read_bytes()
    need(plug.sha(raw) == PIN)
    return json.loads(raw)


def score(data):
    from copy import deepcopy

    need(
        data["sources"] == sources()
        and data["tools"] == m.DIGESTS
        and data["plugin"] == plug.ZIP
    )
    history = wire.History(CHANNEL)
    cursor = last = 0
    opportunities = set()
    available = set()
    base = {"hits": [], "duplicate": [], "late": [], "wrong": [], "delay": []}
    stats = {k: deepcopy(base) for k in (*ARMS, "equal")}
    saved = 0

    def update(item, pct):
        nonlocal cursor
        q = item["q"]
        amount = 289000 - pct * 1920
        need(pct == item["pct"] and cursor <= item["start"] <= q["at"] <= item["ready"])
        need(
            lab.public(item["page"].encode(), True) == agent.qp.inspect(q)[1] == amount
        )
        need(history.record(q["at"], amount) == item["published"])
        cursor = item["ready"]
        return history.head

    def audit(probe):
        nonlocal last, cursor
        head = history.head
        rev = head["rev"]
        trigger = last and rev != last
        scan = probe["scan"]
        name = "both/" + wire.link(head, "both")
        need(scan["ns"] > 0 and scan["row"] == (head if trigger else None))
        need(scan["links"] == ([name] if trigger else []))
        need(scan["title"] == (f"## {CHANNEL} revision {rev}" if trigger else ""))
        paths = ["/both/atom.xml", "/" + name]
        need(
            [p for p, status, n in probe["log"] if status == 200 and n > 0]
            == (paths if trigger else [paths[0]]) + paths
            and len(probe["log"]) == 3 + int(bool(trigger))
        )
        event = probe["event"]
        need(wire.read(event["article"].encode()) == head)
        need(cursor <= probe["start"] <= event["quote"]["at"] <= probe["ready"])
        cursor = probe["ready"]
        last = rev
        return event

    for trial, (cut, route) in zip(data["trials"], plan(), strict=True):
        need((trial["cut"], trial["route"]) == (cut, route))
        update(trial["base"], 0)
        registration = audit(trial["setup"])
        s = agent.baseline({"channel": CHANNEL, "cap": CAP, **registration}, cursor)
        need(cursor <= trial["lost"]["start"] <= trial["first"]["start"])
        opening = update(trial["first"], 5)["rev"]
        opportunities.add(opening)
        shown = set()
        first = trial["lost"]
        for i, part in enumerate((first, trial["back"])):
            if i:
                for change, pct in zip(trial["middle"], PATHS[route], strict=True):
                    update(change, pct)
                need(cursor <= part["start"])
            probe = part["probe"]
            need(part["start"] <= probe["start"])
            event = audit(probe)
            row = history.head
            crossing = None
            if row["amount"] <= CAP:
                crossing = row["rev"] if i and route in ("other", "return") else opening
                need(agent.episode(row, CAP) == crossing)
                opportunities.add(crossing)
            stop = None if i else cut
            if crossing and stop not in ("read", "staged", "saved"):
                available.add(crossing)
            need(part["code"] == (0 if i else -signal.SIGKILL))
            line = part["timeline"]
            view = part["view"]
            points = ["read", "staged", "saved", "offer", "settled"]
            n = {"read": 1, "staged": 2, "saved": 3, "painted": 4, "settled": 5}.get(
                stop
            )
            if i:
                n = 5 if view["repeats"] or "screen" in view["visible"] else 4
            need([t["point"] for t in line] == points[:n])
            times = [cursor, *[t["at"] for t in line], part["done"]]
            need(times == sorted(times))
            need(all(t["result"] is None for t in line[:3]))
            if n >= 3:
                now = part["state"]["now"] if n < 5 else line[1]["at"]
                need(line[0]["at"] <= now <= line[1]["at"])
                result = agent.step(s, "check", event, now)
            if n >= 4:
                need(line[3]["result"] == result)
                cards = choices(row, probe["scan"], first if i else None, result)
                need(part["cards"] == cards)
                need(
                    line[3]["at"] <= view["stamp"] <= view["ack"] <= times[5]
                    and view["foreground"] == "visible"
                )
                repeats = [crossing] if "screen" in cards and crossing in shown else []
                need(view["repeats"] == repeats)
                saved += len(repeats)
                need(
                    view["visible"].keys() <= cards.keys()
                    and not (repeats and "screen" in view["visible"])
                )
                need(
                    view["committed"]
                    == ([crossing] if "screen" in view["visible"] else [])
                )
                shown.update(view["committed"])
                if n == 5:
                    need(view["ack"] <= part["state"]["now"] <= line[4]["at"])
                    need(
                        agent.step(s, "seen", result["ticket"], part["state"]["now"])
                        == line[4]["result"]
                    )
                observations = dict(view["visible"])
                if "latest" in observations and (
                    not i or first["view"]["visible"].get("latest") != row["amount"]
                ):
                    observations["equal"] = observations["latest"]
                for name, v in observations.items():
                    stat = stats[name]
                    lag = view["ack"] - part["start"]
                    if not crossing or v != row["amount"]:
                        stat["wrong"].append(row["rev"])
                    elif lag >= 1500:
                        stat["late"].append(crossing)
                    elif crossing in stat["hits"]:
                        stat["duplicate"].append(crossing)
                    else:
                        stat["hits"].append(crossing)
                        stat["delay"].append(lag)
            else:
                need(not part["cards"] and view == {"visible": {}})
            if n < 3:
                need(s["now"] <= part["state"]["now"] <= first["start"])
                s["now"] = part["state"]["now"]
            need(part["state"] == s)
            cursor = part["done"]
    update(data["finish"], 0)
    return {
        "opportunities": sorted(opportunities),
        "available": sorted(available),
        "stats": stats,
        "blocked": saved,
        "revisions": history.head["rev"],
    }


def summary(data):
    s = score(data)
    return [
        len(s["opportunities"]),
        len(s["available"]),
        s["blocked"],
        s["revisions"],
        {
            k: [len(v[p]) for p in ("hits", "duplicate", "wrong", "late")]
            for k, v in s["stats"].items()
        },
    ]


if __name__ == "__main__":
    need(sys.argv[1:] in ([], ["--live"]))
    print(json.dumps(summary(capture() if sys.argv[1:] else frozen())))
