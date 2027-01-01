"""Real local cart, real browser and worker terminations, one trusted private subscription."""

import json
import os
import random
import select
import signal
import subprocess
import sys
import tempfile
import time
from contextlib import closing
from pathlib import Path

from tools import offerwatch_renew_watchtray as tray

from . import catch_renew_feedresume as control
from .catch_renew_feedresume import (
    CAP,
    CHANNEL,
    PATHS,
    ROOT,
    m,
    need,
    plug,
    qp,
    rss,
    stamp,
    wire,
)

HERE = ROOT / "artifacts/ow-watchtray"
DATA = m.DATA.with_name("catch-renew-watchtray.json")
JS = Path(__file__).with_name("catch_renew_watchtray_screen.cjs")
UI = ROOT / "docs/renew-watchtray.ko.html"
WORKER = "optional.catch_renew_watchtray_worker"
CUTS = ("staged", "saved", "paint", "dismiss", "retire")
DUE = 2000


def plan():
    cases = [(cut, k) for cut in CUTS for k in PATHS]
    random.Random(34419).shuffle(cases)
    return cases


def sources():
    files = [
        JS,
        UI,
        JS.with_name("catch_renew_watchtray_worker.py"),
        Path(tray.__file__),
        Path(control.__file__),
        Path(tray.base.__file__),
        Path(tray.base.qp.__file__),
    ]
    return m.sources() | {p.name: plug.sha(p.read_bytes()) for p in files}


def write(child, msg):
    child.stdin.write(qp.encode(msg) + b"\n")
    child.stdin.flush()


def wait(child):
    if not select.select([child.stdout], [], [], 10)[0]:
        raise TimeoutError("Local observer")
    return json.loads(child.stdout.readline())


def ui(browser, op, **kw):
    write(browser, {"op": op, **kw})
    return wait(browser)


def ask(child, op, data, stop=None):
    write(child, {"op": op, "data": data})
    steps = []
    for stage in ("staged", "saved", "ready"):
        rec = wait(child)
        need(rec["phase"] == stage)
        steps.append(rec)
        if stage == stop or stage == "ready":
            break
        write(child, {})
    return steps


def state(path):
    with closing(tray.connect(path)) as db:
        need(db.execute("PRAGMA quick_check").fetchall() == [("ok",)])
        return tray.load(db)


def visit(browser, path, run, site, folder, start, cut):
    record = {"start": start}
    with subprocess.Popen(
        [sys.executable, "-B", "-S", "-m", WORKER, str(path)],
        cwd=ROOT,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
    ) as child:
        try:
            record["open"] = ui(browser, "open")
            steps = record["status"] = ask(child, "status", {})
            status = steps[-1]["view"]
            if status == {"status": "retired"}:
                record["probe"] = None
                record["price"] = None
                view = status
            else:
                need(status == {"status": "waiting"})
                probe = record["probe"] = control.read(run, folder, site, False)
                if cut:
                    need(probe["scan"]["row"])
                record["price"] = ask(child, "check", probe["event"], cut)
                view = record["price"][-1]["view"]
            if view is not None:
                record["seen"] = ui(browser, "paint", view=view)
                record["ack"] = stamp()
                if cut in ("dismiss", "retire"):
                    click = record["click"] = ui(browser, "click", key=cut)
                    need(
                        click["action"] == cut
                        and click["status"] == "waiting"
                        and not click["priceText"]
                    )
                    data = tray.receipt(view) if cut == "dismiss" else {}
                    record["command"] = ask(child, cut, data)
                    result = record["command"][-1]["view"]
                    record["after"] = ui(browser, "paint", view=result)
            if cut:
                child.kill()
            else:
                write(child, {})
            record["stop"] = ui(browser, "stop", force=bool(cut))
            record["exit"] = child.wait(timeout=6)
            need(record["exit"] == (-signal.SIGKILL if cut else 0))
            if cut:
                need(record["stop"]["signal"] == "SIGKILL")
        finally:
            if child.poll() is None:
                child.kill()
                child.wait(timeout=5)
    record["state"] = state(path)
    record["done"] = stamp()
    return record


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
            cwd=ROOT,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            env={**os.environ, "TMPDIR": tmp},
        ) as browser,
    ):
        try:
            folder = Path(tmp) / "sub"
            m.init(folder)
            run("page", 1, "html")
            run("quote", 1)
            for i, (cut, route) in enumerate(plan() if cases is None else cases):
                path = Path(tmp) / (str(i) + ".db")
                base = control.post(run, history, site, 0)
                setup = control.read(run, folder, site, i == 0)
                initial = tray.apply(
                    path, "enroll", {"channel": CHANNEL, "cap": CAP, **setup["event"]}
                )
                need(initial == {"status": "waiting"})
                registered = state(path)
                start = stamp()
                first = control.post(run, history, site, 5)
                lost = visit(browser, path, run, site, folder, start, cut)
                middle = [control.post(run, history, site, p) for p in PATHS[route]]
                resumed = visit(browser, path, run, site, folder, stamp(), None)
                trials.append(
                    {
                        "cut": cut,
                        "route": route,
                        "base": base,
                        "setup": setup,
                        "registered": registered,
                        "first": first,
                        "lost": lost,
                        "middle": middle,
                        "back": resumed,
                    }
                )
                print(
                    i,
                    cut,
                    route,
                    lost.get("ack", start) - start,
                    resumed["seen"]["status"],
                    resumed["seen"]["banner"],
                    resumed["ack"] - resumed["start"],
                    flush=True,
                )
            finish = control.post(run, history, site, 0)
        finally:
            browser.stdin.close()
            try:
                browser.wait(timeout=5)
            except subprocess.TimeoutExpired:
                browser.terminate()
                browser.wait(timeout=4)
    need(browser.returncode == 0)
    return {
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


PIN = "4ebd6fdff9d2fc311ec1fce9a5142785fcd4ef183972c9d33de4f3d9e0fceb97"


def frozen():
    raw = DATA.read_bytes()
    need(plug.sha(raw) == PIN)
    return json.loads(raw)


def check_screen(observed, view, action=None):
    card = view["status"] == "card"
    need(
        observed["foreground"] == "visible"
        and observed["status"] == view["status"]
        and observed["action"] == action
    )
    need(observed["priceText"] == (f"{view['amount']:,}원" if card else ""))
    need(
        observed["shown"] == view.get("amount")
        and observed["banner"] == view.get("alert", False)
    )
    need(observed["alertText"] == ("새 할인 알림" if observed["banner"] else ""))


def score(data):
    from copy import deepcopy

    need(
        data["sources"] == sources()
        and data["tools"] == m.DIGESTS
        and data["plugin"] == plug.ZIP
    )
    history = wire.History(CHANNEL)
    cursor = last = 0
    all_ids, allowed, possible = set(), set(), set()
    cards = []
    banners = []
    missed = []
    quiet = []
    readings = 0

    def post(r, pct):
        nonlocal cursor
        need(r["pct"] == pct and cursor <= r["start"] <= r["q"]["at"] <= r["ready"])
        total = 289000 - 1920 * pct
        need(
            tray.base.qp.inspect(r["q"])[1]
            == total
            == m.lab.public(r["page"].encode(), True)
        )
        need(history.record(r["q"]["at"], total) == r["published"])
        cursor = r["ready"]
        return history.head["rev"]

    def probe(probe):
        nonlocal cursor, last, readings
        head = history.head
        rev = head["rev"]
        active = last > 0 and rev != last
        scan = probe["scan"]
        name = "both/" + wire.link(head, "both")
        need(scan["ns"] > 0 and scan["row"] == (head if active else None))
        need(scan["links"] == ([name] if active else []))
        need(scan["title"] == (f"## {CHANNEL} revision {rev}" if active else ""))
        paths = ["/both/atom.xml", "/" + name]
        need(
            [p for p, status, n in probe["log"] if status == 200 and n > 0]
            == (paths if active else [paths[0]]) + paths
            and len(probe["log"]) == 3 + int(active)
        )
        event = probe["event"]
        need(wire.read(event["article"].encode()) == head)
        need(cursor <= probe["start"] <= event["quote"]["at"] <= probe["ready"])
        cursor = probe["ready"]
        last = rev
        readings += 1
        return event

    def phases(steps, expected, stop=None):
        nonlocal cursor
        n = {"staged": 1, "saved": 2}.get(stop, 3)
        need([v["phase"] for v in steps] == ["staged", "saved", "ready"][:n])
        for item in steps:
            need(
                cursor <= item["at"]
                and item["view"] == (expected if item["phase"] == "ready" else None)
            )
            cursor = item["at"]

    for (cut, route), trial in zip(plan(), data["trials"], strict=True):
        need((trial["cut"], trial["route"]) == (cut, route))
        post(trial["base"], 0)
        enrollment = probe(trial["setup"])
        now = trial["registered"]["watch"]["now"]
        need(cursor <= now <= trial["lost"]["start"] <= trial["first"]["start"])
        state = tray.initial({"channel": CHANNEL, "cap": CAP, **enrollment}, now)
        need(trial["registered"] == state)
        first = post(trial["first"], 5)
        all_ids.add(first)
        allowed.add(first)
        for i, visit in enumerate([trial["lost"], trial["back"]]):
            if i:
                for update, pct in zip(trial["middle"], PATHS[route], strict=True):
                    post(update, pct)
                need(visit["start"] >= cursor)
            row = history.head
            entry = (
                (row["rev"] if i and route in ("return", "other") else first)
                if row["amount"] <= CAP
                else None
            )
            if entry is not None:
                need(entry == tray.base.episode(row, CAP))
                all_ids.add(entry)
                if state:
                    allowed.add(entry)
                if state and (i or cut not in ("staged", "saved")):
                    possible.add(entry)
            screen = visit["open"]["first"]
            need(max(cursor, visit["start"]) <= screen["stamp"])
            cursor = screen["stamp"]
            check_screen(screen, {"status": "waiting"})
            view = tray.step(state, "status", {}, cursor)
            phases(visit["status"], view)
            if not state:
                need(
                    i
                    and cut == "retire"
                    and visit["probe"] is None
                    and visit["price"] is None
                )
            else:
                event = probe(visit["probe"])
                candidate = deepcopy(state)
                price = visit["price"]
                if i or cut not in ("dismiss", "retire", "staged"):
                    point = visit["state"]["watch"]["now"]
                else:
                    point = price[0]["at"]
                need(cursor <= point <= price[0]["at"])
                view = tray.step(candidate, "check", event, point)
                phases(price, view, None if i else cut)
                if i or cut != "staged":
                    state = candidate
            if not i and cut in ("staged", "saved"):
                need("seen" not in visit and "ack" not in visit)
            else:
                seen = visit["seen"]
                need(cursor <= seen["stamp"] <= visit["ack"])
                cursor = visit["ack"]
                check_screen(seen, view)
                if seen["shown"]:
                    need(
                        view["entry"] == entry
                        and view["amount"] == row["amount"]
                        and entry in allowed
                    )
                    if cursor >= min(visit["start"] + DUE, view["until"]):
                        missed.append(entry)
                    else:
                        cards.append(entry)
                        if seen["banner"]:
                            banners.append(entry)
                        else:
                            quiet.append(entry)
                if not i and cut in ("dismiss", "retire"):
                    click = visit["click"]
                    need(cursor <= click["stamp"])
                    cursor = click["stamp"]
                    check_screen(click, {"status": "waiting"}, cut)
                    action = visit["command"]
                    when = (
                        visit["state"]["watch"]["now"]
                        if cut == "dismiss"
                        else action[0]["at"]
                    )
                    need(cursor <= when <= action[0]["at"])
                    result = tray.step(
                        state, cut, tray.receipt(view) if cut == "dismiss" else {}, when
                    )
                    phases(action, result)
                    need(cursor <= visit["after"]["stamp"])
                    cursor = visit["after"]["stamp"]
                    check_screen(visit["after"], result, cut)
            stop = visit["stop"]
            need(cursor <= stop["stamp"] <= visit["done"])
            need(
                stop["signal"] == (None if i else "SIGKILL")
                and stop["exit"] == (0 if i else None)
                and visit["exit"] == (0 if i else -9)
            )
            need(state.keys() == visit["state"].keys())
            if state and not i and cut == "dismiss":
                need(visit["state"]["watch"]["now"] == state["watch"]["now"])
            need(state == visit["state"])
            cursor = visit["done"]
    post(data["finish"], 0)
    return {
        "total": len(all_ids),
        "eligible": len(allowed),
        "reachable": len(possible),
        "cards": len(cards),
        "distinct": len(set(cards)),
        "banners": len(banners),
        "repeated_banners": len(banners) - len(set(banners)),
        "quiet": quiet,
        "card_only": sorted(set(cards) - set(banners)),
        "late": missed,
        "ended": sorted(allowed - possible),
        "reads": readings,
        "versions": history.head["rev"],
    }


if __name__ == "__main__":
    need(sys.argv[1:] in ([], ["--live"]))
    print(json.dumps(score(capture() if sys.argv[1:] else frozen())))
