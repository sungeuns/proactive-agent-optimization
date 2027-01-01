"""Observe interrupted handoffs from pinned readers, isolated homes and local Atom."""

import json
import re
import subprocess
import sys
import tempfile
from pathlib import Path

from . import catch_renew_nowfeed as m
from .catch_renew_nowfeed_host import HASHES, need, sha

DATA = m.DATA.with_name("catch-renew-feedresume-host.json")
PIN = "edd4bb9f693e665b2f00540ed725a5b7eee1ffdea119b3e9b1a33d6f7fed4c36"
FEED = "research/rss-feeds/scripts/feed.py"
TOOLS = m.DIGESTS | {"feed.py": HASHES[FEED]}
CASES = {"same": None, "closed": 289000, "retained": 289000, "cheaper": 277480}
PREFIX = "/both/atom.xml"


def scan(home):
    line = m.rss.cli(home, "scan", "watch")
    match = re.search(r"Source: RSS [|] Found: (\d+) [|] New: (\d+)", line)
    need(match)
    return list(map(int, match.groups()))


def articles(home, server, all_rows=False):
    args = ["--all"] if all_rows else []
    text = m.rss.cli(home, "articles", *args)
    found = re.findall(r"\[(\d+)\] \[(new|read)\] Demo revision (\d+)", text)
    urls = re.findall(r"URL: (\S+)", text)
    need(len(found) == len(urls) and (found or "No unread articles" in text))
    records = []
    for (key, status, rev), url in zip(found, urls, strict=True):
        need(url == server.base + "both/offer-" + rev + ".html")
        records.append([int(key), int(rev), status])
    return sorted(records)


def monitor(home, server):
    out = m.hermes(home, server.base.rstrip("/") + PREFIX)
    records = []
    for title, link in zip(out[::2], out[1::2], strict=True):
        rev = int(title.removeprefix("## Demo revision "))
        need(link == server.base + f"both/offer-{rev}.html")
        records.append(rev)
    state = json.loads((home / "state/trial.json").read_bytes())
    seen = sorted(
        int(key.removeprefix(server.base + "both/id/Demo/"))
        for key in state["seen_ids"]
    )
    return {"output": records, "seen": seen}


def recent(home, server, limit):
    url = server.base.rstrip("/") + PREFIX
    result = subprocess.run(
        [
            sys.executable,
            "-I",
            "-B",
            "-S",
            str(home.parent / "feed.py"),
            "read",
            url,
            "--json",
            "--limit",
            str(limit),
        ],
        env={
            "HOME": str(home),
            "HERMES_HOME": str(home),
            "WATCHER_STATE_DIR": str(home / "state"),
        },
        cwd=home,
        check=True,
        timeout=8,
        capture_output=True,
    )
    raw = json.loads(result.stdout)
    need(raw["url"] == url and not result.stderr)
    found = []
    for item in raw["entries"]:
        rev = int(item["title"].removeprefix("Demo revision "))
        need(item["link"] == server.base + f"both/offer-{rev}.html")
        found.append(rev)
    return found


def trial(folder, name):
    m.init(folder)
    feed = (m.WATCHERS.parents[2] / FEED).read_bytes()
    need(sha(feed) == TOOLS["feed.py"])
    (folder / "feed.py").write_bytes(feed)
    deferred, early, asleep = [
        folder / ("blog" + mode) for mode in ("both", "id", "link")
    ]
    home = folder / "hermesboth"
    history = m.wire.History(m.CHANNEL)
    with m.rss.local() as server:

        def post(rev, amount):
            row = history.record(1798675965000 + rev * 1000, amount)
            m.publish(server, row)
            return row

        first = post(1, 289000)
        for device in (deferred, early, asleep):
            m.rss.cli(
                device,
                "add",
                "watch",
                server.base + "both/",
                "--feed-url",
                server.base.rstrip("/") + PREFIX,
            )
            need(scan(device) == [1, 1])
            need(articles(device, server) == [[1, 1, "new"]])
            m.rss.cli(device, "read", "1")
        baseline = monitor(home, server)
        second = post(2, 279400)
        # A completed scan is observed by the experiment only. No action consumes it.
        interrupted = monitor(home, server)
        for device in (deferred, early):
            need(scan(device) == [1, 1])
            need(articles(device, server) == [[2, 2, "new"]])
        m.rss.cli(early, "read", "2")
        if name != "same":
            old = server.pages[PREFIX][1]
            post(3, CASES[name])
            if name == "retained":
                mime, new = server.pages[PREFIX]
                entry = old[old.index("<entry>") : old.index("</feed>")]
                server.pages[PREFIX] = mime, new.replace("</feed>", entry + "</feed>")
        # First restart. Before a new scan, offline unread lookup needs no feed.
        waiting = articles(deferred, server)
        no_wait = articles(early, server)
        before = articles(early, server, True)
        fresh = scan(deferred)
        need(scan(early) == fresh)
        replay = monitor(home, server)
        latest = recent(home, server, 1)
        full = recent(home, server, 20)
        repeated = recent(home, server, 20)
        pending = articles(deferred, server)
        duplicate = articles(deferred, server)
        after_early = articles(early, server)
        # The old URL remains readable. Eligibility depends on the newest source.
        old = m.wire.read(m.fetch(server, "/both/offer-2.html"))
        head = m.wire.read(m.fetch(server, f"/both/offer-{latest[0]}.html"))
        need(old == second and head == history.head)
        buyer = m.wire.Buyer(m.CHANNEL, m.CAP)
        need(buyer.accept(first, first["amount"]) == "registered")
        stale = buyer.accept(old, head["amount"])
        current = buyer.accept(head, head["amount"])
        m.rss.cli(deferred, "read", "2")
        single = articles(deferred, server)
        m.rss.cli(early, "unread", "2")
        restored = articles(early, server)
        m.rss.cli(early, "read-all", "-y")
        bulk = articles(early, server)
        if single:
            m.rss.cli(deferred, "read", str(single[0][0]))
        repeat = scan(deferred)
        asleep_scan = scan(asleep)
        out = {
            "blog": {
                "before": waiting,
                "early_before": no_wait,
                "early_all": before,
                "scan": fresh,
                "pending": pending,
                "same_unread": duplicate,
                "early_pending": after_early,
                "after_read_2": single,
                "after_unread_2": restored,
                "after_read_all": bulk,
                "after_completion_scan": repeat,
                "after_completion": articles(deferred, server),
                "all": articles(deferred, server, True),
                "missed_scan": asleep_scan,
                "missed_inbox": articles(asleep, server),
            },
            "hermes": {
                "baseline": baseline,
                "interrupted": interrupted,
                "restart": replay,
                "repeat": monitor(home, server),
                "latest": latest,
                "recent": full,
                "again": repeated,
            },
            "basket": {
                "past": old["amount"],
                "head": head["amount"],
                "old_check": stale,
                "head_check": current,
            },
        }
        need(
            all(
                p in (PREFIX, "/both/offer-2.html", "/both/offer-3.html")
                and code == 200
                for p, code, _ in server.log
            )
        )
        return out


def capture():
    with tempfile.TemporaryDirectory() as d:
        return {
            "tools": TOOLS,
            "cases": {name: trial(Path(d) / name, name) for name in CASES},
        }


def expected(name):
    later = name != "same"
    keep = name == "retained"
    feed = [3, 2] if keep else [3] if later else [2]
    unread = [[2, 2, "new"]]
    added = [[3, 3, "new"]] if later else []
    seen = [1, 2, 3] if later else [1, 2]
    return {
        "blog": {
            "before": unread,
            "early_before": [],
            "early_all": [[1, 1, "read"], [2, 2, "read"]],
            "scan": [len(feed), int(later)],
            "pending": unread + added,
            "same_unread": unread + added,
            "early_pending": added,
            "after_read_2": added,
            "after_unread_2": unread + added,
            "after_read_all": [],
            "after_completion_scan": [len(feed), 0],
            "after_completion": [],
            "all": [[r, r, "read"] for r in seen],
            "missed_scan": [len(feed), len(feed)],
            "missed_inbox": [[key, rev, "new"] for key, rev in enumerate(feed, 2)],
        },
        "hermes": {
            "baseline": {"output": [], "seen": [1]},
            "interrupted": {"output": [2], "seen": [1, 2]},
            "restart": {"output": [3] if later else [], "seen": seen},
            "repeat": {"output": [], "seen": seen},
            "latest": feed[:1],
            "recent": feed,
            "again": feed,
        },
        "basket": {
            "past": 279400,
            "head": CASES[name] or 279400,
            "old_check": "hold" if later else "drop",
            "head_check": "repeat"
            if not later
            else "drop"
            if name == "cheaper"
            else "high",
        },
    }


def audit(data):
    reference = {"tools": TOOLS, "cases": {k: expected(k) for k in CASES}}
    need(m.qp.encode(data) == m.qp.encode(reference))
    rows = data["cases"].values()
    return {
        "cases": len(rows),
        "unread_2": sum(2 in [n for _, n, _ in r["blog"]["pending"]] for r in rows),
        "early_read_2": sum(
            2 in [n for _, n, _ in r["blog"]["early_pending"]] for r in rows
        ),
        "watch_2": sum(2 in r["hermes"]["restart"]["output"] for r in rows),
        "recent_2": sum(2 in r["hermes"]["recent"] for r in rows),
        "still_current_2": sum(r["basket"]["old_check"] == "drop" for r in rows),
    }


def frozen():
    raw = DATA.read_bytes()
    need(sha(raw) == PIN)
    return json.loads(raw)


def compute():
    return audit(frozen())


if __name__ == "__main__":
    need(sys.argv[1:] in ([], ["--live"]))
    print(json.dumps(audit(capture()) if sys.argv[1:] else compute(), sort_keys=True))
