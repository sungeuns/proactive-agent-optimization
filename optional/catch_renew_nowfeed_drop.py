"""Fresh, timed shop with a private price-crossing filter before consulting a feed."""

import json
import os
import random
import subprocess
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from tools import offerwatch_renew_nowfeed_drop as pulse

from . import catch_renew_nowfeed as m
from .catch_renew_nowfeed import (
    CAP,
    CHANNEL,
    codec,
    fb,
    lab,
    need,
    plug,
    qp,
    rss,
    screen,
    wire,
)

DATA = m.DATA.with_name("catch-renew-nowfeed-drop.json")
POLL = ("poll0", "poll1", "poll2")
ALL = (*POLL, "blog", "hermes", "cheap", "private", "loss", "backup")
GAP = 1200


def commands():
    rng = random.Random(13993)
    return [None, *m.commands(), *[rng.choice(lab.PLAN) for _ in range(45)], 0]


class Clients:
    def __init__(self):
        self.clients = {k: wire.Buyer(CHANNEL, CAP) for k in ALL}
        self.drops = 0

    def select(self, t, note, scan, head):
        if not t:
            return dict.fromkeys(ALL, head)
        picked = {}
        if t > 129:
            return picked
        picked[POLL[t % 3]] = head
        if t % 3 == 0:
            picked["backup"] = head
        if note:
            self.drops += 1
            for k in m.HOSTS:
                item = scan[k]["row"]
                need(
                    item == head
                    and note["rev"] == item["rev"]
                    and note["amount"] == item["amount"]
                )
                picked[k] = item
            if note["amount"] <= CAP:
                picked["cheap"] = head
            if pulse.choose(note, CHANNEL, CAP):
                picked["private"] = head
                if self.drops % 5:
                    picked["loss"] = head
                    picked["backup"] = head
        return picked

    def accept(self, selected, amount):
        return {k: self.clients[k].accept(row, amount) for k, row in selected.items()}


def capture():
    m.HERE.mkdir(exist_ok=True, parents=True)
    history = wire.History(CHANNEL)
    clients = Clients()
    rows = []
    with (
        tempfile.TemporaryDirectory(dir=m.HERE) as d,
        m.shop() as run,
        rss.local() as site,
        ThreadPoolExecutor(max_workers=2) as pool,
        subprocess.Popen(
            ["node", "-e", m.browser_source()],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            env={**os.environ, "TMPDIR": d},
        ) as browser,
    ):
        try:
            version = json.loads(browser.stdout.readline())
            folder = Path(d) / "sub"
            m.init(folder)
            for _ in range(2):
                run("page", 1, "html")
                run("quote", 1)
            base = screen.stamp() + 200
            for t, pct in enumerate(commands()):
                target = base + t * GAP
                time.sleep(max(0, (target - screen.stamp()) / 1000))
                start = screen.stamp()
                if t:
                    event = run("save", lab.PLAN.index(pct) + 1)
                    need(event["body"] == b"ok|refresh")
                page = run("page", 1, "html")["body"]
                amount = lab.public(page, True)
                quote = run("quote", 1)["body"]
                q = codec.extract(quote, "json")
                need(amount == q["quote"]["basket_minor"])
                old = history.head
                new = history.record(q["at"], amount)
                note = pulse.hint(old, new) if new else None
                if new:
                    m.publish(site, new)
                ready = screen.stamp()
                scan = {}
                cursor = len(site.log)
                if note or not t:
                    # One public signal for all buyers, before local budget filtering.
                    if note:
                        note = wire.decode(qp.encode(note))
                    tasks = {
                        h: pool.submit(m.one, site, folder, h, "both", t == 0)
                        for h in m.HOSTS
                    }
                    scan = {h: r.result() for h, r in tasks.items()}
                inbox = screen.stamp()
                picked = clients.select(t, note, scan, history.head)
                verify = run("quote", 1)["body"] if picked else None
                total = (
                    codec.extract(verify, "json")["quote"]["basket_minor"]
                    if verify
                    else None
                )
                need(not picked or total == amount)
                fresh = screen.stamp()
                answers = clients.accept(picked, total)
                show = {k: total for k, v in answers.items() if v in ("return", "drop")}
                view = fb.paint(
                    browser,
                    {"order": list(show), "show": show, "closeAt": target + 1000},
                )
                ack = screen.stamp()
                fb.paint(browser, {"order": None})
                need(fb.paint(browser, {"order": None}) == {"after": {}})
                rows.append(
                    {
                        "t": t,
                        "start": start,
                        "source": quote.decode(),
                        "page": page.decode(),
                        "note": note,
                        "published": new,
                        "ready": ready,
                        "scan": scan,
                        "inbox": inbox,
                        "log": site.log[cursor:],
                        "verify": verify.decode() if verify else None,
                        "fresh": fresh,
                        "answer": answers,
                        "view": view,
                        "ack": ack,
                        "clear": screen.stamp(),
                    }
                )
                if show or t % 10 == 0 or ack - target >= 1000:
                    print(t, amount, list(view["seen"]), ack - target, flush=True)
        finally:
            browser.stdin.close()
            try:
                browser.wait(timeout=5)
            except subprocess.TimeoutExpired:
                browser.terminate()
                browser.wait(timeout=5)
    need(browser.returncode == 0)
    return {
        "base": base,
        "browser": version,
        "trial": rows,
        "tools": m.DIGESTS,
        "sources": m.sources(),
        "signal": plug.sha(Path(pulse.__file__).read_bytes()),
        "plugin": plug.ZIP,
    }


def keep():
    data = capture()
    path = m.HERE / ("drop-" + str(time.time_ns()) + ".json")
    with path.open("xb") as f:
        f.write(qp.encode(data) + b"\n")
    print(path.name, plug.sha(path.read_bytes()), flush=True)


def prices():
    return [289000 - 1920 * max(p or 0, 0) for p in commands()]


def score(data):
    from collections import Counter

    rows = data["trial"]
    need(
        data["tools"] == m.DIGESTS
        and data["sources"] == m.sources()
        and data["signal"] == plug.sha(Path(pulse.__file__).read_bytes())
        and data["plugin"] == plug.ZIP
    )
    clients = Clients()
    history = wire.History(CHANNEL)
    intervals = m.windows(prices())
    stats = {
        k: {
            "checks": [],
            "hits": [],
            "seen": [],
            "duplicate": [],
            "wrong": [],
            "late": [],
            "missing": [],
            "lag": [],
            "elapsed": [],
        }
        for k in ALL
    }
    previous = 0
    notes = {}
    for t, (row, value) in enumerate(zip(rows, prices(), strict=True)):
        target = data["base"] + GAP * t
        q = codec.extract(row["source"].encode(), "json")
        need(
            row["t"] == t
            and previous
            <= row["start"]
            <= q["at"]
            <= row["ready"]
            <= row["inbox"]
            <= row["fresh"]
            <= row["view"]["stamp"]
            <= row["ack"]
            <= row["clear"]
        )
        need(
            value
            == lab.public(row["page"].encode(), True)
            == q["quote"]["basket_minor"]
        )
        old = history.head
        pub = history.record(q["at"], value)
        note = pulse.hint(old, pub) if pub else None
        need(pub == row["published"] and note == row["note"])
        if note:
            notes[t] = len(qp.encode(note))
        head = history.head
        logs = Counter()
        scan = row["scan"]
        need(set(scan) == (set(m.HOSTS) if note or not t else set()))
        for k, item in scan.items():
            logs["/both/atom.xml"] += 1
            active = bool(t or k == "blog")
            need(item["ns"] > 0 and item["row"] == (head if active else None))
            links = ["both/" + wire.link(head, "both")] if active else []
            need(
                item["links"] == links
                and item["title"]
                == (
                    f"## {CHANNEL} revision {head['rev']}"
                    if active and k == "hermes"
                    else ""
                )
            )
            logs.update("/" + s for s in links)
        need(
            logs == Counter(p for p, status, n in row["log"] if status == 200 and n > 0)
            and sum(logs.values()) == len(row["log"])
        )
        selected = clients.select(t, note, scan, head)
        need(bool(selected) == (row["verify"] is not None))
        if selected:
            check = codec.extract(row["verify"].encode(), "json")
            need(
                value == check["quote"]["basket_minor"]
                and row["inbox"] <= check["at"] <= row["fresh"]
            )
        answer = clients.accept(selected, value)
        need(answer == row["answer"] and row["view"]["foreground"] == "visible")
        current = next(((a, b) for a, b in intervals if a <= t < b), None)
        visible = row["view"]["seen"]
        expected = {k for k, v in answer.items() if v in ("drop", "return")}
        need(visible.keys() <= expected)
        if t:
            for k in selected:
                stats[k]["checks"].append(t)
        for k in expected - visible.keys():
            stats[k]["missing"].append(t)
        for k, amount in visible.items():
            s = stats[k]
            if not current or amount != value:
                s["wrong"].append(t)
            elif row["ack"] >= min(rows[current[1]]["start"], target + 1000):
                s["late"].append(t)
            elif current[0] in s["hits"]:
                s["duplicate"].append(t)
            else:
                s["hits"].append(current[0])
                s["seen"].append(t)
                s["lag"].append(row["ack"] - rows[current[0]]["start"])
                s["elapsed"].append(row["ack"] - target)
        previous = row["clear"]
    return {
        "intervals": intervals,
        "stats": stats,
        "notes": notes,
        "revisions": history.head["rev"],
    }


def summary(data):
    s = score(data)
    return [
        len(s["intervals"]),
        s["revisions"],
        len(s["notes"]),
        sum(s["notes"].values()),
        {
            k: [
                len(v["checks"]),
                sum(t <= 84 for t in v["seen"]),
                len(v["hits"]),
                len(v["duplicate"]),
                len(v["wrong"]),
                len(v["late"]),
                len(v["missing"]),
            ]
            for k, v in s["stats"].items()
        },
    ]


PIN = "cc58c93258b1ba43e876994300a9583e5415e4002582d1ce9ec5a96a9aab3189"


def frozen():
    raw = DATA.read_bytes()
    need(plug.sha(raw) == PIN)
    return json.loads(raw)


if __name__ == "__main__":
    import sys

    need(sys.argv[1:] in ([], ["--live"]))
    print(json.dumps(summary(capture() if sys.argv[1:] else frozen())))
