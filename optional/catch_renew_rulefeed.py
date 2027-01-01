"""Private, synthetic native merchant CSV through cart checks to the foreground."""

import json
import subprocess
import tempfile
import time
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from . import catch_renew_feedbridge as fb
from .catch_renew_feedbridge import bridge, codec, lab, need, plug, qp, screen

ROOT = plug.ROOT
PHP = Path(__file__).with_suffix(".php")
ENGINE = ROOT / "tools/offerwatch_renew_rulefeed.js"
DATA = plug.OUT.with_name("catch-renew-rulefeed.json")
WORK = ROOT / "artifacts/ow-rulefeed"
ARMS = ("json", "html")
FIXED = tuple("poll" + str(i) for i in range(4))
ALL = ARMS + FIXED


def convert(cfg, now):
    code = """const f=require(process.argv[1]), r=JSON.parse(require('fs').readFileSync(0,'utf8'));
    const settings={product:r.product,count:2,offset:540,times:[r.now]};
    process.stdout.write(f.prepare([r.csv],settings,true))"""
    return json.loads(
        subprocess.check_output(
            ["node", "-e", code, str(ENGINE)],
            input=qp.encode({"product": cfg["product"], "csv": cfg["csv"], "now": now}),
            timeout=12,
        )
    )


class Accounts:
    def __init__(self, packet):
        self.plans = {name: bridge.Schedule("Item") for name in ARMS}
        self.rev = dict.fromkeys(ALL, 0)
        self.members = {
            "json": packet["updates"],
            "html": [fb.read(fb.markup(r)) for r in packet["updates"]],
        }
        need(self.members["json"] == self.members["html"])

    def choose(self, t, now):
        names = [*FIXED] if t == -1 else [FIXED[t % 4]]
        for k in ARMS:
            request = self.plans[k].apply(now, self.members[k] if t == -1 else [])
            if t == -1 or request["recheck"]:
                names.append(k)
        for k in names:
            self.rev[k] += 1
        return names


def capture():
    WORK.mkdir(exist_ok=True, parents=True)
    cfg = {}
    result = []
    with (
        patch.object(plug, "FIXTURE", PHP),
        lab.shop(True, cfg) as run,
        tempfile.TemporaryDirectory(dir=WORK) as d,
        subprocess.Popen(
            ["node", str(screen.SCRIPT)], stdin=subprocess.PIPE, stdout=subprocess.PIPE
        ) as browser,
    ):
        try:
            version = json.loads(browser.stdout.readline())
            for name in ALL:
                qp.init(Path(d) / name, qp.encode(screen.CONFIG))
            for _ in range(2):
                run("quote", 1)
                run("page", 1)
            base = cfg["base"] * 1000
            now = screen.stamp()
            packet = convert(cfg, now)
            parsed = screen.stamp()
            hosts = Accounts(packet)
            need(len(packet["updates"]) == 11 and screen.stamp() < base - 1500)
            for t in range(-1, 96):
                start = base + t * 1000
                time.sleep(max(0, (start + 45 - screen.stamp()) / 1000))
                sample = screen.stamp()
                names = hosts.choose(t, sample)
                raw = run("quote", 1, "json")["body"]
                frame = codec.extract(raw, "json")
                page = run("page", 1, "html")["body"]
                price = fb.public(page)
                receive = screen.stamp()
                show = {}
                for name in names:
                    event = {"now": receive, "frame": {**frame, "rev": hosts.rev[name]}}
                    with closing(qp.connect(Path(d) / name)) as db:
                        out = qp.apply(db, qp.encode(event))
                    need(out["status"] in ("confirmed", "baseline"))
                    if out["entered"]:
                        show[name] = out["inbox"]["local"]["basket_minor"]
                view = fb.paint(
                    browser, {"order": list(show), "show": show, "closeAt": start + 980}
                )
                ack = screen.stamp()
                result.append(
                    {
                        "tick": t,
                        "sample": sample,
                        "chosen": names,
                        "received": receive,
                        "quote": raw.decode(),
                        "page": page.decode(),
                        "view": view,
                        "show": show,
                        "ack": ack,
                    }
                )
                if show or t % 8 == 0 or price != frame["quote"]["basket_minor"]:
                    print(t, price, show, ack - start, flush=True)
        finally:
            browser.stdin.close()
            try:
                browser.wait(timeout=5)
            except subprocess.TimeoutExpired:
                browser.terminate()
                browser.wait(timeout=5)
    need(browser.returncode == 0)
    return {
        "config": cfg,
        "packet": packet,
        "parsed": parsed,
        "records": result,
        "version": version,
        "source": [plug.sha(p.read_bytes()) for p in (PHP, lab.ROUTER, screen.SCRIPT)],
        "plugin": plug.ZIP,
    }


STARTS = [2, 9, 19, 28, 34, 41, 52, 59, 66, 76, 81, 91]
SPANS = [1, 2, 2, 1, 3, 4, 1, 2, 3, 1, 2, 3]
RATES = [5, 10, 7, 12, 8, 6, 9, 15, 11, 14, 3, 10]


def truth(t):
    for i, (start, duration) in enumerate(zip(STARTS, SPANS, strict=True)):
        end = start + duration
        if start <= t < end:
            return (
                289000 - 1920 * (RATES[i] if i != 11 else 0),
                start if i < 10 else None,
                end,
            )
    return (289000, None, None)


def score(data):
    cfg = data["config"]
    base = cfg["base"] * 1000
    packet = data["packet"]
    need(
        data["source"]
        == [plug.sha(p.read_bytes()) for p in (PHP, lab.ROUTER, screen.SCRIPT)]
        and data["plugin"] == plug.ZIP
    )
    need(
        packet == convert(cfg, packet["now"])
        and packet["now"] <= data["parsed"] < base - 1000
    )
    need(len(packet["updates"]) == 11)
    for i, row in enumerate(packet["updates"]):
        a = base + 1000 * STARTS[i]
        need(
            bridge.parse(row) == ("R" + str(i + 1), 1, ("Item", a, a + 1000 * SPANS[i]))
        )
    hosts = Accounts(packet)
    states = {k: qp.initialize(screen.CONFIG) for k in ALL}
    counts = {
        k: {
            "hits": [],
            "wrong": [],
            "missed": [],
            "late": [],
            "duplicate": [],
            "age": [],
        }
        for k in ALL
    }
    for t, r in zip(range(-1, 96), data["records"], strict=True):
        start = base + t * 1000
        q = codec.extract(r["quote"].encode(), "json")
        amount, entry, end = truth(t)
        need(
            r["tick"] == t
            and start
            <= r["sample"]
            <= q["at"]
            <= r["received"]
            <= r["view"]["stamp"]
            <= r["ack"]
        )
        need(r["received"] < start + 1000 and r["view"]["foreground"] == "visible")
        need(fb.public(r["page"].encode()) == amount == q["quote"]["basket_minor"])
        need(hosts.choose(t, r["sample"]) == r["chosen"])
        show = {}
        for name in r["chosen"]:
            result = qp.step(
                states[name],
                qp.encode(
                    {"now": r["received"], "frame": {**q, "rev": hosts.rev[name]}}
                ),
            )
            if result["entered"]:
                show[name] = result["inbox"]["local"]["basket_minor"]
        need(show == r["show"])
        for name, price in r["view"]["seen"].items():
            need(show.get(name) == price)
            stats = counts[name]
            if entry is None or amount != price:
                stats["wrong"].append(t)
            elif r["ack"] >= base + end * 1000:
                stats["late"].append(t)
            elif entry in stats["hits"]:
                stats["duplicate"].append(t)
            else:
                stats["hits"].append(entry)
                stats["age"].append(r["ack"] - base - 1000 * entry)
    for k, v in counts.items():
        v["missed"] = [i for i in STARTS[:10] if i not in v["hits"]]
        v["checks"] = hosts.rev[k] - 1
        need(v["checks"] <= 24)
    return counts


PIN = "cef98a5138095fd9a6497cb067025855b7896207a1ba12e17f4cc7856df0082b"


def frozen():
    raw = DATA.read_bytes()
    need(plug.sha(raw) == PIN)
    return json.loads(raw)


if __name__ == "__main__":
    import sys

    need(sys.argv[1:] in ([], ["--live"]))
    print(json.dumps(score(capture() if sys.argv[1:] else frozen())))
