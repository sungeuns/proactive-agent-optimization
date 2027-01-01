"""Bounded guest quote sampler for an explicitly approved, isolated Korean Woo store."""

import argparse
import http.client
import sys
import time
from pathlib import Path

from tools import revisit as state
from tools import store_clock as client
from tools.lead_reader import integer, require

FORMAT = "offerwatch-counter-1"
POSTAL = "04524"
now = client.millis


def validate(p, stamp):
    require(set(p) == {"origin", "until", "product", "interval", "budget", "ttl"})
    require(type(p["product"]) is list and len(p["product"]) == 2)
    i, sku = p["product"]
    grant = {"origin": p["origin"], "until": p["until"], "watch": [[i, sku, 1]]}
    state.check_grant(grant, stamp // 1000)
    require(integer(p["interval"]) and 5 <= p["interval"] <= 3600)
    require(integer(p["budget"]) and p["budget"] <= 100)
    require(integer(p["ttl"]) and 3 <= p["ttl"] <= 90)
    require(p["until"] <= stamp // 1000 + 86400)
    return {"origin": p["origin"], "postal": POSTAL, "item": [i, sku, 1]}


def begin(folder, policy):
    validate(policy, now())
    folder.mkdir(mode=0o700)
    with state.exclusive(folder) as fd:
        (folder / "flight").mkdir(mode=0o700)
        state.save(
            folder,
            fd,
            {"format": FORMAT, "policy": policy, "spent": 0, "last": 0, "quote": None},
        )
    return {"active": True}


def current(folder):
    s = state.current(folder)
    require(s.get("format") == FORMAT)
    return s


def stop(folder):
    with state.exclusive(folder) as fd:
        current(folder)
        state.save(folder, fd, {"stopped": True})
    return {"stopped": True}


def sample(folder, factory, *, lab=False):
    with state.exclusive(folder / "flight"):
        with state.exclusive(folder) as fd:
            s = current(folder)
            p = s["policy"]
            began = now()
            item = validate(p, began)
            if s["spent"] >= p["budget"]:
                return {"result": "done"}
            if began < s["last"] + p["interval"] * 1000:
                return {"result": "wait"}
            s["last"] = began
            s["spent"] += 1
            state.save(folder, fd, s)
        deadline = min(began + p["ttl"] * 1000, p["until"] * 1000)

        def active():
            require(
                current(folder) == s and began <= now() < min(deadline, began + 30000)
            )

        try:
            fetch = factory(p["origin"])
            amounts = client.fresh(fetch, item, active)
            require(integer(amounts[-1]))
            with state.exclusive(folder) as fd:
                active()
                quote = {
                    "began": began,
                    "ready": now(),
                    "expires": deadline,
                    "values": amounts,
                }
                require(quote["ready"] < deadline)
                state.save(folder, fd, s | {"quote": quote})
        except Exception:
            # Never revive an authorization that was revoked in flight.
            with state.exclusive(folder) as fd:
                if state.current(folder) == s:
                    state.save(folder, fd, s | {"quote": None})
            raise
        result = {"result": "sampled", "spent": s["spent"], "expires": deadline}
        if lab:
            result.update(quote=quote, traffic=fetch.traffic, saved=now())
        return result


def main():
    cli = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    sub = cli.add_subparsers(dest="op", required=True)
    sub.add_parser("demo")
    for op in ("start", "tick", "follow", "stop"):
        arg = sub.add_parser(op, allow_abbrev=False)
        arg.add_argument("folder", type=Path)
        if op == "start":
            arg.add_argument("--guest-cart", action="store_true", required=True)
        if op in ("tick", "follow"):
            arg.add_argument(
                "--lab",
                nargs=2,
                metavar=("PORT", "CA"),
                help="Loopback on offerwatch.invalid only",
            )
        if op == "follow":
            arg.add_argument("--count", type=int, required=True)
            arg.add_argument("--begin-ms", type=int)
    args = cli.parse_args()
    try:
        if args.op == "demo":
            print(
                client.compact(
                    {
                        "postal": POSTAL,
                        "totals": [97500 + 2500 + fee for fee in (2200, 0, 2200, 0)],
                    }
                ).decode()
            )
            return
        folder = args.folder.absolute()
        if args.op == "start":
            reply = begin(folder, state.parse(sys.stdin.buffer.read(65537)))
        elif args.op == "stop":
            reply = stop(folder)
        else:

            def factory(origin):
                return client.HTTPS(
                    origin, (int(args.lab[0]), args.lab[1]) if args.lab else None
                )

            count = getattr(args, "count", 1)
            require(1 <= count <= 100)
            start = getattr(args, "begin_ms", None) or now()
            p = current(folder)["policy"]
            validate(p, now())
            require(start < p["until"] * 1000)
            for n in range(count):
                due = start + n * p["interval"] * 1000
                if n:
                    due = max(due, current(folder)["last"] + p["interval"] * 1000)
                if due >= p["until"] * 1000:
                    return
                while now() < due:
                    current(folder)
                    time.sleep(max(0, min(1, (due - now()) / 1000)))
                reply = sample(folder, factory, lab=bool(args.lab))
                print(client.compact(reply).decode(), flush=True)
                if reply["result"] == "done":
                    break
            return
        print(client.compact(reply).decode())
    except (
        OSError,
        ValueError,
        TypeError,
        IndexError,
        KeyError,
        AttributeError,
        OverflowError,
        RecursionError,
        http.client.HTTPException,
    ):
        cli.exit(2, "Check the private folder, approval, deadline and test cart.\n")


if __name__ == "__main__":
    main()
