"""Local, timed replay of the same merchant edits as FeedBridge, using native CSV."""

import json
import os
import subprocess
import tempfile
import time
from contextlib import closing, contextmanager
from pathlib import Path
from unittest.mock import patch

from tools import offerwatch_renew_rulerelay as relay

from . import catch_renew_feedbridge as fb
from .catch_renew_feedbridge import codec, lab, need, plug, qp, screen

ROOT = plug.ROOT
DIR = ROOT / "artifacts/ow-rulerelay"
PHP = Path(__file__).with_suffix(".php")
DATA = plug.OUT.with_name("catch-renew-rulerelay.json")
SRC = ROOT / "tools/offerwatch_renew_rulerelay.cjs"
ENGINE = ROOT / "tools/offerwatch_renew_rulefeed.js"
CHANNEL = "Demo"
CONFIG = {
    "channel": CHANNEL,
    "product": 10,
    "count": 2,
    "offset": 540,
    "ttl": 6000,
    "shareAllTimes": True,
}


@contextmanager
def shop(cfg):
    body = lab.ROUTER.read_text()
    mark = "if($task==='save'||$task==='join'){"
    need(body.count(mark) == 1)
    extra = PHP.read_text().removeprefix("<?php")
    body = body.replace(mark, "if ($task==='check'){\n" + extra + "\n}\n" + mark)
    with tempfile.TemporaryDirectory(dir=DIR) as folder:
        path = Path(folder) / "router.php"
        path.write_text(body)
        with patch.object(lab, "ROUTER", path), fb.shop(cfg) as request:
            yield request


@contextmanager
def sender():
    with subprocess.Popen(
        ["node", str(SRC)], stdin=subprocess.PIPE, stdout=subprocess.PIPE
    ) as p:
        try:
            p.stdin.write(qp.encode(CONFIG) + b"\n")

            def push(source):
                need(source["product"] == CONFIG["product"])
                p.stdin.write(
                    qp.encode({"at": source["at"], "csv": source["csv"]}) + b"\n"
                )
                p.stdin.flush()
                raw = p.stdout.readline(65537)
                need(raw)
                return json.loads(raw)

            yield push
        finally:
            p.stdin.close()
            p.wait(timeout=6)
    need(p.returncode == 0)


def read(request, push):
    at = screen.stamp()
    native = request("check", 1)
    r = json.loads(native["body"])
    r.update(at=at, readNs=native["end"] - native["start"])
    packet = push(r)
    r["sent"] = screen.stamp()
    return r, packet


def smoke():
    cfg = {}
    with shop(cfg) as request, sender() as push:
        a, p = read(request, push)
        print(a["product"], a["us"], len(a["csv"]), len(p["windows"]), flush=True)
        need(len(p["windows"]) == 11)
        request("save", 3)
        b, q = read(request, push)
        need(p["windows"] != q["windows"])
        print(b["us"], len(b["csv"]), len(q["windows"]), flush=True)


POLL = tuple("poll" + str(i) for i in range(5))
ARMS = ("first", "saved", "periodic", "all", "loss", "hold", "relay", "text")
ALL = POLL + ARMS
OUTAGES = ((49, 61), (99, 116))


def dropped(t, intervals=OUTAGES):
    return t in fb.HIDDEN or any(a <= t < b for a, b in intervals)


def arrived(name, t):
    if t == -1:
        return True
    if name == "first":
        return False
    if name == "saved":
        return t in fb.EDITS and t not in fb.HIDDEN
    if name == "periodic":
        return t % 5 == 0
    if name == "all":
        return True
    if name == "loss":
        return t not in fb.HIDDEN
    return not dropped(t)


def prose(p):
    body = "".join(f"<p>{a} / {b}</p>" for a, b in p["windows"])
    return f"<article><h1>{p['channel']}</h1><p>{p['issued']} / {p['until']} / {p['changed']}</p>{body}</article>"


def parse(doc):
    need(doc.startswith("<article><h1>") and doc.endswith("</p></article>"))
    channel, details = doc[13:-14].split("</h1><p>")
    head, *rows = details.split("</p><p>")
    issued, until, changed = map(int, head.split(" / "))
    spans = [list(map(int, r.split(" / "))) for r in rows]
    obj = {
        "channel": channel,
        "issued": issued,
        "until": until,
        "changed": changed,
        "windows": spans,
    }
    need(prose(obj) == doc)
    return obj


class Agents:
    def __init__(self):
        self.plans = {
            k: relay.Watch(CHANNEL, retry=2000 if k in ("relay", "text") else 0)
            for k in ARMS
        }
        self.rev = dict.fromkeys(ALL, 0)
        self.cost = {k: [0, 0] for k in ALL}

    def choose(self, t, now, packet):
        chosen = {}
        states = {}
        for k in ALL:
            if k in POLL:
                why = (
                    "register"
                    if t == -1
                    else "interval"
                    if t % 5 == POLL.index(k)
                    else None
                )
            else:
                feed = packet if packet and arrived(k, t) else None
                if feed:
                    if k == "text":
                        wire = prose(feed).encode()
                        feed = parse(wire.decode())
                    else:
                        wire = qp.encode(feed)
                        feed = json.loads(wire)
                    self.cost[k][0] += 1
                    self.cost[k][1] += len(wire)
                status = self.plans[k].step(now, feed)
                why = status["why"]
                if k in ("relay", "hold", "text"):
                    states[k] = status
            if why and self.rev[k] < 31:
                chosen[k] = why
                self.rev[k] += 1
        return chosen, states


def browser_code():
    source = screen.SCRIPT.read_text()
    need(source.count("height:80px") == 1)
    return source.replace("height:80px", "height:46px")


def sources():
    return [
        plug.sha(p.read_bytes())
        for p in (
            PHP,
            fb.PHP,
            lab.ROUTER,
            screen.SCRIPT,
            ENGINE,
            SRC,
            Path(relay.__file__),
        )
    ]


def capture(agents=None):
    cfg = {}
    agents = agents or Agents()
    records = []
    DIR.mkdir(exist_ok=True, parents=True)
    with (
        shop(cfg) as request,
        sender() as push,
        tempfile.TemporaryDirectory(dir=DIR) as d,
        subprocess.Popen(
            ["node", "-e", browser_code()],
            env={**os.environ, "TMPDIR": d},
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
        ) as browser,
    ):
        try:
            version = json.loads(browser.stdout.readline())
            for k in agents.rev:
                qp.init(Path(d) / k, qp.encode(screen.CONFIG))
            for _ in range(2):
                request("quote", 1)
                request("page", 1)
            base = cfg["base"] * 1000
            need(screen.stamp() < base - 1500)
            for t in range(-1, 150):
                start = base + 1000 * t
                time.sleep(max(0, (start + 45 - screen.stamp()) / 1000))
                begin = screen.stamp()
                signal = None
                if t in fb.EDITS:
                    event = request("save", t // 10 + 1)
                    signal = [
                        event["onset"] - event["start"],
                        event["end"] - event["onset"],
                    ]
                native, packet = (
                    read(request, push)
                    if t == -1 or signal or t % 5 == 0
                    else (None, None)
                )
                now = screen.stamp()
                chosen, status = agents.choose(t, now, packet)
                kind = "html" if t % 2 else "json"
                raw = request("quote", 1, kind)["body"]
                q = codec.extract(raw, kind)
                page = request("page", 1, "html")["body"]
                value = fb.public(page)
                receive = screen.stamp()
                show = {}
                for k in chosen:
                    message = {"now": receive, "frame": {**q, "rev": agents.rev[k]}}
                    with closing(qp.connect(Path(d) / k)) as db:
                        state = qp.apply(db, qp.encode(message))
                    need(state["status"] in ("baseline", "confirmed"))
                    if state["entered"]:
                        show[k] = state["inbox"]["local"]["basket_minor"]
                view = fb.paint(
                    browser, {"order": list(show), "show": show, "closeAt": start + 980}
                )
                ack = screen.stamp()
                records.append(
                    {
                        "t": t,
                        "begin": begin,
                        "signal": signal,
                        "native": native,
                        "packet": packet,
                        "now": now,
                        "chosen": chosen,
                        "status": status,
                        "quote": raw.decode(),
                        "page": page.decode(),
                        "receive": receive,
                        "show": show,
                        "view": view,
                        "ack": ack,
                    }
                )
                if (
                    t % 10 == 0
                    or show
                    or signal
                    or ack >= start + 980
                    or value != q["quote"]["basket_minor"]
                ):
                    print(t, value, list(show), ack - start, flush=True)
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
        "plugin": plug.ZIP,
        "source": sources(),
        "records": records,
        "cost": agents.cost,
    }


def keep():
    result = capture()
    path = DIR / ("sample-" + str(time.time_ns()) + ".json")
    with path.open("xb") as file:
        file.write(qp.encode(result) + b"\n")
    print(path.name, plug.sha(path.read_bytes()), flush=True)


def score(data, agents=None):
    need(data["source"] == sources() and data["plugin"] == plug.ZIP)
    base = data["base"]
    agents = agents or Agents()
    states = {k: qp.initialize(screen.CONFIG) for k in agents.rev}
    stats = {
        k: {
            "reads": 0,
            "hits": [],
            "missed": [],
            "observed": [],
            "wrong": [],
            "late": [],
            "duplicates": [],
            "delay": [],
        }
        for k in agents.rev
    }
    with sender() as push:
        for t, r in zip(range(-1, 150), data["records"], strict=True):
            need(r["t"] == t)
            start = base + 1000 * t
            signal = r["signal"]
            need((t in fb.EDITS) == (signal is not None))
            if signal is not None:
                need(len(signal) == 2 and min(signal) > 0)
            p = r["packet"]
            if t == -1 or t in fb.EDITS or t % 5 == 0:
                source = r["native"]
                need(r["begin"] <= source["at"] <= source["sent"] <= r["now"])
                need(0 < source["us"] * 1000 < source["readNs"])
                need(push(source) == p)
            else:
                need(p is r["native"] is None)
            chosen, status = agents.choose(t, r["now"], p)
            if "text" in status:
                need(status["relay"] == status["text"])
            need(chosen == r["chosen"] and status == r["status"])
            value, entry, stop = fb.actual(t)
            q = codec.extract(r["quote"].encode(), "html" if t % 2 else "json")
            need(q["quote"]["basket_minor"] == fb.public(r["page"].encode()) == value)
            need(
                start
                <= r["begin"]
                <= r["now"]
                <= q["at"]
                <= r["receive"]
                <= r["view"]["stamp"]
                <= r["ack"]
            )
            need(r["receive"] < start + 1000 and r["view"]["foreground"] == "visible")
            expect = {}
            for k in chosen:
                v = stats[k]
                v["reads"] += int(t >= 0)
                if entry is not None and entry not in v["observed"]:
                    v["observed"].append(entry)
                result = qp.step(
                    states[k],
                    qp.encode(
                        {"now": r["receive"], "frame": {**q, "rev": agents.rev[k]}}
                    ),
                )
                if result["entered"]:
                    expect[k] = value
            need(r["show"] == expect)
            for k, a in r["view"]["seen"].items():
                need(expect.get(k) == a)
                v = stats[k]
                if a != value or entry is None:
                    v["wrong"].append(t)
                elif r["ack"] >= base + 1000 * stop:
                    v["late"].append(t)
                elif entry in v["hits"]:
                    v["duplicates"].append(t)
                else:
                    v["hits"].append(entry)
                    v["delay"].append(r["ack"] - base - 1000 * entry)
    need(data["cost"] == agents.cost)
    for v in stats.values():
        v["missed"] = [a for a, b, pct in fb.TRUTH if pct >= 5 and a not in v["hits"]]
        v["unarmed"] = [t for t in v["missed"] if t in v["observed"]]
        need(v["reads"] <= 30)
    return stats


PIN = "3d465bb1fe0597c892e7ac961a06fa942b2ea24ea4991330257176fe2c06ca97"


def frozen():
    raw = DATA.read_bytes()
    need(plug.sha(raw) == PIN)
    return json.loads(raw)


if __name__ == "__main__":
    import sys

    need(sys.argv[1:] in ([], ["--live"]))
    result = score(capture() if sys.argv[1:] else frozen())
    print(
        json.dumps(
            {k: [v["reads"], len(v["hits"]), v["missed"]] for k, v in result.items()}
        )
    )
