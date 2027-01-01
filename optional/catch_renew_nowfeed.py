"""No forecast. Installed readers get only ordinary local subscription URLs."""

import json
import os
import random
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from http.client import HTTPConnection
from pathlib import Path
from unittest.mock import patch

from tools import offerwatch_renew_nowfeed as wire

from . import catch_renew_feedbridge as fb
from .catch_renew_feedbridge import codec, lab, need, plug, qp, screen
from .woo import updates_reader as rss

ROOT = plug.ROOT
HERE = ROOT / "artifacts/ow-nowfeed"
DATA = plug.OUT.with_name("catch-renew-nowfeed.json")
PHP = ROOT / "tools/offerwatch_renew_nowfeed_hook.php"
MODULE = Path(wire.__file__)
WATCHERS = Path.home() / ".hermes/hermes-agent/optional-skills/devops/watchers/scripts"
DIGESTS = {
    "watch_rss.py": "a65a8b8ca7f0057be5c52385b413f5a7c5700b6a5ed4ab068d92e57d3ca472f0",
    "_watermark.py": "1c362e220a9c29dde992d27d9d34b18776a9b3bc3c6c2c957683d2df97a61aff",
    "blogwatcher": "d7e606da5960f55de59ca6549ff0ca10177041df264cff36e25313be776496da",
}
CHANNEL = "Demo"
CAP = 280000
HOSTS = ("blog", "hermes")
CASES = [
    (0, 4, 5),
    (5, 6, 5),
    (0, 4, 5),
    (6, 9, 9),
    (4, 9, 9),
    (9, 9, 9),
    (0, 5, 0),
    (16, 0, 6),
    (6, -9, 6),
    (6, 5, 5),
    (4, 0, 0),
    (0, 19, 19),
]


def commands():
    rng = random.Random(847213)
    return [v for group in CASES for v in group] + [
        rng.choice(lab.PLAN) for _ in range(48)
    ]


def init(folder):
    folder.mkdir()
    for name, digest in DIGESTS.items():
        src = rss.BINARY if name == "blogwatcher" else WATCHERS / name
        raw = src.read_bytes()
        need(plug.sha(raw) == digest)
        if name != "blogwatcher":
            (folder / name).write_bytes(raw)
    for host in HOSTS:
        for mode in wire.MODES:
            (folder / (host + mode)).mkdir()


@contextmanager
def shop():
    code = lab.ROUTER.read_text()
    mark = "    require __DIR__.'/signal.php';"
    need(code.count(mark) == 1)
    observer = PHP.read_text().removeprefix("<?php")
    code = code.replace(
        mark,
        mark
        + "\n"
        + observer
        + """
    add_action('offerwatch_nowfeed_refresh',static function(){
        echo '|refresh';
    },10,0);
""",
    )
    with tempfile.TemporaryDirectory(dir=HERE) as d:
        path = Path(d) / "run.php"
        path.write_text(code)
        with patch.object(lab, "ROUTER", path), lab.shop(True) as request:
            yield request


def publish(server, row):
    text = wire.article(row).decode()
    for mode in wire.MODES:
        root = server.base + mode + "/"
        atom = wire.atom(root, row, mode)
        prefix = "/" + mode + "/"
        server.pages[prefix + "atom.xml"] = ("application/atom+xml", atom.decode())
        path = prefix + wire.link(row, mode)
        if mode in ("link", "both") and path in server.pages:
            need(server.pages[path][1] == text)
        server.pages[path] = ("text/html", text)
        server.pages[prefix] = ("text/html", '<a href="atom.xml">Subscribe</a>')


def hermes(home, url):
    need(url.startswith("http://127.0.0.1:"))
    result = subprocess.run(
        [
            sys.executable,
            "-I",
            "-B",
            "-S",
            str(home.parent / "watch_rss.py"),
            "--name",
            "trial",
            "--url",
            url,
            "--timeout",
            "4",
        ],
        env={
            "HOME": str(home),
            "HERMES_HOME": str(home),
            "WATCHER_STATE_DIR": str(home / "state"),
        },
        cwd=home,
        capture_output=True,
        timeout=8,
        check=True,
    )
    need(not result.stderr)
    return result.stdout.decode().splitlines()


def fetch(server, path):
    need(path.startswith("/") and ".." not in path)
    conn = HTTPConnection("127.0.0.1", server.server_port, timeout=5)
    try:
        conn.request("GET", path)
        res = conn.getresponse()
        need(res.status == 200)
        return res.read(8193)
    finally:
        conn.close()


def one(server, folder, host, mode, first):
    start = time.monotonic_ns()
    home = folder / (host + mode)
    if host == "blog":
        obs = rss.scan(
            home,
            server.base,
            mode,
            add=first,
            source="rss",
            explicit="atom.xml",
            multiple=True,
        )
        links = obs["links"]
        need(obs["source"] == "RSS" and obs["count"] == 1)
        title = ""
    else:
        lines = hermes(home, server.base + mode + "/atom.xml")
        need(len(lines) in (0, 2))
        links = [] if not lines else [lines[1].removeprefix(server.base)]
        title = lines[0] if lines else ""
    need(len(links) <= 1)
    article = None
    if links:
        path = links[0]
        need(path.startswith(mode + "/") and path.endswith(".html"))
        article = wire.read(fetch(server, "/" + path))
        need(path == mode + "/" + wire.link(article, mode))
        if host == "hermes":
            need(title == f"## {CHANNEL} revision {article['rev']}")
    return {
        "links": links,
        "title": title,
        "row": article,
        "ns": time.monotonic_ns() - start,
    }


def scans(server, folder, pool, first):
    tasks = {
        h + "_" + m: pool.submit(one, server, folder, h, m, first)
        for h in HOSTS
        for m in wire.MODES
    }
    return {k: p.result() for k, p in tasks.items()}


def smoke():
    HERE.mkdir(exist_ok=True, parents=True)
    with (
        tempfile.TemporaryDirectory(dir=HERE) as d,
        rss.local() as site,
        ThreadPoolExecutor(max_workers=8) as pool,
    ):
        folder = Path(d) / "home"
        init(folder)
        history = wire.History(CHANNEL)
        for i in range(3):
            r = history.record(1956528000000 + 2000 * i, 289000 - i * 1000)
            publish(site, r)
            print(
                {k: v["links"] for k, v in scans(site, folder, pool, i == 0).items()},
                flush=True,
            )
    with shop() as run:
        for k in (1, 3, 7):
            print(
                run("save", k)["body"],
                lab.public(run("page", 1, "html")["body"], True),
                flush=True,
            )


KEYS = tuple(h + "_" + m for h in HOSTS for m in wire.MODES)
ARMS = (*KEYS, "page", "json", "prior", "html", "blind")
BROWSER = screen.SCRIPT


def browser_source():
    source = BROWSER.read_text()
    need(source.count("height:80px") == 1)
    return source.replace("height:80px", "height:42px")


def sources():
    return {
        p.name: plug.sha(p.read_bytes())
        for p in (MODULE, PHP, lab.ROUTER, BROWSER, Path(rss.__file__))
    }


def buyers():
    return {
        k: wire.Buyer(
            CHANNEL,
            CAP,
            "current"
            if k in ("page", "json", "prior")
            else "every"
            if k == "blind"
            else "history",
        )
        for k in ARMS
    }


def decide(clients, frame, scan, price, first):
    answer = {}
    for k, c in clients.items():
        if first:
            row = frame
        elif k == "html":
            row = wire.read(wire.article(frame))
        elif k == "json":
            row = wire.decode(wire.encode({**frame, "peaks": []}))
        elif k == "page":
            row = {**frame, "peaks": [], "amount": price}
        elif k in ("prior", "blind"):
            row = scan["blog_both"]["row"]
        else:
            row = scan[k]["row"]
        if row is not None:
            answer[k] = c.accept(row, price)
    return answer


def capture():
    HERE.mkdir(exist_ok=True, parents=True)
    records = []
    clients = buyers()
    history = wire.History(CHANNEL)
    with (
        tempfile.TemporaryDirectory(dir=HERE) as d,
        shop() as run,
        rss.local() as site,
        ThreadPoolExecutor(max_workers=8) as pool,
        subprocess.Popen(
            ["node", "-e", browser_source()],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            env={**os.environ, "TMPDIR": d},
        ) as browser,
    ):
        try:
            version = json.loads(browser.stdout.readline())
            folder = Path(d) / "clients"
            init(folder)
            for _ in range(2):
                run("page", 1, "html")
                run("quote", 1)
            for t, pct in enumerate([None, *commands(), 0]):
                start = screen.stamp()
                signal = None
                if pct is not None:
                    event = run("save", lab.PLAN.index(pct) + 1)
                    need(event["body"] == b"ok|refresh")
                    signal = [
                        event["onset"] - event["start"],
                        event["end"] - event["onset"],
                    ]
                page = run("page", 1, "html")["body"]
                amount = lab.public(page, True)
                quote = run("quote", 1)["body"]
                q = codec.extract(quote, "json")
                need(amount == q["quote"]["basket_minor"])
                new = history.record(q["at"], amount)
                if new:
                    publish(site, new)
                item = {
                    "t": t,
                    "start": start,
                    "signal": signal,
                    "page": page.decode(),
                    "source": quote.decode(),
                    "published": new,
                    "ready": screen.stamp(),
                }
                if t % 3 == 0:
                    base = len(site.log)
                    scan = scans(site, folder, pool, t == 0)
                    inbox = screen.stamp()
                    verify = run("quote", 1)["body"]
                    total = codec.extract(verify, "json")["quote"]["basket_minor"]
                    need(total == amount)
                    fresh = screen.stamp()
                    answer = decide(clients, history.head, scan, amount, t == 0)
                    show = {
                        k: total
                        for k, v in answer.items()
                        if v in ("return", "drop", "again")
                    }
                    view = fb.paint(
                        browser,
                        {"order": list(show), "show": show, "closeAt": start + 1500},
                    )
                    ack = screen.stamp()
                    cleared = fb.paint(browser, {"order": None})
                    need(cleared["after"] in (view["seen"], {}))
                    need(fb.paint(browser, {"order": None}) == {"after": {}})
                    item.update(
                        scan=scan,
                        log=site.log[base:],
                        inbox=inbox,
                        verify=verify.decode(),
                        fresh=fresh,
                        answer=answer,
                        view=view,
                        ack=ack,
                        clear=screen.stamp(),
                    )
                    print(
                        t,
                        amount,
                        len(show),
                        answer.get("blog_both"),
                        inbox - start,
                        ack - start,
                        flush=True,
                    )
                records.append(item)
        finally:
            browser.stdin.close()
            try:
                browser.wait(timeout=5)
            except subprocess.TimeoutExpired:
                browser.terminate()
                browser.wait(timeout=5)
    need(browser.returncode == 0)
    return {
        "trial": records,
        "browser": version,
        "sources": sources(),
        "tools": DIGESTS,
        "plugin": plug.ZIP,
    }


def keep():
    data = capture()
    path = HERE / ("sample-" + str(time.time_ns()) + ".json")
    with path.open("xb") as f:
        f.write(qp.encode(data) + b"\n")
    print(path.name, plug.sha(path.read_bytes()), flush=True)


def prices():
    return [289000] + [289000 - 1920 * max(p, 0) for p in commands()] + [289000]


def windows(values, cap=CAP):
    start = None
    found = []
    for i, v in enumerate(values):
        if v <= cap and start is None:
            start = i
        if v > cap and start is not None:
            if start > 0:
                found.append((start, i))
            start = None
    if start is not None and start > 0:
        found.append((start, len(values)))
    return found


def score(data):
    from collections import Counter

    rows = data["trial"]
    need(
        data["tools"] == DIGESTS
        and data["sources"] == sources()
        and data["plugin"] == plug.ZIP
    )
    clients = buyers()
    history = wire.History(CHANNEL)
    intervals = windows(prices())
    stats = {
        k: {
            "hits": [],
            "wrong": [],
            "duplicate": [],
            "late": [],
            "inbox": 0,
            "time": [],
            "from_start": [],
        }
        for k in ARMS
    }
    previous = 0
    last = 0
    windows_seen = set()
    for t, (row, value) in enumerate(zip(rows, prices(), strict=True)):
        need(row["t"] == t and row["start"] >= previous)
        signal = row["signal"]
        need((not t and signal is None) or (t and len(signal) == 2 and min(signal) > 0))
        q = codec.extract(row["source"].encode(), "json")
        need(
            value
            == lab.public(row["page"].encode(), True)
            == q["quote"]["basket_minor"]
        )
        need(row["start"] <= q["at"] <= row["ready"])
        need(row["published"] == history.record(q["at"], value))
        previous = row["ready"]
        if t % 3:
            need("scan" not in row)
            continue
        check = codec.extract(row["verify"].encode(), "json")
        need(value == check["quote"]["basket_minor"])
        need(
            previous
            <= row["inbox"]
            <= check["at"]
            <= row["fresh"]
            <= row["view"]["stamp"]
            <= row["ack"]
            <= row["clear"]
        )
        previous = row["clear"]
        head = history.head
        need(set(row["scan"]) == set(KEYS))
        logs = Counter("/" + m + "/atom.xml" for m in wire.MODES for _ in HOSTS)
        for key, read in row["scan"].items():
            host, mode = key.split("_")
            trigger = (
                (
                    mode in ("both", "link" if host == "blog" else "id")
                    and head["rev"] != last
                )
                if t
                else host == "blog"
            )
            need(read["ns"] > 0 and read["row"] == (head if trigger else None))
            links = [mode + "/" + wire.link(head, mode)] if trigger else []
            need(links == read["links"])
            need(
                read["title"]
                == (
                    f"## {CHANNEL} revision {head['rev']}"
                    if host == "hermes" and trigger
                    else ""
                )
            )
            logs.update("/" + s for s in links)
        need(
            logs == Counter(p for p, status, n in row["log"] if status == 200 and n > 0)
        )
        need(len(row["log"]) == sum(logs.values()))
        last = head["rev"]
        answers = decide(clients, head, row["scan"], value, t == 0)
        need(answers == row["answer"] and row["view"]["foreground"] == "visible")
        current = next(((a, b) for a, b in intervals if a <= t < b), None)
        if current:
            windows_seen.add(current[0])
        if t:
            for k in answers:
                stats[k]["inbox"] += 1
        for k, v in row["view"]["seen"].items():
            need(answers[k] in ("return", "drop", "again"))
            score = stats[k]
            if not current or v != value:
                score["wrong"].append(t)
            elif row["ack"] >= min(row["start"] + 1500, rows[current[1]]["start"]):
                score["late"].append(t)
            elif current[0] in score["hits"]:
                score["duplicate"].append(t)
            else:
                score["hits"].append(current[0])
                score["time"].append(row["ack"] - row["start"])
                score["from_start"].append(row["ack"] - rows[current[0]]["start"])
    return {
        "intervals": intervals,
        "seen": sorted(windows_seen),
        "revisions": history.head["rev"],
        "stats": stats,
    }


def summary(data):
    s = score(data)
    return [
        len(s["intervals"]),
        len(s["seen"]),
        s["revisions"],
        {
            k: [
                v["inbox"],
                len(v["hits"]),
                len(v["duplicate"]),
                len(v["wrong"]),
                len(v["late"]),
            ]
            for k, v in s["stats"].items()
        },
    ]


PIN = "9ec1ed725f35db3c7c175c43e4a3db6c8ab92634dc07a63c6b91d68069c97689"


def frozen():
    raw = DATA.read_bytes()
    need(plug.sha(raw) == PIN)
    return json.loads(raw)


if __name__ == "__main__":
    need(sys.argv[1:] in ([], ["--live"]))
    print(json.dumps(summary(capture() if sys.argv[1:] else frozen())))
