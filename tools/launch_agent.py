"""One local schedule, one independent watch. Test stores only."""

import argparse
import http.client
import json
import re
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

from tools import agenda as a
from tools.agenda_demo import BASE, Local, offer, policy
from tools.lead_reader import distinct, identities, integer, require

LIMIT = 320 * 1024
HEAD = (
    '<!doctype html><html lang="ko"><meta charset="utf-8"><title>상품 확인 일정</title>'
)
STAMP = r"(20[0-9]{2}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z)"


def seconds(stamp):
    return int(datetime.fromisoformat(stamp).timestamp())


def parse_html(text):
    head, meta, *lines, tail, empty = text.split("\n")
    require(head == HEAD and tail == "</html>" and empty == "")
    tag = re.fullmatch(r"<p>(https://[a-z0-9.-]+) · 작성 " + STAMP + "</p>", meta)
    require(tag)
    checks = []
    for line in lines:
        row = re.fullmatch(
            r"<p>([1-9][0-9]{0,11}) · ([A-Za-z0-9_.-]+) · 다음 확인 " + STAMP + "</p>",
            line,
        )
        require(row)
        when = seconds(row[3])
        if not checks or checks[-1][0] != when:
            checks.append([when, []])
        checks[-1][1].append([int(row[1]), row[2]])
    return {
        "format": "offerwatch-starts-1",
        "origin": tag[1],
        "created": seconds(tag[2]),
        "checks": checks,
    }


def match(raw, grant, now, *, after=None):
    """No URL lookup or network. Validate all rows, including other products."""
    require(type(raw) is bytes and 0 < len(raw) <= LIMIT and integer(now))
    a.rules(grant, now * 1000)
    text = raw.decode()
    doc = (
        parse_html(text)
        if text.startswith(HEAD)
        else json.loads(text, object_pairs_hook=distinct)
    )
    require(type(doc) is dict and set(doc) == {"format", "origin", "created", "checks"})
    require(doc["format"] == "offerwatch-starts-1" and doc["origin"] == grant["origin"])
    created = doc["created"]
    require(integer(created) and 0 <= now - created < 900)
    if after is not None:
        require(created * 1000 > after)
    require(type(doc["checks"]) is list and 1 <= len(doc["checks"]) <= 2000)
    seen, codes = set(), set()
    last, answer = created, None
    for pair in doc["checks"]:
        require(type(pair) is list and len(pair) == 2)
        start, rows = pair
        require(integer(start) and last < start <= created + 30 * 86400)
        require(type(rows) is list and 1 <= len(rows) <= 2000 - len(seen))
        last, previous = start, 0
        for row in rows:
            identities([row], 2)
            key, sku = row
            require(key > previous and key not in seen and sku.lower() not in codes)
            seen.add(key)
            codes.add(sku.lower())
            previous = key
            if key == grant["item"][0] or sku.lower() == grant["item"][1].lower():
                require(row == grant["item"][:2])
                if (
                    now < start
                    and (start + 1) * 1000 + a.MINIMUM <= grant["until"] * 1000
                ):
                    answer = start
    return answer


def begin(home, grant, allow_change=False):
    require(type(allow_change) is bool)
    result = a.begin(home, grant)
    if allow_change:
        with a.memory.exclusive(home) as fd:
            state = a.state(home)
            require(not state["reads"])
            a.memory.save(home, fd, state | {"allow_change": True})
    return result


def revise(home, raw):
    """An independently approved, newer file can move one remaining check once."""
    with a.memory.exclusive(home / "flight"), a.memory.exclusive(home) as fd:
        state = a.state(home)
        grant = state["policy"]
        now = a.c.millis()
        a.rules(grant, now)
        before = state["next"]
        require(
            state.get("allow_change") is True and state["regular"] and not state["sent"]
        )
        require(
            state["created"] <= state["clock"] <= now
            and before is not None
            and now < before
        )
        require(state["reads"] + 1 == grant["reads"] and not state["spent"])
        hint = match(raw, grant, now // 1000, after=state["clock"])
        require(hint is not None)
        due = a.plan(grant, state["scanned"], state["reads"], hint)
        require(due is not None and due > now and due == hint * 1000 + a.n.SKEW)
        if due != before:
            state.update(clock=now, next=due, allow_change=False)
            a.memory.save(home, fd, state)
        return {
            "state": "revised" if due != before else "unchanged",
            "next": due,
            "reads": state["reads"],
            "spent": state["spent"],
            "alerts": [],
        }


def product(fetch, grant):
    """WooCommerce serializes an empty extension map as an empty array."""

    def normalize(path):
        raw, token = fetch(path)
        value = a.memory.parse(raw)
        if value["extensions"] == []:
            value["extensions"] = {}
        require(type(value["extensions"]) is dict)
        return a.c.compact(value), token

    return a.public(normalize, grant)


def tick(home, raw=None, factory=a.c.HTTPS, read=product):
    # Parse before claiming a read. A bad local file must not spend a request.
    grant = a.state(home)["policy"]
    stamp = a.c.millis() // 1000
    hint = match(raw, grant, stamp) if raw is not None else None

    def public(fetch, p):
        require(grant == p)
        page = read(fetch, p)
        return page | {"check_at": hint if not page["sale"] else None}

    return a.tick(home, factory, reader=public)


def demo():
    start = BASE + 600
    end = start + 300

    def iso(t):
        return datetime.fromtimestamp(t, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    data = {
        "format": "offerwatch-starts-1",
        "origin": a.c.LAB,
        "created": BASE,
        "checks": [[start, [[11, "LEAD-B"]]]],
    }
    html = f"{HEAD}\n<p>{a.c.LAB} · 작성 {iso(BASE)}</p>\n<p>11 · LEAD-B · 다음 확인 {iso(start)}</p>\n</html>\n"

    def trial(raw):
        now = BASE

        def quote(fetch, p, active):
            active()
            return (
                [97500, 2500, 0, 100000],
                {
                    "read": now,
                    "start": start,
                    "end": end,
                    "product": 11,
                    "sku": "LEAD-B",
                    "unit": 97500,
                },
                now * 1000,
            )

        with (
            tempfile.TemporaryDirectory() as tmp,
            patch.object(a.c, "millis", lambda: now * 1000),
            patch.object(a, "quote", quote),
        ):
            home = Path(tmp).resolve() / "watch"
            a.begin(home, policy() | {"reads": 2})
            events = []
            for packet in (raw, None, None):
                r = tick(
                    home,
                    packet,
                    lambda _, now=now: Local(
                        offer(now, start, end) | {"extensions": {}}
                    ),
                )
                events.append(
                    [now - BASE, r["state"], r["reads"], r["spent"], len(r["alerts"])]
                )
                now = r["next"] // 1000 if r["next"] else now + 1
            a.stop(home)
            return events

    results = {}
    for name, raw in (
        ("timer", None),
        ("html", html.encode()),
        ("json", a.c.compact(data)),
    ):
        results[name] = trial(raw)
    return {
        "simulation": True,
        "columns": ["seconds", "state", "reads", "carts", "alerts"],
        "events": results,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    sub = parser.add_subparsers(dest="op", required=True)
    sub.add_parser("demo")
    for name in ("plan", "begin", "tick", "revise", "pending", "stop"):
        cmd = sub.add_parser(name, allow_abbrev=False)
        if name != "plan":
            cmd.add_argument("folder", type=Path)
        if name in ("tick", "plan", "revise"):
            cmd.add_argument("--schedule", type=Path, required=name != "tick")
        if name == "begin":
            cmd.add_argument("--one-change", action="store_true")
            cmd.add_argument("--guest-cart", action="store_true", required=True)
            cmd.add_argument("--recheck", action="store_true", required=True)
        if name == "tick":
            cmd.add_argument(
                "--lab", nargs=4, metavar=("PUBLIC", "CA", "PRIVATE", "CERT")
            )
    opt = parser.parse_args()
    try:
        raw = None
        if getattr(opt, "schedule", None):
            with opt.schedule.open("rb") as f:
                raw = f.read(LIMIT + 1)
        if opt.op in ("plan", "begin"):
            packet = sys.stdin.buffer.read(8193)
            require(len(packet) <= 8192)
            grant = a.memory.parse(packet)
        if hasattr(opt, "folder"):
            home = opt.folder.absolute()
        if opt.op == "demo":
            out = demo()
        elif opt.op == "plan":
            out = {"start": match(raw, grant, a.c.millis() // 1000), "alerts": []}
        elif opt.op == "begin":
            out = begin(home, grant, opt.one_change)
        elif opt.op == "revise":
            out = revise(home, raw)
        elif opt.op == "pending":
            out = {"next": a.pending(home)}
        elif opt.op == "stop":
            out = a.stop(home)
        elif opt.lab:
            require(a.state(home)["policy"]["origin"] == a.c.LAB)
            routes = iter((int(opt.lab[i]), opt.lab[i + 1]) for i in (0, 2))
            out = tick(home, raw, lambda origin: a.c.HTTPS(origin, next(routes)))
        else:
            r = tick(home, raw)
            out = {
                k: r[k] for k in ("state", "reads", "spent", "alerts", "hide", "next")
            }
        print(a.c.compact(out).decode())
    except (
        ValueError,
        KeyError,
        TypeError,
        IndexError,
        AttributeError,
        RecursionError,
        OverflowError,
        OSError,
        http.client.HTTPException,
    ):
        parser.exit(2, "No verified result. Check the local schedule and grant.\n")


if __name__ == "__main__":
    main()
