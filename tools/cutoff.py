"""Time and distinguish two approved sale alerts. Only the local owner controls the screen."""

import argparse
import html
import http.client
import os
import re
import secrets
import socket
import sys
from pathlib import Path

from tools import sprint as s
from tools.bell import c, integer, memory, require, unpack

GUARD = 150
DISPLAY = 9000
MODES = ("plain", "time", "key", "cart")
UUID = re.compile("[a-f0-9]{8}-[a-f0-9]{4}-4[a-f0-9]{3}-[89ab][a-f0-9]{3}-[a-f0-9]{12}")
EXTRA = {"instance", "start", "end"}
MARKUP = re.compile(r'<data value="([^"]+)">[^<>]+</data>')


def project(event, mode):
    """The same seller observation, with a known set of optional fields removed."""
    require(mode in MODES)
    fields = {"key": EXTRA, "time": {"end"}, "cart": set(), "plain": set()}[mode]
    return {k: v for k, v in event.items() if k not in EXTRA - fields}


def line(msg, markup=False):
    data = c.compact(msg)
    if markup:
        label = "행사 종료" if "cancel" in msg else f"배송 포함 {msg['total']:,}원"
        text = f'<data value="{html.escape(data.decode())}">{msg["product"][1]} · {label}</data>'
        data = text.encode()
    require(0 < len(data) < 1024)
    return data + b"\n"


def parse(raw, markup=False):
    require(raw.endswith(b"\n") and len(raw) <= 1024)
    if not markup:
        return memory.parse(raw)
    match = MARKUP.fullmatch(raw[:-1].decode())
    require(match)
    data = memory.parse(html.unescape(match.group(1)).encode())
    require(line(data, True) == raw)
    return data


def validate(msg, p, mode, stamp):
    require(type(msg) is dict and mode in MODES)
    stop = "cancel" in msg
    expected = {"origin", "product", "ready", "expires"}
    if mode == "key":
        expected.add("instance")
        require(type(msg["instance"]) is str and UUID.fullmatch(msg["instance"]))
        if not stop:
            expected.add("start")
            require(integer(msg["start"]) and msg["start"] * 1000 <= msg["ready"])
    if stop:
        expected.add("cancel")
        require(msg["cancel"] is True)
    else:
        expected.add("total")
        if mode in ("time", "key"):
            expected.add("end")
            require(integer(msg["end"]) and msg["ready"] < msg["end"] * 1000)
    require(set(msg) == expected)
    unpack(
        {k: v for k, v in msg.items() if k not in EXTRA | {"cancel"}},
        p["origin"],
        p["item"][:2],
        stamp,
        incoming=True,
    )


def windows(data, check, begin, finish):
    item = data["items"][0]
    w = item["extensions"]["offerwatch-window"]
    require(set(w) == {"instance", "campaign", "from", "until", "read", "check"})
    require(
        w["check"] == check
        and type(w["instance"]) is str
        and UUID.fullmatch(w["instance"])
    )
    require(all(integer(w[k]) for k in ("from", "read", "until")))
    require(
        w["from"] <= w["read"] < w["until"]
        and begin // 1000 <= w["read"] <= finish // 1000
    )
    return {"instance": w["instance"], "start": w["from"], "end": w["until"]}


def recheck(fetch, key, p, active, full):
    """Bind the shipping receipt and sale extension to one fresh challenge."""
    nonce = secrets.token_hex(16)
    headers = {
        "Accept": "application/json",
        "Cache-Control": "no-store, no-cache",
        "Cart-Token": s.token(key),
        "X-OfferWatch-Check": nonce,
    }
    conn = http.client.HTTPSConnection(fetch.host, context=fetch.ssl, timeout=5)
    try:
        if fetch.lab:
            sock = socket.create_connection(("127.0.0.1", fetch.lab[0]), timeout=5)
            conn.sock = fetch.ssl.wrap_socket(sock, server_hostname=fetch.host)
        active()
        begin = c.millis()
        conn.request("GET", s.CART, headers=headers)
        with conn.getresponse() as r:
            require(
                r.status == 200 and r.headers.get_content_type() == "application/json"
            )
            require(
                r.getheader("Age", "0") == "0"
                and r.getheader("X-OfferWatch-Rates") == nonce
            )
            raw = r.read(c.LIMIT + 1)
            end = c.millis()
            fetch.traffic.append([begin, end, 200, len(raw)])
            require(0 < len(raw) <= c.LIMIT)
            values = s.inspect_cart(raw, p)
            proof = windows(memory.parse(raw), nonce, begin, end) if full else None
            return values, s.token(r.getheader("Cart-Token")), proof
    finally:
        conn.close()


class Watch:
    def __init__(self, policy, mode, twice, lab=None):
        require(mode in MODES)
        self.mode = mode
        self.lab = lab
        self.p = policy
        self.start = s.mono()
        self.state = s.start(policy, twice, c.millis())
        self.last_clock = self.state["started"]
        self.key = None
        self.shown = []
        self.canceled = set()
        self.ongoing = None
        self.allowed = False

    def retire(self, ref, end, total, hide):
        # A newer change may shorten or invalidate a notice. Never lengthen it here.
        r = self.ongoing
        if (
            r
            and ref == r["instance"]
            and (end * 1000 < r["end"] or total != r["total"])
        ):
            hide.append(r["number"])
            self.ongoing = None

    def supersede(self, msg, hide):
        # Only a current observation for this product may retire its previous display.
        old = self.ongoing
        if old is None:
            return
        ref = msg.get("instance")
        if (
            ref
            and ref != old["instance"]
            and (
                ref in self.shown or ref in self.canceled or msg["start"] < old["start"]
            )
        ):
            return
        if (
            (ref and ref != old["instance"])
            or msg["total"] != old["total"]
            or ("end" in msg and msg["end"] * 1000 < old["end"])
        ):
            hide.append(old["number"])
            self.ongoing = None

    def remaining(self):
        stamp = c.millis()
        require(stamp >= self.last_clock)
        self.last_clock = stamp
        return min(self.state["end"] - stamp, self.start + s.SPAN - s.mono())

    def tick(self, msg, consent, fetch=None):
        p = self.p
        stats = self.state
        require(self.remaining() > 0)
        stamp = c.millis()
        deadline = min(stats["end"], stamp + memory.DURATION)
        consent()
        first = self.key is None
        hide = []
        row = {
            "at": stamp,
            "spent": stats["spent"],
            "hide": hide,
            "alerts": [],
            "traffic": [],
        }

        def result(state):
            return row | {"state": state}

        if first:
            require(msg is None and stats["spent"] == 0)
        else:
            validate(msg, p, self.mode, stamp)
            if msg["ready"] < stats["started"] or msg["expires"] <= stamp:
                return result("expired")
            if "cancel" in msg:
                ref = msg.get("instance")
                if ref:
                    self.canceled.add(ref)
                    require(len(self.canceled) <= 100)
                if self.ongoing and (
                    (ref and ref == self.ongoing["instance"])
                    or (not ref and msg["ready"] >= stats["seen"])
                ):
                    hide.append(self.ongoing["number"])
                    self.ongoing = None
                if not ref:
                    stats["seen"] = max(msg["ready"], stats["seen"])
                return result("cancel")
            if msg["ready"] < stats["seen"]:
                return result("old")
            ref = msg.get("instance")
            if (
                ref
                and self.ongoing
                and ref != self.ongoing["instance"]
                and msg["start"] < self.ongoing["start"]
            ):
                return result("old")
            self.supersede(msg, hide)
            if msg["ready"] == stats["seen"]:
                return result("old")
            if ref and (ref in self.canceled or ref in self.shown):
                stats["seen"] = msg["ready"]
                self.retire(ref, msg["end"], msg["total"], hide)
                return result("duplicate")
            if not self.allowed or msg["total"] > p["item"][2]:
                stats["seen"] = msg["ready"]
                return result("skip")
            if len(self.shown) >= stats["limit"] or stats["spent"] >= p["budget"]:
                return result("done")
            deadline = min(deadline, msg["expires"])
            if "end" in msg:
                deadline = min(deadline, msg["end"] * 1000)
            if stamp + 3000 + GUARD > deadline:
                stats["seen"] = msg["ready"]
                return result("short")
            if (
                self.ongoing
                and self.mode in ("plain", "time")
                and stamp < self.ongoing["end"]
            ):
                stats["seen"] = msg["ready"]
                return result("same")
            if stamp < stats["last"] + p["interval"] * 1000:
                return result("wait")
            stats["seen"] = msg["ready"]

        def active():
            consent()
            require(self.remaining() > 0 and stamp <= c.millis() < deadline)

        stats["spent"] += 1
        row["spent"] = stats["spent"]
        stats["last"] = stamp
        if fetch is None:
            fetch = c.HTTPS(p["origin"], self.lab)
        row["traffic"] = fetch.traffic
        if first:
            values, self.key = s.quote(fetch, None, p, active)
            active()
            self.allowed = values[-1] > p["item"][2]
            row["values"] = values
            return result("baseline")

        full = self.mode in ("key", "cart")
        values, self.key, proof = recheck(fetch, self.key, p, active, full)
        row["values"] = values
        active()
        now = c.millis()
        if values[-1] != msg["total"]:
            if self.ongoing:
                hide.append(self.ongoing["number"])
                self.ongoing = None
            return result("changed")
        if full:
            row["window"] = proof
            require(proof is not None)
            self.supersede(proof | {"total": values[-1]}, hide)
            if self.mode == "key" and any(proof[k] != msg[k] for k in EXTRA):
                return result("changed")
            if (
                proof["start"] * 1000 > msg["ready"]
                or proof["instance"] in self.canceled
            ):
                return result("changed")
            ref = proof["instance"]
            if ref in self.shown:
                self.retire(ref, proof["end"], values[-1], hide)
                return result("duplicate")
            deadline = min(deadline, proof["end"] * 1000)
        if now + 3000 + GUARD > deadline:
            return result("short")
        if self.ongoing:
            hide.append(self.ongoing["number"])
        self.shown.append(ref)
        number = len(self.shown)
        end = (
            proof["end"] * 1000
            if full
            else (msg["end"] * 1000 if "end" in msg else stats["end"])
        )
        self.ongoing = {
            "number": number,
            "instance": ref,
            "start": proof["start"] if full else 0,
            "end": end,
            "total": values[-1],
        }
        row["alerts"].append(
            {
                "sku": p["item"][1],
                "total": values[-1],
                "number": number,
                "checked": now,
                "expires": deadline,
                "hide_by": min(deadline - GUARD, now + DISPLAY),
            }
        )
        return result("checked")


def events(fd, remaining, markup):
    import select

    buf = b""
    while (left := remaining()) > 0:
        if b"\n" in buf:
            raw, buf = buf.split(b"\n", 1)
            yield parse(raw + b"\n", markup)
        else:
            require(len(buf) < 1024)
            if not select.select([fd], [], [], min(500, left) / 1000)[0]:
                continue
            chunk = os.read(fd, 1024)
            if not chunk:
                require(not buf)
                return
            buf += chunk


def run(args):
    folder = args.folder.absolute()
    lab = (int(args.lab[0]), args.lab[1]) if args.lab else None
    with memory.exclusive(folder) as fd:
        policy = memory.current(folder)
        if lab:
            require(policy["origin"] == c.LAB and 1024 <= lab[0] <= 65535)
        watch = Watch(policy, args.mode, args.twice, lab)
        os.close(
            os.open("used", os.O_WRONLY | os.O_EXCL | os.O_CREAT, 0o600, dir_fd=fd)
        )
        os.fsync(fd)

    def active():
        require(memory.current(folder) == policy)

    def remaining():
        active()
        return watch.remaining()

    def deliver(msg):
        row = watch.tick(msg, active)
        require(remaining() > 0)
        now = c.millis()
        require(all(now + 3000 + GUARD <= r["expires"] for r in row["alerts"]))
        data = (
            row | {"finished": now}
            if lab
            else {k: row[k] for k in ("state", "alerts", "hide")}
        )
        print(c.compact(data).decode(), flush=True)

    deliver(None)
    for msg in events(sys.stdin.fileno(), remaining, args.html):
        deliver(msg)


def main():
    cli = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    sub = cli.add_subparsers(dest="action", required=True)
    run_cli = sub.add_parser("watch", allow_abbrev=False)
    run_cli.add_argument("folder", type=Path)
    run_cli.add_argument("--mode", choices=MODES, default="key")
    run_cli.add_argument("--twice", action="store_true")
    run_cli.add_argument("--guest-cart", action="store_true", required=True)
    run_cli.add_argument("--html", action="store_true")
    run_cli.add_argument("--lab", nargs=2, metavar=("PORT", "CA"))
    format_cli = sub.add_parser("encode", allow_abbrev=False)
    format_cli.add_argument("--html", action="store_true")
    sub.add_parser("demo")
    args = cli.parse_args()
    try:
        if args.action == "watch":
            run(args)
        elif args.action == "encode":
            msg = memory.parse(sys.stdin.buffer.read(1025))
            validate(
                msg,
                {"origin": msg["origin"], "item": [*msg["product"], 1]},
                "key",
                c.millis(),
            )
            memory.check_grant(
                {
                    "origin": msg["origin"],
                    "watch": [[*msg["product"], 1]],
                    "until": msg["expires"] // 1000,
                },
                c.millis() // 1000,
            )
            sys.stdout.buffer.write(line(msg, args.html))
        else:
            from tools.cutoff_demo import demo

            print(c.compact(demo()).decode())
    except (
        KeyboardInterrupt,
        ValueError,
        OSError,
        KeyError,
        IndexError,
        TypeError,
        OverflowError,
        AttributeError,
        RecursionError,
        http.client.HTTPException,
    ):
        cli.exit(
            2,
            "Stopped. Hide this watch's notices and check approval, timing and store.\n",
        )


if __name__ == "__main__":
    main()
