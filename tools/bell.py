"""A local authorized watch. A seller event is never a quote or a command."""

import argparse
import http.client
import sys
from pathlib import Path

from tools import counter
from tools import revisit as memory
from tools import store_clock as c
from tools.lead_reader import identities, integer, require

FORMAT = "offerwatch-bell-1"
MAX_LINE = 1024
now = c.millis


def validate(p, stamp):
    require(set(p) == {"origin", "item", "until", "budget", "interval"})
    grant = {"origin": p["origin"], "watch": [p["item"]], "until": p["until"]}
    memory.check_grant(grant, stamp // 1000)
    require(integer(p["budget"]) and p["budget"] <= 100)
    require(integer(p["interval"]) and p["interval"] <= 3600)
    require(p["until"] * 1000 <= stamp + 86400000)
    return grant


def unpack(msg, origin, product, stamp, *, incoming=False):
    base = {"origin", "product", "ready", "expires"}
    require(type(msg) is dict and set(msg) in (base, base | {"total"}))
    identities([msg["product"]], 2)
    require(msg["origin"] == origin and msg["product"] == product)
    if "total" in msg:
        require(integer(msg["total"]))
    ready, end = msg["ready"], msg["expires"]
    require(type(ready) is int and type(end) is int)
    require(0 < ready <= stamp and ready < end <= ready + 90000)
    require(incoming or stamp < end)
    return ready


def publish(folder, *, omit=False):
    """Export an already collected Counter observation. No new remote request."""
    with memory.exclusive(folder):
        source = counter.current(folder)
        p, q = source["policy"], source["quote"]
        stamp = now()
        counter.validate(p, stamp)
        require(q and q["began"] == source["last"] <= q["ready"])
        require(q["expires"] == min(p["until"] * 1000, q["began"] + p["ttl"] * 1000))
        unit, freight, fee, total = q["values"]
        require(integer(unit) and integer(freight, 0) and integer(fee, 0))
        require(integer(total) and unit + freight + fee == total)
        msg = {
            "origin": p["origin"],
            "product": p["product"],
            "ready": q["ready"],
            "expires": q["expires"],
        }
        if not omit:
            msg["total"] = total
        unpack(msg, p["origin"], p["product"], stamp)
        return msg


def begin(folder, p, twice=False):
    stamp = now()
    grant = validate(p, stamp)
    folder.mkdir(mode=0o700)
    with memory.exclusive(folder) as fd:
        (folder / "flight").mkdir(mode=0o700)
        limit = 2 if twice else 1
        memory.save(
            folder,
            fd,
            {
                "format": FORMAT,
                "direct": True,
                "policy": p,
                "grant": grant,
                "limit": limit,
                "spent": 0,
                "last": 0,
                "seen": 0,
                "started": stamp,
                "history": {str(p["item"][0]): [None, 0, 0]},
            },
        )
    return {"active": True, "limit": limit}


def current(folder):
    s = memory.current(folder)
    require(s.get("format") == FORMAT)
    return s


def stop(folder):
    with memory.exclusive(folder) as fd:
        current(folder)
        memory.save(folder, fd, {"stopped": True})
    return {"stopped": True}


def tick(folder, action, msg=None, factory=c.HTTPS):
    require(action in ("visit", "recover", "hear"))
    with memory.exclusive(folder / "flight"):
        with memory.exclusive(folder) as fd:
            s = current(folder)
            p = s["policy"]
            i, sku, cap = p["item"]
            stamp = now()
            require(s["grant"] == validate(p, stamp) and stamp >= s["started"])
            side, used, _ = s["history"][str(i)]
            deadline = min(p["until"] * 1000, stamp + memory.DURATION)
            record = {"at": stamp, "alerts": [], "traffic": [], "spent": s["spent"]}
            if used >= s["limit"] or s["spent"] >= p["budget"]:
                return record | {"state": "done"}
            if action == "hear":
                ready = unpack(msg, p["origin"], [i, sku], stamp, incoming=True)
                if stamp >= msg["expires"]:
                    return record | {"state": "expired"}
                if ready <= s["seen"] or ready < s["started"]:
                    return record | {"state": "old"}
                require(
                    side is not None
                )  # an explicit first visit establishes the baseline
                deadline = min(deadline, msg["expires"])
                if same_side(side, msg, cap):
                    s["seen"] = ready
                    memory.save(folder, fd, s)
                    return record | {"state": "skip"}
            else:
                require(msg is None)
                if action == "recover" and side is not True:
                    return record | {"state": "skip"}
            if stamp < s["last"] + p["interval"] * 1000:
                return record | {"state": "wait"}
            if action == "hear":
                s["seen"] = ready
            s["last"] = stamp
            s["spent"] += 1
            memory.save(folder, fd, s)

        def active():
            require(stamp <= now() < deadline and current(folder) == s)

        fetch = factory(p["origin"])
        values = c.fresh(fetch, {"item": p["item"], "postal": counter.POSTAL}, active)
        checked = now()
        with memory.exclusive(folder) as fd:
            active()
            require(checked < deadline)
            batch = memory.plan(s, b"", stamp, True)
            batch["expires"] = deadline
            raw = c.compact(
                {
                    "origin": p["origin"],
                    "token": batch["token"],
                    "context": memory.CONTEXT,
                    "quotes": [[i, sku, checked, *values]],
                }
            )
            alert = memory.confirm(s, batch, raw, now())
            del s["batch"]
            memory.save(folder, fd, s)
            return (
                record
                | alert
                | {
                    "state": "checked",
                    "traffic": fetch.traffic,
                    "values": values,
                    "spent": s["spent"],
                }
            )


def same_side(side, msg, cap):
    return "total" in msg and (msg["total"] <= cap) == side


def demo():
    """Offline worked example with known cart truth, no accounts or sockets."""
    out = {}
    for mode in ("notice", "total", "lost", "recover"):
        side, carts, alerts = None, 0, []
        for t, amount in (
            (0, 102200),
            (8, 103300),
            (17, 100000),
            (25, 102200),
            (60, 102200),
            (72, 100000),
            (81, 102200),
        ):
            if carts >= 4 or len(alerts) == 2:
                break
            if t == 25 and mode in ("lost", "recover"):
                continue
            if t == 60 and (mode != "recover" or side is not True):
                continue
            msg = {"total": amount} if mode != "notice" and t != 60 else {}
            if same_side(side, msg, 100000):
                continue
            carts += 1
            if side is False and amount <= 100000:
                alerts.append(t)
            side = amount <= 100000
        out[mode] = {"carts": carts, "alert_at_seconds": alerts}
    return out


def main():
    cli = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    sub = cli.add_subparsers(dest="action", required=True)
    sub.add_parser("demo")
    for name in ("publish", "start", "stop", "visit", "recover", "hear", "listen"):
        parser = sub.add_parser(name, allow_abbrev=False)
        parser.add_argument("folder", type=Path)
        if name == "start":
            parser.add_argument("--guest-cart", action="store_true", required=True)
            parser.add_argument("--twice", action="store_true")
        elif name == "publish":
            parser.add_argument("--omit-total", action="store_true")
        elif name != "stop":
            parser.add_argument(
                "--lab",
                nargs=2,
                metavar=("PORT", "CA"),
                help="Only offerwatch.invalid on loopback",
            )
    a = cli.parse_args()
    try:
        if a.action == "demo":
            print(c.compact(demo()).decode())
            return
        folder = a.folder.absolute()
        if a.action == "publish":
            data = publish(folder, omit=a.omit_total)
            require(now() < data["expires"])
        elif a.action == "start":
            data = begin(folder, memory.parse(sys.stdin.buffer.read(65537)), a.twice)
        elif a.action == "stop":
            data = stop(folder)
        else:

            def factory(origin):
                return c.HTTPS(origin, (int(a.lab[0]), a.lab[1]) if a.lab else None)

            action = "hear" if a.action == "listen" else a.action
            while True:
                msg = None
                if action == "hear":
                    raw = sys.stdin.buffer.readline(MAX_LINE + 1)
                    if not raw and a.action == "listen":
                        return
                    require(0 < len(raw) <= MAX_LINE and raw.endswith(b"\n"))
                    msg = memory.parse(raw)
                    if a.action == "hear":
                        require(not sys.stdin.buffer.read(1))
                reply = tick(folder, action, msg, factory)
                with memory.exclusive(folder):
                    check = now()
                    require(check < current(folder)["policy"]["until"] * 1000)
                    require(all(check < r["expires"] for r in reply["alerts"]))
                    result = (
                        reply | {"finished": check}
                        if a.lab
                        else {k: reply[k] for k in ("state", "alerts")}
                    )
                    print(c.compact(result).decode(), flush=True)
                if a.action != "listen" or reply["state"] == "done":
                    return
        print(c.compact(data).decode(), flush=True)
    except (
        OSError,
        ValueError,
        TypeError,
        KeyError,
        IndexError,
        OverflowError,
        AttributeError,
        http.client.HTTPException,
        RecursionError,
    ):
        cli.exit(2, "Check consent, timing, store and input. No notification.\n")


if __name__ == "__main__":
    main()
