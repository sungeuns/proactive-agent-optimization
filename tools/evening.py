"""A single user-chosen check time with an optional exception for an early deadline."""

import argparse
import base64
import hmac
import http.client
import time
from pathlib import Path

from tools import cutoff as k
from tools import retime as host
from tools.bell import c, integer, memory, require

ACTION = "wc_offerwatch_evening"
FORMAT = "offerwatch-evening-1"
FIELDS = {"product", "sku", "instance", "start", "previous", "end", "read"}
MINIMUM = 3000 + k.GUARD + 250
BUFFER = 1000


def validate(p, now):
    require(
        type(p) is dict
        and set(p)
        == {"origin", "item", "shipping", "earliest", "prefer", "lead", "until"}
    )
    memory.check_grant(
        {"origin": p["origin"], "watch": [p["item"]], "until": p["until"]}, now // 1000
    )
    require(
        integer(p["shipping"], 0)
        and integer(p["prefer"])
        and integer(p["earliest"])
        and integer(p["lead"], 6)
        and p["lead"] <= 7 * 86400
    )
    require(
        p["earliest"] <= p["prefer"]
        and p["prefer"] + p["lead"] <= p["until"]
        and p["until"] * 1000 <= now + 30 * 86400000
    )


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
    envelope = memory.parse(raw)
    require(set(envelope) == {"action", "arg"} and envelope["action"] == ACTION)
    m = envelope["arg"]
    require(
        type(m) is dict
        and set(m) == FIELDS
        and type(m["sku"]) is str
        and type(m["instance"]) is str
        and k.UUID.fullmatch(m["instance"])
    )
    require(
        all(integer(m[x]) for x in ("product", "start", "end", "read"))
        and integer(m["previous"], 0)
    )
    require(
        m["start"] <= m["read"] < m["end"]
        and m["previous"] != m["end"]
        and (not m["previous"] or m["previous"] > m["read"])
    )
    return m


def target(p, end, early):
    preferred = p["prefer"]
    if early:
        preferred = max(p["earliest"], min(preferred, end - p["lead"]))
    return preferred * 1000


def begin(home, p, keyfile, *, early=False, retry=False):
    now = c.millis()
    validate(p, now)
    require(type(early) is bool and type(retry) is bool and (not retry or early))
    require(now < p["prefer"] * 1000)
    binding = host.pin(host.credential(keyfile), p)
    home.mkdir(mode=0o700)
    with memory.exclusive(home) as fd:
        (home / "flight").mkdir(mode=0o700)
        memory.save(
            home,
            fd,
            {
                "format": FORMAT,
                "created": now,
                "clock": now,
                "pin": binding,
                "policy": p,
                "early": early,
                "limit": 2 if retry else 1,
                "spent": 0,
                "event": None,
                "next": None,
                "phase": "armed",
                "expires": None,
            },
        )
    return {"state": "armed", "next": None}


def state(home):
    s = memory.current(home)
    require(s.get("format") == FORMAT)
    return s


def stop(home):
    with memory.exclusive(home) as fd:
        state(home)
        memory.save(home, fd, {"stopped": True})
    return {"state": "stopped", "next": None, "alerts": [], "hide": [1]}


def receive(home, keyfile, raw, signature):
    key = host.credential(keyfile)
    m = verify(key, raw, signature)
    with memory.exclusive(home / "flight"), memory.exclusive(home) as fd:
        s = state(home)
        p = s["policy"]
        now = c.millis()
        validate(p, now)
        require(
            hmac.compare_digest(host.pin(key, p), s["pin"])
            and [m["product"], m["sku"]] == p["item"][:2]
            and s["created"] <= s["clock"] <= now
            and now - 60000 < m["read"] * 1000 <= now
        )

        def result(status, hide=False):
            return {
                "state": status,
                "next": s["next"],
                "hide": [1] if hide else [],
                "alerts": [],
            }

        old = s["event"]
        if not old:
            if m["previous"] or m["start"] * 1000 <= s["created"] + BUFFER:
                return result("unmatched")
        elif m["instance"] != old["instance"] or m["start"] != old["start"]:
            return result("unmatched")
        linked = not old or (m["previous"] == old["end"] and m["read"] > old["read"])
        if s["phase"] == "sent":
            # A missed link cannot extend the display. A fresh shortening can retire it.
            hide = m["end"] * 1000 - BUFFER < s["expires"]
            # Server time can cross a second before the cart arrives. A message
            # overlapping that round trip may close a display, never prolong it.
            if not linked and not (
                hide and m["read"] >= s.get("cart_from", old["read"])
            ):
                return result("unmatched")
            s.update(event=m, clock=now, phase="retired" if hide else "sent")
            memory.save(home, fd, s)
            return result("retired" if hide else "sent", hide)
        if not linked:
            return result("unmatched")
        if s["phase"] not in ("armed", "planned"):
            return result("done")
        due = target(p, m["end"], s["early"])
        status = (
            "scheduled"
            if not old
            else "earlier"
            if due < s["next"]
            else "later"
            if due > s["next"]
            else "same"
        )
        s.update(event=m, clock=now, next=due, phase="planned")
        memory.save(home, fd, s)
        return result(status)


def cart(fetch, p, active):
    def collect(path, token, body):
        raw, key = fetch(path, token, body)
        if path.endswith("/add-item"):
            item = memory.parse(raw)["items"][0]
            prices = item["prices"]
            require(
                prices["currency_code"] == "KRW"
                and integer(prices["currency_minor_unit"], 0)
                and prices["currency_minor_unit"] == 0
                and c.money(prices["price"]) == c.money(item["totals"]["line_total"])
            )
        return raw, key

    values, key = k.s.quote(collect, None, p, active)
    if values[-1] > p["item"][2]:
        return values, None
    checked, _, proof = k.recheck(fetch, key, p, active, True)
    require(values == checked)
    return values, proof


def tick(home, factory=c.HTTPS):
    with memory.exclusive(home / "flight"):
        with memory.exclusive(home) as fd:
            s = state(home)
            p = s["policy"]
            stamp = c.millis()
            require(s["created"] <= s["clock"] <= stamp)
            details = {"at": stamp, "alerts": [], "hide": [], "traffic": []}

            def result(name):
                return details | {"state": name, "next": s["next"], "spent": s["spent"]}

            if stamp + MINIMUM > p["until"] * 1000:
                return result("expired") | {"next": None}
            validate(p, stamp)
            if s["next"] is None or stamp < s["next"]:
                return result("wait" if s["phase"] in ("armed", "planned") else "done")
            m = s["event"]
            require(
                s["phase"] == "planned"
                and s["spent"] < s["limit"]
                and s["next"] == target(p, m["end"], s["early"])
            )
            # Do not silently retry a debit after a crash or a failed request.
            s.update(spent=s["spent"] + 1, phase="consumed", next=None, clock=stamp)
            memory.save(home, fd, s)

        def check():
            now = c.millis()
            require(state(home) == s and stamp <= now < p["until"] * 1000)
            return now

        def active():
            with memory.exclusive(home):
                check()

        transport = factory(p["origin"])
        active()
        values, proof = cart(transport, p, active)
        with memory.exclusive(home) as fd:
            done = check()
            details.update(
                traffic=transport.traffic, values=values, proof=proof, checked=done
            )
            s["clock"] = done

            def finish(name):
                memory.save(home, fd, s)
                return result(name)

            if values[-1] > p["item"][2]:
                return finish("above")
            require(proof is not None)
            if proof["instance"] != m["instance"] or proof["start"] != m["start"]:
                return finish("replaced")
            expires = min(p["until"] * 1000, proof["end"] * 1000 - BUFFER, done + 30000)
            if done + MINIMUM > expires:
                return finish("short")
            actual = target(p, proof["end"], s["early"])
            if stamp < actual:
                if (
                    s["spent"] < s["limit"]
                    and actual > done
                    and proof["end"] > m["end"]
                ):
                    s.update(
                        event=m | {"end": proof["end"], "read": done // 1000},
                        phase="planned",
                        next=actual,
                    )
                    return finish("deferred")
                return finish("premature")
            s.update(
                phase="sent",
                cart_from=stamp // 1000,
                expires=expires,
                event=m | {"end": proof["end"], "read": done // 1000},
            )
            details["alerts"] = [
                {
                    "number": 1,
                    "checked": done,
                    "expires": expires,
                    "hide_by": min(expires - k.GUARD, done + k.DISPLAY),
                    "sku": p["item"][1],
                    "total": values[-1],
                }
            ]
            return finish("checked")


def pending(home):
    with memory.exclusive(home):
        s = state(home)
        now = c.millis()
        require(s["created"] <= s["clock"] <= now)
        return s["next"] if now + MINIMUM <= s["policy"]["until"] * 1000 else None


def run(home, factory=c.HTTPS):
    """Return when there's no pending work. A first accepted event starts the host loop."""
    while True:
        due = pending(home)
        if due is not None and (delta := due - c.millis()) > 0:
            time.sleep(min(0.25, delta / 1000))
            continue
        reply = tick(home, factory)
        if reply["next"] is None:
            return reply


def main():
    cli = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    sub = cli.add_subparsers(dest="action", required=True)
    sub.add_parser("demo")
    for name in ("begin", "receive", "pending", "tick", "run", "stop"):
        cmd = sub.add_parser(name, allow_abbrev=False)
        cmd.add_argument("folder", type=Path)
        if name in ("begin", "receive"):
            cmd.add_argument("--store-key", type=Path, required=True)
        if name == "begin":
            cmd.add_argument("--guest-cart", action="store_true", required=True)
            cmd.add_argument("--allow-early", action="store_true")
            cmd.add_argument("--extension-retry", action="store_true")
        if name == "tick":
            cmd.add_argument("--lab", nargs=2, metavar=("PORT", "CA"))
    args = cli.parse_args()
    try:
        if args.action == "demo":
            from tools.evening_demo import demo

            reply = demo()
        else:
            home = args.folder.absolute()
            if args.action == "begin":
                reply = begin(
                    home,
                    host.read(8192),
                    args.store_key.absolute(),
                    early=args.allow_early,
                    retry=args.extension_retry,
                )
            elif args.action == "receive":
                packet = host.read(2048)
                require(
                    set(packet) == {"signature", "body"} and type(packet["body"]) is str
                )
                reply = receive(
                    home,
                    args.store_key.absolute(),
                    packet["body"].encode(),
                    packet["signature"],
                )
            elif args.action == "pending":
                reply = {"next": pending(home)}
            elif args.action == "stop":
                reply = stop(home)
            elif args.action == "tick" and args.lab:
                require(state(home)["policy"]["origin"] == c.LAB)
                reply = tick(
                    home,
                    lambda origin: c.HTTPS(origin, (int(args.lab[0]), args.lab[1])),
                )
            else:
                full = (tick if args.action == "tick" else run)(home)
                reply = {
                    key: full[key]
                    for key in ("state", "next", "spent", "alerts", "hide")
                }
        print(c.compact(reply).decode())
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
        cli.exit(2, "No confirmed alert. Check the grant, delivery, clock and store.\n")
