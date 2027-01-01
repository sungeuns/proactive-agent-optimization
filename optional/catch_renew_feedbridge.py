"""Replay seller-owned promotion windows against a live, private Flycart installation."""

import json
import re
import select
import subprocess
import tempfile
import time
from contextlib import closing, contextmanager
from pathlib import Path
from unittest.mock import patch

from tools import offerwatch_renew_feedbridge as bridge
from tools import offerwatch_renew_quotepulse as qp
from tools import offerwatch_renew_warmquote as codec

from . import catch_renew_warmquote as lab
from .catch_renew_warmquote import need, plug, screen

PHP = Path(__file__).with_suffix(".php")
DATA = plug.OUT.with_name("catch-renew-feedbridge.json")
WORK = plug.ROOT / "artifacts/ow-feedbridge"
EDITS = {21, 31, 41, 52, 63, 72, 81, 92, 104, 111, 124, 132, 144}
HIDDEN = {111, 144}
ARMS = ("initial", "periodic", "push", "text", "signal", "backup")
FIXED = tuple("fixed" + str(i) for i in range(5))
ALL = ARMS + FIXED


@contextmanager
def shop(cfg):
    source = lab.ROUTER.read_text()
    mark = "if($task==='save'||$task==='join'){"
    need(source.count(mark) == 1)
    extra = PHP.read_text().removeprefix("<?php")
    source = source.replace(mark, "if ($task==='save'){\n" + extra + "\n}\n" + mark)
    with tempfile.TemporaryDirectory(dir=plug.ROOT / "artifacts") as folder:
        router = Path(folder) / "router.php"
        router.write_text(source)
        with (
            patch.object(plug, "FIXTURE", PHP),
            patch.object(lab, "ROUTER", router),
            lab.shop(True, cfg) as run,
        ):
            yield run


def public(page):
    # Flycart prints the local rule name and the exact qualifying quantity.
    m = re.fullmatch(
        r"<main><div>(.+?)</div><div>(.+?)</div><p>(.*?)</p></main>", page.decode()
    )
    need(m and list(m.groups()[:2]) == lab.table.markup())
    surface = m.group(3)
    if not surface:
        return 289000
    r = re.fullmatch(
        r"Title Range Discount Local (?:[0-9]|1[0-4]) ([23]) ([1-9][0-9]?)% &#8361;([0-9]{2},[0-9]{3})",
        surface,
    )
    if not r:
        raise ValueError(surface[:180])
    value = int(r[3].replace(",", ""))
    need(value == 960 * (100 - int(r[2])))
    return 2 * (value if r[1] == "2" else 96000) + 97000


def markup(row):
    key, v, span = bridge.parse(row)
    if span:
        p = row["attributes"]["promotionEffectiveTimePeriod"]
        text = f"{span[0]} / {p['startTime']} / {p['endTime']}"
    else:
        text = "withdrawn"
    return f"<p>{key} / {v} / {text}</p>"


def read(text):
    need(isinstance(text, str) and text.startswith("<p>") and text.endswith("</p>"))
    key, v, *rest = text[3:-4].split(" / ")
    row = {"promotionId": key, "versionNumber": v}
    if rest == ["withdrawn"]:
        row["withdraw"] = True
    else:
        sku, a, b = rest
        row["attributes"] = {
            "itemIdInclusion": [sku],
            "promotionEffectiveTimePeriod": {"startTime": a, "endTime": b},
        }
    need(markup(row) == text)
    return row


class Hosts:
    def __init__(self):
        self.plan = {k: bridge.Schedule("A") for k in ARMS}
        self.latest = {}
        self.rev = dict.fromkeys(ALL, 0)
        self.spent = {}
        self.cost = {k: [0, 0, 0] for k in ARMS}

    def select(self, tick, now, rows):
        first = tick == -1
        if first or tick % 10 == 0:
            self.spent = dict.fromkeys(ALL, 0)
        advertised = rows if tick not in HIDDEN else []
        for r in advertised:
            self.latest[r["promotionId"]] = r
        selected = {}
        for name in ALL:
            cause = None
            if name in FIXED:
                if tick % 5 == FIXED.index(name):
                    cause = "poll"
            else:
                pulse = not first and rows and name in ("signal", "backup")
                if name == "periodic":
                    payload = (
                        list(self.latest.values()) if first or tick % 5 == 0 else []
                    )
                elif name == "initial":
                    payload = advertised if first else []
                else:
                    payload = advertised
                if name == "text":
                    data = [markup(v) for v in payload]
                    payload = [read(v) for v in data]
                else:
                    data = [qp.encode(v).decode() for v in payload]
                if data:
                    self.cost[name][0] += 1
                    self.cost[name][1] += sum(len(v.encode()) for v in data)
                if pulse:
                    self.cost[name][2] += 1
                outcome = self.plan[name].apply(now, payload)
                if outcome["recheck"]:
                    cause = "schedule"
                elif pulse:
                    cause = "save"
                elif (
                    name == "backup"
                    and tick % 5 == 0
                    and not outcome["active"]
                    and (outcome["next"] is None or outcome["next"] - now > 5000)
                ):
                    cause = "backup"
            if first:
                cause = "registration"
            if cause and self.spent[name] < 2:
                self.rev[name] += 1
                self.spent[name] += 1
                selected[name] = cause
        return selected


def paint(browser, payload):
    browser.stdin.write(qp.encode(payload) + b"\n")
    browser.stdin.flush()
    if not select.select([browser.stdout], [], [], 4)[0]:
        raise RuntimeError("No foreground response within four seconds")
    return json.loads(browser.stdout.readline())


def capture(hosts=None):
    cfg = {}
    reports = []
    hosts = hosts or Hosts()
    with (
        shop(cfg) as run,
        tempfile.TemporaryDirectory(dir=plug.ROOT / "artifacts") as folder,
        subprocess.Popen(
            ["node", str(screen.SCRIPT)], stdin=subprocess.PIPE, stdout=subprocess.PIPE
        ) as browser,
    ):
        try:
            version = json.loads(browser.stdout.readline())
            for name in hosts.rev:
                qp.init(Path(folder) / name, qp.encode(screen.CONFIG))
            for _ in range(2):
                run("quote", 1)
                run("page", 1)
            base = cfg["base"] * 1000
            need(screen.stamp() < base - 1500)
            for tick in range(-1, 150):
                start = base + tick * 1000
                time.sleep(max(0, (start + 45 - screen.stamp()) / 1000))
                begin = screen.stamp()
                rows = cfg["rows"] if tick == -1 else []
                if tick in EDITS:
                    edit = json.loads(run("save", tick // 10 + 1)["body"])
                    need(edit["base"] * 1000 == base and len(edit["rows"]) == 1)
                    rows = edit["rows"]
                now = screen.stamp()
                chosen = hosts.select(tick, now, rows)
                kind = "html" if tick % 2 else "json"
                raw = run("quote", 1, kind)["body"]
                quote = codec.extract(raw, kind)
                page = run("page", 1, "html")["body"]
                amount = public(page)
                received = screen.stamp()
                show = {}
                for name in chosen:
                    packet = {
                        "now": received,
                        "frame": {**quote, "rev": hosts.rev[name]},
                    }
                    with closing(qp.connect(Path(folder) / name)) as c:
                        outcome = qp.apply(c, qp.encode(packet))
                    need(outcome["status"] in ("confirmed", "baseline"))
                    if outcome["entered"]:
                        show[name] = outcome["inbox"]["local"]["basket_minor"]
                if hasattr(hosts, "observe"):
                    hosts.observe(tick, chosen, quote["quote"]["basket_minor"])
                view = paint(
                    browser, {"order": list(show), "show": show, "closeAt": start + 980}
                )
                ack = screen.stamp()
                reports.append(
                    {
                        "tick": tick,
                        "begin": begin,
                        "now": now,
                        "rows": rows,
                        "chosen": chosen,
                        "received": received,
                        "quote": raw.decode(),
                        "page": page.decode(),
                        "show": show,
                        "view": view,
                        "ack": ack,
                    }
                )
                if (
                    tick % 10 == 0
                    or rows
                    or show
                    or amount != quote["quote"]["basket_minor"]
                    or ack >= start + 980
                ):
                    print(
                        tick,
                        amount,
                        quote["quote"]["basket_minor"],
                        list(chosen),
                        list(show),
                        ack - start,
                        flush=True,
                    )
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
        "source": [plug.sha(f.read_bytes()) for f in (PHP, lab.ROUTER, screen.SCRIPT)],
        "records": reports,
        "cost": hosts.cost,
    }


# Independent effective schedule. Later changes within an existing window matter.
TRUTH = [
    (2, 3, 10),
    (11, 17, 6),
    (22, 24, 8),
    (36, 38, 9),
    (54, 55, 11),
    (63, 65, 7),
    (74, 77, 9),
    (91, 97, 12),
    (103, 105, 7),
    (112, 114, 15),
    (122, 124, 4),
    (124, 126, 8),
    (131, 132, 5),
    (144, 149, 14),
]


def actual(t):
    for a, b, p in TRUTH:
        if a <= t < b:
            return 289000 - p * 1920, (a if p >= 5 else None), b
    return 289000, None, None


def score(data, hosts=None):
    base = data["base"]
    need(
        data["plugin"] == plug.ZIP
        and data["source"]
        == [plug.sha(f.read_bytes()) for f in (PHP, lab.ROUTER, screen.SCRIPT)]
    )
    hosts = hosts or Hosts()
    stats = {
        k: {
            "reads": 0,
            "hits": [],
            "wrong": [],
            "late": [],
            "duplicates": [],
            "observed": [],
        }
        for k in hosts.rev
    }
    states = {k: qp.initialize(screen.CONFIG) for k in hosts.rev}
    for t, r in zip(range(-1, 150), data["records"], strict=True):
        start = base + t * 1000
        value, entry, stop = actual(t)
        need(
            t == r["tick"] and (len(r["rows"]) == (11 if t == -1 else int(t in EDITS)))
        )
        chosen = hosts.select(t, r["now"], r["rows"])
        need(chosen == r["chosen"])
        q = codec.extract(r["quote"].encode(), "html" if t % 2 else "json")
        need(q["quote"]["basket_minor"] == public(r["page"].encode()) == value)
        need(
            start
            <= r["begin"]
            <= r["now"]
            <= q["at"]
            <= r["received"]
            <= r["view"]["stamp"]
            <= r["ack"]
        )
        need(q["at"] < start + 1000 and r["view"]["foreground"] == "visible")
        if hasattr(hosts, "observe"):
            hosts.observe(t, chosen, value)
        expect = {}
        for k in chosen:
            v = stats[k]
            v["reads"] += int(t >= 0)
            if entry is not None and entry not in v["observed"]:
                v["observed"].append(entry)
            result = qp.step(
                states[k],
                qp.encode({"now": r["received"], "frame": {**q, "rev": hosts.rev[k]}}),
            )
            if result["entered"]:
                expect[k] = value
        need(
            expect == r["show"]
            and all(expect.get(n) == a for n, a in r["view"]["seen"].items())
        )
        for k, shown in r["view"]["seen"].items():
            v = stats[k]
            if shown != value or entry is None:
                v["wrong"].append(t)
            elif r["ack"] >= base + stop * 1000:
                v["late"].append(t)
            elif entry in v["hits"]:
                v["duplicates"].append(t)
            else:
                v["hits"].append(entry)
    need(data["cost"] == hosts.cost)
    for v in stats.values():
        v["missed"] = [a for a, _, pct in TRUTH if pct >= 5 and a not in v["hits"]]
        v["unarmed"] = [a for a in v["missed"] if a in v["observed"]]
        need(v["reads"] <= 30)
    return stats


PIN = "d9887f9640a6682d49c009a3cfe0bdd13740f49bc1070a51c2125f0208b6ac7e"


def frozen():
    raw = DATA.read_bytes()
    need(plug.sha(raw) == PIN)
    return json.loads(raw)


def main():
    import sys

    if sys.argv[1:] == ["--live"]:
        data = capture()
    else:
        need(not sys.argv[1:])
        data = frozen()
    print(json.dumps(score(data)))


if __name__ == "__main__":
    main()
