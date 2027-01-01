"""One public receipt per product, separate Bell grants and separate guest carts."""

import argparse
import http.client
import re
import sys
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timedelta, timezone
from html.parser import HTMLParser
from pathlib import Path

from tools import ack, bell
from tools import revisit as memory
from tools import store_clock as c
from tools.lead_reader import require

NAME = re.compile("[A-Za-z][a-zA-Z0-9_-]{0,31}")
LIMIT = 1000
FAILURES = (
    OSError,
    ValueError,
    TypeError,
    KeyError,
    IndexError,
    OverflowError,
    AttributeError,
    RecursionError,
    http.client.HTTPException,
)


def start(folder, p):
    require(set(p) == {"origin", "product", "until"})
    cfg = p | {"attempts": 3, "interval": 2}
    ack.validate(cfg, c.millis())
    folder.mkdir(mode=0o700)
    with memory.exclusive(folder):
        for name in ("members", "work"):
            (folder / name).mkdir(mode=0o700)
        return ack.handoff(folder / "inbox", "start", cfg, role="inbox")


def root(folder, msg=None):
    with memory.exclusive(folder / "inbox"):
        state = memory.current(folder / "inbox")
        require(state["format"] == ack.FORMAT and state["role"] == "inbox")
        now = c.millis()
        require(state["updated"] <= now)
        ack.validate(state["policy"], now)
        if msg is not None:
            require(state["packet"]["event"] == msg and now < msg["expires"])
        return state["policy"]


def member(folder, key):
    require(NAME.fullmatch(key))
    return folder / "members" / key


def join(folder, key, p, twice=False):
    with memory.exclusive(folder):
        cfg = root(folder)
        bell.validate(p, c.millis())
        require(
            p["origin"] == cfg["origin"]
            and p["item"][:2] == cfg["product"]
            and p["until"] <= cfg["until"]
        )
        require(len(list((folder / "members").iterdir())) < LIMIT)
        return bell.begin(member(folder, key), p, twice)


def stop(folder, key=None):
    with memory.exclusive(folder):
        if key is not None:
            return bell.stop(member(folder, key))
        return ack.handoff(folder / "inbox", "stop")


class CounterPage(HTMLParser):
    """Locate the exact public block in markup, never in comments or raw text."""

    VOID = frozenset(
        [
            "area",
            "base",
            "br",
            "col",
            "embed",
            "hr",
            "img",
            "input",
            "link",
            "meta",
            "param",
            "source",
            "track",
            "wbr",
        ]
    )
    INERT = frozenset(
        [
            "head",
            "script",
            "style",
            "title",
            "textarea",
            "template",
            "noscript",
            "iframe",
            "object",
            "svg",
            "math",
            "xmp",
            "select",
            "datalist",
        ]
    )

    def __init__(self, source, prefix):
        super().__init__()
        self.parents = []
        self.found = False
        self.source = source
        self.prefix = prefix
        self.lines = [0] + [m.end() for m in re.finditer("\n", source)]

    def handle_starttag(self, tag, attrs):
        hidden = tag in self.INERT or any(
            k in ("hidden", "inert")
            or (k == "aria-hidden" and (v or "").lower() == "true")
            or (
                k == "style"
                and re.search(
                    r"(?:display\s*:\s*none|visibility\s*:\s*(?:collapse|hidden)|opacity\s*:\s*0(?:$|\s|;))",
                    v or "",
                    re.IGNORECASE,
                )
            )
            for k, v in attrs
        )
        if tag not in self.VOID:
            self.parents.append((tag, hidden))
        if any(
            k == "class" and "offerwatch-counter" in (v or "").split() for k, v in attrs
        ):
            require(not self.found and not any(v for _, v in self.parents))
            line, col = self.getpos()
            index = self.lines[line - 1] + col
            require(self.source.startswith(self.prefix, index))
            self.after = self.source[index + len(self.prefix) :]
            self.found = True

    def handle_endtag(self, tag):
        for index in range(len(self.parents) - 1, -1, -1):
            if self.parents[index][0] == tag:
                del self.parents[index:]
                return


def from_page(packet, raw):
    """Use only a publisher-bound Counter line for the same product and revision."""
    msg = packet["event"]
    require("total" not in msg)
    bell.unpack(msg, msg["origin"], msg["product"], c.millis())
    kind, value, _ = c.hint(raw, [*msg["product"], 1], "auto")
    if kind != "line":
        require(b"offerwatch-counter" not in raw)
        return packet
    prefix = (
        f'<div class="offerwatch-counter" data-checked="{msg["ready"]}" data-expires="{msg["expires"]}">'
        f"<p>한국 비회원 1개 · {msg['product'][1]} · 배송 포함 {value:,}원</p>"
    ).encode()
    require(raw.count(b'class="offerwatch-counter"') == 1 and raw.count(prefix) == 1)
    source = raw.decode()
    scanner = CounterPage(source, prefix.decode())
    scanner.feed(source)
    scanner.close()
    require(scanner.found)

    def kst(stamp):
        return datetime.fromtimestamp(
            stamp // 1000, timezone(timedelta(hours=9))
        ).strftime("%Y-%m-%d %H:%M:%S")

    stamp = f"<p>한국 시각 {kst(msg['ready'])} 확인 · {kst(msg['expires'])}까지 참고 · 결제 전 재확인</p></div>"
    details = re.match(
        r"<p>시험 배송지 04524 · 배송비 ([0-9,]+)원 · 추가비 ([0-9,]+)원 · 쿠폰 없음</p>"
        + re.escape(stamp),
        scanner.after,
    )
    require(details and sum(c.formatted(n) for n in details.groups()) < value)
    return packet | {"event": msg | {"total": value}}


def store(folder, packet):
    with memory.exclusive(folder):
        return ack.handoff(folder / "inbox", "store", packet)


def choose(state, msg, stamp, all_members=False):
    if state == {"stopped": True}:
        return "closed"
    require(state["format"] == bell.FORMAT)
    p = state["policy"]
    if stamp >= p["until"] * 1000:
        return "closed"
    require(state["grant"] == bell.validate(p, stamp) and state["started"] <= stamp)
    product, sku, cap = p["item"]
    side, used, checked = state["history"][str(product)]
    if msg is None:
        # Never turn an event into a registration visit.
        return "visit" if state["spent"] == 0 else "already"
    ready = bell.unpack(msg, p["origin"], [product, sku], stamp)
    if side is None:
        return "unregistered"
    if ready < max(checked, state["started"]) or ready <= state["seen"]:
        return "old"
    if all_members:
        return "hear"
    if used >= state["limit"] or state["spent"] >= p["budget"]:
        return "done"
    if bell.same_side(side, msg, cap):
        return "same"
    if stamp < state["last"] + 1000 * p["interval"]:
        return "wait"
    return "hear"


def dispatch(folder, *, visit=False, broadcast=False, factory=c.HTTPS, lab=False, emit):
    """Emit private results to a trusted local operator. Only store() replies upstream."""
    with memory.exclusive(folder / "work"):
        with memory.exclusive(folder):
            config = root(folder)
            msg = None if visit else ack.handoff(folder / "inbox", "read")
            keys = sorted(v.name for v in (folder / "members").iterdir())
            require(len(keys) <= LIMIT)
        if not visit and msg is None:
            emit({"idle": True})
            return

        def process(key):
            try:
                path = member(folder, key)
                with memory.exclusive(path):
                    s = memory.current(path)
                    if s != {"stopped": True}:
                        p = s["policy"]
                        require(
                            p["origin"] == config["origin"]
                            and p["item"][:2] == config["product"]
                            and p["until"] <= config["until"]
                        )
                    op = choose(s, msg, c.millis(), broadcast)
                if op not in ("visit", "hear"):
                    return {"state": op}

                def guarded(origin):
                    fetch = factory(origin)

                    def request(*args, **kwargs):
                        root(folder, msg)
                        return fetch(*args, **kwargs)

                    request.traffic = fetch.traffic
                    return request

                return bell.tick(path, op, msg, factory=guarded)
            except FAILURES:
                return {"state": "failed"}

        with ThreadPoolExecutor(max_workers=4) as pool:
            jobs = {pool.submit(process, key): key for key in keys}
            for job in as_completed(jobs):
                key = jobs[job]
                result = job.result()
                out = {
                    "member": key,
                    "state": result["state"],
                    "alerts": result.get("alerts", []),
                }
                with memory.exclusive(folder):
                    try:
                        root(folder, msg)
                        if out["alerts"]:
                            path = member(folder, key)
                            with memory.exclusive(path):
                                live = bell.current(path)
                                require(c.millis() < live["policy"]["until"] * 1000)
                                require(
                                    all(
                                        c.millis() < a["expires"] for a in out["alerts"]
                                    )
                                )
                        if lab:
                            out.update(result, finished=c.millis())
                    except FAILURES:
                        out = {"member": key, "state": "withdrawn", "alerts": []}
                    emit(out)


def demo():
    stamp = 1900000000000
    event = {
        "origin": c.LAB,
        "product": [11, "LEAD-B"],
        "ready": stamp,
        "expires": stamp + 75000,
        "total": 100000,
    }
    counts = {}
    for seats in (1, 10, 100, 1000):
        modes = []
        for broadcast, price in ((True, True), (False, False), (False, True)):
            msg = event if price else {k: v for k, v in event.items() if k != "total"}
            calls = 0
            for i in range(seats):
                item = [11, "LEAD-B", 100000 if i == 0 else 99999]
                p = {
                    "origin": c.LAB,
                    "item": item,
                    "until": stamp // 1000 + 60,
                    "budget": 4,
                    "interval": 2,
                }
                s = {
                    "format": bell.FORMAT,
                    "policy": p,
                    "grant": bell.validate(p, stamp),
                    "started": stamp - 9000,
                    "history": {"11": [False, 0, stamp - 5000]},
                    "spent": 1,
                    "last": stamp - 6000,
                    "limit": 2,
                    "seen": 0,
                }
                calls += choose(s, msg, stamp, broadcast) == "hear"
            modes.append(calls)
        counts[seats] = {"every": modes[0], "notice": modes[1], "total": modes[2]}
    return counts


def line():
    raw = sys.stdin.buffer.read(bell.MAX_LINE + 1)
    require(len(raw) <= bell.MAX_LINE and raw.endswith(b"\n") and raw.count(b"\n") == 1)
    return memory.parse(raw)


def main():
    cli = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    sub = cli.add_subparsers(dest="op", required=True)
    sub.add_parser("demo")
    for key in ("start", "join", "store", "visit", "run", "stop"):
        parser = sub.add_parser(key, allow_abbrev=False)
        parser.add_argument("folder", type=Path)
        if key == "store":
            parser.add_argument("--page", type=Path)
        if key == "join":
            parser.add_argument("name")
            parser.add_argument("--twice", action="store_true")
        if key in ("join", "visit", "run"):
            parser.add_argument("--guest-cart", action="store_true", required=True)
        if key in ("visit", "run"):
            parser.add_argument("--lab", nargs=2, metavar=("PORT", "CA"))
        if key == "run":
            parser.add_argument("--broadcast", action="store_true")
        if key == "stop":
            parser.add_argument("name", nargs="?")
    a = cli.parse_args()

    def emit(row):
        print(c.compact(row).decode(), flush=True)

    try:
        if a.op == "demo":
            emit(demo())
            return
        folder = a.folder.absolute()
        if a.op == "start":
            emit(start(folder, line()))
        elif a.op == "join":
            emit(join(folder, a.name, line(), a.twice))
        elif a.op == "stop":
            emit(stop(folder, a.name))
        elif a.op == "store":
            pkt = line()
            if a.page:
                require(a.page.is_file() and not a.page.is_symlink())
                with a.page.open("rb") as f:
                    pkt = from_page(pkt, f.read(c.LIMIT + 1))
            emit(store(folder, pkt))
        else:

            def factory(origin):
                return c.HTTPS(origin, (int(a.lab[0]), a.lab[1]) if a.lab else None)

            dispatch(
                folder,
                visit=a.op == "visit",
                broadcast=getattr(a, "broadcast", False),
                factory=factory,
                lab=bool(a.lab),
                emit=emit,
            )
    except FAILURES:
        cli.exit(2, "Check group, grant, input and time.\n")


if __name__ == "__main__":
    main()
