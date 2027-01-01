"""Apply signed WooCommerce schedule corrections to an authorized local Agenda watch."""

import argparse
import base64
import hashlib
import hmac
import http.client
import os
import re
import stat
import sys
import time
from pathlib import Path

from tools import agenda as a
from tools.bell import c, integer, memory, require

ACTION = "wc_offerwatch_retime_earlier"
FIELDS = {"product", "sku", "previous", "check_at", "read"}


def credential(path):
    """A dedicated random Woo action secret and the endpoint's configured store."""
    require(path.is_absolute() and path.resolve(strict=True) == path)
    with os.fdopen(
        os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb"
    ) as f:
        s = os.fstat(f.fileno())
        require(
            stat.S_ISREG(s.st_mode)
            and stat.S_IMODE(s.st_mode) == 0o600
            and s.st_uid == os.getuid()
            and s.st_nlink == 1
            and s.st_size <= 512
        )
        raw = f.read(513)
    require(len(raw) <= 512)
    key = memory.parse(raw)
    require(
        set(key) == {"origin", "secret"}
        and type(key["origin"]) is str
        and type(key["secret"]) is str
        and re.fullmatch("[0-9a-f]{64}", key["secret"])
    )
    return key


def pin(key, p):
    require(key["origin"] == p["origin"])
    return hashlib.sha256(key["secret"].encode()).hexdigest()


def verify(key, raw, signature):
    require(
        type(raw) is bytes
        and 0 < len(raw) <= 512
        and type(signature) is str
        and signature.isascii()
        and len(signature) == 44
    )
    code = hmac.digest(key["secret"].encode(), raw, "sha256")
    require(hmac.compare_digest(base64.b64encode(code), signature.encode()))
    packet = memory.parse(raw)
    require(set(packet) == {"action", "arg"} and packet["action"] == ACTION)
    args = packet["arg"]
    require(
        type(args) is dict
        and set(args) == FIELDS
        and type(args["sku"]) is str
        and all(integer(args[k]) for k in FIELDS - {"sku"})
    )
    require(args["read"] < args["check_at"] < args["previous"])
    return args


def begin(home, p, keyfile, *, corrections, late=False, activations=False, last=False):
    require(corrections is True and type(late) is bool and type(last) is bool)
    binding = pin(credential(keyfile), p)
    reply = a.begin(home, p, activations=activations)
    with memory.exclusive(home) as fd:
        (home / "updates").mkdir(mode=0o700)
        s = a.state(home)
        s["retime"] = {
            "pin": binding,
            "late": late,
            "last": last,
            "read": 0,
            "base": None,
            "version": 0,
        }
        memory.save(home, fd, s)
    return reply


def tick(home, factory=c.HTTPS):
    # Serialize only observations and changes. A stop can still interrupt a cart.
    with memory.exclusive(home / "updates"):
        require("retime" in a.state(home))
        r = a.tick(home, factory)
        if "page" in r:
            with memory.exclusive(home) as fd:
                s = a.state(home)
                require(s["reads"] == r["reads"] and s["scanned"] == r["at"])
                # A crash between the debit and this commit leaves a mismatched
                # version. Never use an earlier receipt against a new observation.
                s["retime"].update(base=r["page"]["check_at"], version=r["reads"])
                memory.save(home, fd, s)
        return r


def receive(home, keyfile, raw, signature):
    key = credential(keyfile)
    msg = verify(key, raw, signature)
    with (
        memory.exclusive(home / "updates"),
        memory.exclusive(home / "flight"),
        memory.exclusive(home) as fd,
    ):
        s = a.state(home)
        p, receipt = s["policy"], s["retime"]
        now = c.millis()
        a.rules(p, now)
        require(
            hmac.compare_digest(pin(key, p), receipt["pin"])
            and s["created"] <= s["clock"] <= now
            and [msg["product"], msg["sku"]] == p["item"][:2]
        )
        at, read, original = msg["check_at"], msg["read"], msg["previous"]
        require(now - 60000 < read * 1000 <= now)

        def result(state):
            return {"state": state, "next": s["next"]}

        if (
            s["sent"]
            or not s["regular"]
            or s["next"] is None
            or s["reads"] >= p["reads"]
            or receipt["version"] != s["reads"]
            or receipt["base"] != original
            or original * 1000 <= now
            or read * 1000 <= s["scanned"]
            or read < receipt["read"]
        ):
            return result("unchanged")
        if s["reads"] + 1 == p["reads"] and receipt["last"] is not True:
            return result("reserved")
        late = now >= at * 1000
        if late and not (
            receipt["late"] is True
            and s["reads"] + 1 < p["reads"]
            and now - at * 1000 <= 2000
        ):
            return result("late")
        due = max(
            now,
            at * 1000 + a.n.SKEW,
            max(s["scanned"], s["last"]) + p["interval"] * 1000,
        )
        if due + a.MINIMUM > p["until"] * 1000:
            return result("unchanged")
        moved = due < s["next"]
        # Even an edit beyond the next routine poll can anchor another change.
        receipt.update(base=at, read=read)
        s.update(next=min(due, s["next"]), clock=now)
        memory.save(home, fd, s)
        return result("earlier" if moved else "tracked")


def run(home, factory=c.HTTPS):
    while True:
        due = a.pending(home)
        if due is not None and (wait := due - c.millis()) > 0:
            time.sleep(min(wait / 1000, 0.25))
            continue
        answer = tick(home, factory)
        if answer["alerts"] or answer["next"] is None:
            return answer


def read(limit):
    raw = sys.stdin.buffer.read(limit + 1)
    require(len(raw) <= limit)
    return memory.parse(raw)


def main():
    cli = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    sub = cli.add_subparsers(dest="action", required=True)
    sub.add_parser("demo")
    for name in ("begin", "receive", "wake", "tick", "run", "pending", "stop"):
        cmd = sub.add_parser(name, allow_abbrev=False)
        cmd.add_argument("folder", type=Path)
        if name in ("begin", "receive"):
            cmd.add_argument("--store-key", type=Path, required=True)
        if name == "begin":
            for flag in ("guest-cart", "recheck", "corrections"):
                cmd.add_argument("--" + flag, action="store_true", required=True)
            cmd.add_argument("--activations", action="store_true")
            cmd.add_argument("--grace", action="store_true")
            cmd.add_argument("--last-read", action="store_true")
        if name == "tick":
            cmd.add_argument(
                "--lab", nargs=4, metavar=("PUBLIC", "CA", "PRIVATE", "CERT")
            )
    args = cli.parse_args()
    try:
        action = args.action
        if action == "demo":
            from tools.retime_demo import demo

            answer = demo()
        else:
            home = args.folder.absolute()
            if action == "begin":
                answer = begin(
                    home,
                    read(8192),
                    args.store_key.absolute(),
                    corrections=args.corrections,
                    activations=args.activations,
                    late=args.grace,
                    last=args.last_read,
                )
            elif action == "receive":
                msg = read(2048)
                require(set(msg) == {"body", "signature"} and type(msg["body"]) is str)
                answer = receive(
                    home,
                    args.store_key.absolute(),
                    msg["body"].encode(),
                    msg["signature"],
                )
            elif action == "wake":
                answer = a.wake(home, read(1024))
            elif action == "stop":
                answer = a.stop(home)
            elif action == "pending":
                answer = {"next": a.pending(home)}
            elif action == "tick" and args.lab:
                require(a.state(home)["policy"]["origin"] == c.LAB)
                routes = iter([(int(args.lab[i]), args.lab[i + 1]) for i in (0, 2)])
                answer = tick(home, lambda origin: c.HTTPS(origin, next(routes)))
            else:
                event = (tick if action == "tick" else run)(home)
                answer = {
                    k: event[k]
                    for k in ("state", "reads", "spent", "alerts", "hide", "next")
                }
        print(c.compact(answer).decode())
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
        cli.exit(2, "No new authority. Check store key, timing, scope or delivery.\n")
