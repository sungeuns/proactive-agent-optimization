"""Local experimental price watch. Feed private JSON via stdin, never from a seller command."""

import argparse
import fcntl
import json
import os
import secrets
import stat
import sys
import tempfile
import time
from contextlib import contextmanager
from pathlib import Path

from tools.lead_reader import (
    MAX,
    distinct,
    identities,
    integer,
    require,
    select,
    unpack,
)

CONTEXT = "KR-guest-one-no-coupon-KRW"
DURATION = 30_000
MARKER = "offerwatch-revisit-1"


def parse(raw):
    require(type(raw) is bytes and len(raw) <= MAX)
    obj = json.loads(raw.decode(), object_pairs_hook=distinct)
    require(type(obj) is dict)
    return obj


def check_grant(grant, now):
    # Validate the private policy with the exact same rules as selection.
    require(type(grant) is dict and type(grant.get("origin")) is str)
    identities(grant.get("watch"), 3)
    sample = {
        "format": "offerwatch-kr-1",
        "origin": grant["origin"],
        "read": now,
        "rows": [[*grant["watch"][0][:2], 1, 0, now + 1]],
    }
    select(json.dumps(sample).encode(), grant, now)


@contextmanager
def exclusive(folder):
    require(folder.is_absolute() and folder.resolve(strict=True) == folder)
    fd = os.open(folder, os.O_DIRECTORY | os.O_NOFOLLOW | os.O_RDONLY)
    try:
        st = os.fstat(fd)
        require(st.st_uid == os.getuid() and stat.S_IMODE(st.st_mode) == 0o700)
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield fd
    finally:
        os.close(fd)


def save(folder, fd, obj):
    raw = json.dumps(obj, separators=(",", ":")).encode()
    require(len(raw) <= MAX)
    with tempfile.NamedTemporaryFile(dir=folder, delete=False) as out:
        out.write(raw)
        out.flush()
        os.fsync(out.fileno())
    os.replace(out.name, folder / "watch.json")
    os.fsync(fd)


def current(folder):
    path = folder / "watch.json"
    st = path.lstat()
    require(
        stat.S_ISREG(st.st_mode)
        and st.st_nlink == 1
        and st.st_uid == os.getuid()
        and stat.S_IMODE(st.st_mode) == 0o600
        and st.st_size <= MAX
    )
    return parse(path.read_bytes())


def plan(state, raw, now, direct):
    policy = state["grant"]
    expires = min(now + DURATION, policy["until"] * 1000)
    page = {}
    if direct:
        require(not raw and state["direct"] is True)
    else:
        select(raw, policy, now // 1000)
        doc = unpack(raw)
        require(doc["read"] >= state["published"])
        state["published"] = doc["read"]
        page = {row[0]: row for row in doc["rows"]}
    work = []
    for i, sku, cap in policy["watch"]:
        side, used, _ = state["history"][str(i)]
        if used >= state["limit"]:
            continue
        if not direct:
            if i not in page:
                continue
            _, _, unit, freight, until = page[i]
            # A public list can ask for a new quote on either crossing.
            # It cannot change which side of the cap we last confirmed.
            if side is not None and side == (unit + freight <= cap):
                continue
            expires = min(expires, until * 1000)
        work.append([i, sku])
    batch = {
        "origin": policy["origin"],
        "context": CONTEXT,
        "items": work,
        "issued": now,
        "expires": expires,
        "token": secrets.token_hex(16) if work else None,
    }
    state["batch"] = batch if work else None
    return batch


def confirm(state, batch, raw, now):
    require(batch is not None and batch["issued"] <= now < batch["expires"])
    receipt = parse(raw)
    require(set(receipt) == {"token", "origin", "context", "quotes"})
    for field in ("token", "origin", "context"):
        require(receipt[field] == batch[field])
    caps = {i: cap for i, _, cap in state["grant"]["watch"]}
    quotes = receipt["quotes"]
    require(type(quotes) is list)
    if quotes:
        identities(quotes, 7)
    notices = []
    for i, sku, checked, unit, freight, fee, total in quotes:
        require([i, sku] in batch["items"])
        side, used, last = state["history"][str(i)]
        require(
            type(checked) is int
            and last < checked
            and batch["issued"] <= checked <= now
        )
        require(
            integer(unit)
            and integer(freight, 0)
            and integer(fee, 0)
            and integer(total)
            and unit + freight + fee == total
        )
        below = total <= caps[i]
        if below and side is False and used < state["limit"]:
            used += 1
            notices.append(
                {
                    "id": i,
                    "sku": sku,
                    "total": total,
                    "checked": checked,
                    "expires": batch["expires"],
                    "number": used,
                }
            )
        state["history"][str(i)] = [below, used, checked]
    return {"alerts": notices}


def run(folder, action, raw=b"", *, twice=False, direct=False, clock=None):
    get_time = clock or (lambda: time.time_ns() // 1_000_000)
    if action == "start":
        grant = parse(raw)
        check_grant(grant, get_time() // 1000)
        folder.mkdir(mode=0o700)
    with exclusive(folder) as fd:
        now = get_time()
        if action == "start":
            check_grant(grant, now // 1000)
            save(
                folder,
                fd,
                {
                    "schema": MARKER,
                    "grant": grant,
                    "limit": 2 if twice else 1,
                    "direct": direct,
                    "history": {str(i): [None, 0, 0] for i, _, _ in grant["watch"]},
                    "published": 0,
                    "last": now,
                    "batch": None,
                },
            )
            return {
                "registered": len(grant["watch"]),
                "limit": 2 if twice else 1,
                "direct": direct,
            }
        state = current(folder)
        if action == "stop" and state == {"stopped": True}:
            return state
        require(
            state.get("schema") == MARKER
            and set(state)
            == {
                "schema",
                "grant",
                "limit",
                "direct",
                "history",
                "published",
                "last",
                "batch",
            }
        )
        if action == "stop":
            save(folder, fd, {"stopped": True})
            return {"stopped": True}
        require(
            action in ("plan", "confirm")
            and integer(state["limit"])
            and state["limit"] <= 2
        )
        # Burn pending work even on errors, conflicting prepares and process crashes.
        batch, state["batch"] = state["batch"], None
        save(folder, fd, state)
        require(now >= state["last"])
        check_grant(state["grant"], now // 1000)
        state["last"] = now
        if action == "plan":
            result = plan(state, raw, now, direct)
        else:
            result = confirm(state, batch, raw, now)
        save(folder, fd, state)
        return result


def demo():
    origin = "https://offerwatch.invalid"
    grant = {
        "origin": origin,
        "until": 2_000_000_000,
        "watch": [[11, "LEAD-B", 100000]],
    }
    price = [111000, 101500, 100000, 100000, 102200, 111000, 101500, 100000]
    output = {"totals": price}
    with tempfile.TemporaryDirectory() as tmp:

        def clock():
            return t

        for twice in (False, True):
            label = "twice" if twice else "once"
            folder = Path(tmp).resolve() / label
            t = 1_800_000_000_000

            run(
                folder,
                "start",
                json.dumps(grant).encode(),
                twice=twice,
                direct=True,
                clock=clock,
            )
            steps = []
            for index, total in enumerate(price, 1):
                t += 60000
                batch = run(folder, "plan", direct=True, clock=clock)
                if batch["items"]:
                    fee = 2200 if index == 5 else 0
                    freight = (
                        0 if total == 111000 else 4000 if total == 101500 else 2500
                    )
                    reply = {
                        "token": batch["token"],
                        "origin": origin,
                        "context": CONTEXT,
                        "quotes": [
                            [
                                11,
                                "LEAD-B",
                                t,
                                total - freight - fee,
                                freight,
                                fee,
                                total,
                            ]
                        ],
                    }
                    if run(folder, "confirm", json.dumps(reply).encode(), clock=clock)[
                        "alerts"
                    ]:
                        steps.append(index)
            run(folder, "stop", clock=clock)
            output[label] = steps
    return output


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    sub = cli.add_subparsers(dest="action", required=True)
    sub.add_parser("demo", help="Replay two price drops offline")
    for action in ("start", "plan", "confirm", "stop"):
        cmd = sub.add_parser(action, allow_abbrev=False)
        cmd.add_argument("folder", type=Path)
        if action == "start":
            cmd.add_argument(
                "--twice",
                action="store_true",
                help="Allow a second confirmed crossing per SKU",
            )
        if action in ("start", "plan"):
            cmd.add_argument(
                "--direct",
                action="store_true",
                help="Allow (start) or request (plan) independent cart checks",
            )
    args = cli.parse_args()
    try:
        if args.action == "demo":
            result = demo()
        else:
            direct = getattr(args, "direct", False)
            read = args.action in ("start", "confirm") or (
                args.action == "plan" and not direct
            )
            result = run(
                args.folder.absolute(),
                args.action,
                sys.stdin.buffer.read(MAX + 1) if read else b"",
                twice=getattr(args, "twice", False),
                direct=direct,
            )
        print(json.dumps(result, separators=(",", ":")))
    except (ValueError, KeyError, TypeError, RecursionError, OSError, OverflowError):
        cli.exit(
            2,
            "No alert. Verify private permissions, grant, clock, input and current check.\n",
        )


if __name__ == "__main__":
    main()
