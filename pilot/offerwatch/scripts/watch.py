"""Single approved watch. Read local snapshots only and record at most one match."""

import argparse
import fcntl
import hashlib
import json
import os
import re
import secrets
import stat
import subprocess
import sys
import tempfile
import time
from pathlib import Path

SKU = r"[A-Za-z0-9][A-Za-z0-9_.-]{0,63}"
MARKET = r"[a-z0-9][a-z0-9-]{0,47}"
TARGET = {"market", "sku", "id", "buyer"}
QUOTE = {"observed", "until", "currency"}
MONEY = {"item_krw", "shipping_krw", "discount_krw", "total_krw"}


def demand(value):
    if not value:
        raise ValueError


def integer(n, minimum=1, ceiling=2**53):
    return type(n) is int and minimum <= n < ceiling


def unique(pairs):
    result = dict(pairs)
    demand(len(pairs) == len(result))
    return result


def encode(obj):
    return json.dumps(obj, separators=(",", ":"), sort_keys=True).encode("ascii")


def read(root, name):
    limit = 1048576 if name == "prices" else 8192
    fd = os.open(root / (name + ".json"), os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as stream:
        before = os.fstat(fd)
        demand(stat.S_ISREG(before.st_mode) and 0 < before.st_size <= limit)
        data = stream.read(limit + 1)
        after = os.fstat(fd)
        demand(
            before.st_size == len(data) == after.st_size
            and before.st_ctime_ns == after.st_ctime_ns
        )
    obj = json.loads(data.decode("utf-8"), object_pairs_hook=unique)
    demand(type(obj) is dict)
    return obj


def write(root, name, obj):
    with tempfile.NamedTemporaryFile(dir=root, delete=False) as stream:
        stream.write(encode(obj))
        stream.flush()
        os.fsync(stream.fileno())
    os.replace(stream.name, root / (name + ".json"))
    folder = os.open(root, os.O_DIRECTORY | os.O_NOFOLLOW | os.O_RDONLY)
    try:
        os.fsync(folder)
    finally:
        os.close(folder)


def request(r):
    demand(type(r) is dict and r.keys() == TARGET | {"limit_krw", "until"})
    demand(
        integer(r["id"]) and integer(r["limit_krw"], 1, 10**12) and integer(r["until"])
    )
    for k, pattern in (("market", MARKET), ("sku", SKU), ("buyer", SKU)):
        demand(isinstance(r[k], str) and re.fullmatch(pattern, r[k]))


def window(doc, now):
    start, end = doc["observed"], doc["until"]
    demand(doc["currency"] == "KRW" and integer(start) and integer(end))
    demand(start <= now and start < end <= start + 120)


def advance(s, name, doc, version):
    mark = [version, doc["observed"], hashlib.sha256(encode(doc)).hexdigest()]
    prev = s.get(name)
    if prev:
        if version < prev[0] or (version > prev[0] and mark[1] < prev[1]):
            return False
        if version == prev[0] and mark != prev:
            prev[2] = None
            return False
    s[name] = mark
    return True


def product(doc, r):
    demand(
        doc.keys() == QUOTE | {"market", "format", "items"}
        and doc["format"] == "ow-lab/1"
        and doc["market"] == r["market"]
    )
    demand(type(doc["items"]) is list and 1 <= len(doc["items"]) <= 10000)
    ids, names = set(), set()
    amount = None
    for row in doc["items"]:
        demand(type(row) is list and len(row) == 4)
        key, sku, price, stock = row
        demand(
            integer(key)
            and key not in ids
            and integer(price, 1, 10**12)
            and integer(stock, 0, 2)
        )
        demand(
            type(sku) is str and re.fullmatch(SKU, sku) and sku.casefold() not in names
        )
        ids.add(key)
        names.add(sku.casefold())
        if key == r["id"] and sku == r["sku"] and stock:
            amount = price
    return amount


def checkout(doc, r):
    demand(doc.keys() == QUOTE | TARGET | MONEY | {"stock", "quantity", "revision"})
    demand(integer(doc["id"]) and all(doc[k] == r[k] for k in TARGET))
    demand(
        integer(doc["stock"], 0, 2)
        and integer(doc["quantity"], 1, 2)
        and integer(doc["revision"])
    )
    demand(all(integer(doc[k], 0, 10**12) for k in MONEY))
    demand(doc["item_krw"] > doc["discount_krw"])
    demand(
        doc["total_krw"] == doc["item_krw"] - doc["discount_krw"] + doc["shipping_krw"]
    )


def result(status, **details):
    return dict(status=status, **details)


def poll(root, s, now, clock):
    r = s["request"]
    pub = read(root, "prices")
    amount = product(pub, r)
    window(pub, now)
    if not advance(s, "public", pub, pub["observed"]):
        return result("conflict")
    if now >= pub["until"]:
        return result("stale")
    if amount is None:
        return result("unavailable")
    try:
        cart = read(root, "cart")
    except FileNotFoundError:
        return result("need_cart")
    checkout(cart, r)
    window(cart, now)
    if not advance(s, "private", cart, cart["revision"]):
        return result("conflict")
    until = min(r["until"], cart["until"], pub["until"])
    if (
        cart["observed"] < pub["observed"]
        or cart["item_krw"] != amount
        or now >= cart["until"]
    ):
        return result("need_cart")
    if not cart["stock"]:
        return result("unavailable")
    if cart["total_krw"] > r["limit_krw"]:
        return result("above_limit")
    if not now <= clock() < until:
        return result("stale")
    if "handoff" in s:
        # Only an idempotent local receiver may consume this replayable offer.
        # The ID represents one consent, even if the next quote differs.
        s["handoff"]["issued"] = True
        return result(
            "ready", id=s["handoff"]["id"], total_krw=cart["total_krw"], until=until
        )
    s["matched"] = True
    return result("candidate", total_krw=cart["total_krw"], until=until)


def sample(root, now):
    root.mkdir(mode=0o700)
    target = {"market": "lab-kr", "sku": "QUALIFY", "id": 10, "buyer": "trial"}
    stamp = {"currency": "KRW", "observed": now, "until": now + 120}
    cart = dict(
        target,
        **stamp,
        quantity=1,
        stock=1,
        revision=1,
        item_krw=100000,
        discount_krw=10000,
        shipping_krw=15000,
        total_krw=105000,
    )
    write(root, "request", dict(target, limit_krw=90000, until=now + 3600))
    write(
        root,
        "prices",
        dict(
            stamp,
            market="lab-kr",
            format="ow-lab/1",
            items=[[10, "QUALIFY", 100000, 1]],
        ),
    )
    write(root, "cart", cart)
    write(root, "second", dict(cart, revision=2, shipping_krw=0, total_krw=90000))
    return result("sample")


def tick():
    return int(time.time())


def entry(root, state):
    item = read(root, "inbox")
    demand(
        item.keys() == {"id", "total_krw", "until"}
        and item["id"] == state["handoff"]["id"]
        and integer(item["total_krw"])
        and item["total_krw"] <= state["request"]["limit_krw"]
        and integer(item["until"])
        and item["until"] <= state["request"]["until"]
    )
    return item


def validate_display(state):
    slot = state["display"]
    phase = slot["phase"]
    demand("handoff" in state)
    if phase == "waiting":
        demand(not state["matched"] and slot.keys() == {"phase"})
        return
    demand(state["matched"] and state["handoff"]["issued"])
    demand(re.fullmatch("[0-9a-f]{64}", slot["receipt"]))
    fields = {"phase", "receipt"}
    if phase != "unclaimed":
        demand(phase in ("uncertain", "submitted"))
        demand(re.fullmatch("[0-9a-f]{32}", slot["ticket"]))
        fields.add("ticket")
    demand(slot.keys() == fields)


def display_slot(action, root, state, now, clock, recorded):
    """Called with the directory lock held. Only the local test renderer may claim."""
    slot = state["display"]
    phase = slot["phase"]
    if action == "submitted":
        demand(phase in ("uncertain", "submitted") and recorded == slot["ticket"])
        if phase == "uncertain":
            slot["phase"] = "submitted"
            state["last"] = now
            write(root, "state", state)
        return result("submitted")
    if phase != "unclaimed":
        return result(phase)
    item = entry(root, state)
    demand(
        state["matched"] and hashlib.sha256(encode(item)).hexdigest() == slot["receipt"]
    )
    if now >= item["until"]:
        write(root, "state", dict(state, last=now))
        return result("stale")
    previous = encode(state)
    state["last"] = now
    try:
        offer = poll(root, state, now, clock)
    finally:
        if previous != encode(state):
            write(root, "state", state)
    if offer["status"] != "ready":
        return offer
    deadline = min(offer["until"], item["until"])
    if not now <= clock() < deadline:
        return result("stale")
    # An interrupted call may be ambiguous. Never grant a second attempt.
    ticket = secrets.token_hex(16)
    slot.update(phase="uncertain", ticket=ticket)
    write(root, "state", state)
    if not now <= clock() < deadline:
        return result("stale")
    return result(
        "claimed", ticket=ticket, total_krw=offer["total_krw"], until=deadline
    )


def run(
    action,
    root,
    approved=False,
    clock=tick,
    *,
    handoff=False,
    recorded=None,
    display=False,
):
    demand(not handoff or action == "start")
    demand(not display or handoff)
    demand((action in ("ack", "submitted")) == (recorded is not None))
    demand(root.is_absolute() and root == root.resolve())
    if action == "sample":
        return sample(root, clock())
    fd = os.open(root, os.O_DIRECTORY | os.O_NOFOLLOW | os.O_RDONLY)
    try:
        st = os.fstat(fd)
        demand(st.st_uid == os.geteuid() and st.st_mode & 0o077 == 0)
        fcntl.flock(fd, fcntl.LOCK_EX)
        now = clock()
        if action == "start":
            demand(approved)
            if os.path.lexists(root / "state.json"):
                return result("exists")
            r = read(root, "request")
            request(r)
            demand(now < r["until"] <= now + 30 * 86400)
            state = {"request": r, "last": now, "matched": False}
            if handoff:
                state["handoff"] = {"id": secrets.token_hex(16), "issued": False}
            if display:
                state["display"] = {"phase": "waiting"}
            write(root, "state", state)
            return result("active")
        if action == "stop":
            write(root, "state", {"stopped": True})
            return result("stopped")
        demand(action in ("status", "check", "ack", "deposit", "claim", "submitted"))
        s = read(root, "state")
        if s == {"stopped": True}:
            return result("stopped")
        request(s["request"])
        demand(integer(s["last"]) and type(s["matched"]) is bool)
        slot = s.get("handoff")
        if "handoff" in s:
            demand(
                type(slot) is dict
                and slot.keys() == {"id", "issued"}
                and re.fullmatch("[0-9a-f]{32}", slot["id"])
                and type(slot["issued"]) is bool
            )
        if "display" in s:
            validate_display(s)
        if action == "deposit":
            demand(slot is not None)
        if now < s["last"]:
            return result("clock")
        if now >= s["request"]["until"]:
            write(root, "state", dict(s, last=now))
            return result("expired")
        if action == "ack":
            demand(slot and slot["issued"] and recorded == slot["id"])
            if not s["matched"]:
                if "display" in s:
                    receipt = entry(root, s)
                    s["display"] = {
                        "phase": "unclaimed",
                        "receipt": hashlib.sha256(encode(receipt)).hexdigest(),
                    }
                write(root, "state", dict(s, last=now, matched=True))
            return result("accepted")
        if action in ("claim", "submitted"):
            demand(slot and "display" in s)
            return display_slot(action, root, s, now, clock, recorded)
        if action == "status" and "display" in s and s["matched"]:
            return result(s["display"]["phase"])
        if s["matched"]:
            return result("repeat")
        if action == "status":
            return result("pending" if slot and slot["issued"] else "active")
        previous = encode(s)
        issued = slot and slot["issued"]
        s["last"] = now
        try:
            out = poll(root, s, now, clock)
        finally:
            # Persist a valid public observation even if the private input failed.
            if encode(s) != previous:
                write(root, "state", s)
        if (
            out["status"] in ("candidate", "ready")
            and not now <= clock() < out["until"]
        ):
            s["matched"] = False
            if slot:
                slot["issued"] = issued
            write(root, "state", s)
            return result("stale")
        if action == "deposit" and out["status"] == "ready":
            # Cooperating readers serialize validation, deposit and stop on
            # this directory. An independent inbox keeps the first acceptance.
            inserted = False
            if os.path.lexists(root / "inbox.json"):
                entry(root, s)
            else:
                if not now <= clock() < out["until"]:
                    return result("stale")
                write(root, "inbox", {k: out[k] for k in ("id", "total_krw", "until")})
                inserted = True
            return result("stored", id=out["id"], inserted=inserted)
        return out
    finally:
        os.close(fd)


def follow(root, seconds, *, monotonic=time.monotonic, sleep=time.sleep, clock=tick):
    """One foreground invocation. Release the lock between local reads."""
    demand(integer(seconds, 1, 121))
    end = monotonic() + seconds
    while True:
        out = run("check", root, clock=clock)
        if out["status"] not in ("above_limit", "need_cart", "unavailable", "stale"):
            return out
        remaining = end - monotonic()
        if remaining > 0:
            sleep(min(1, remaining))
        if monotonic() >= end:
            return result("timeout", last=out["status"])


def demo():
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp).resolve() / "demo"

        def step(action):
            return run(action, root, True, lambda: 1900000000)

        step("sample")
        step("start")
        first = step("check")
        os.replace(root / "second.json", root / "cart.json")
        second = step("check")
        third = step("check")
        step("stop")
        fourth = step("check")
        return result(
            "ok",
            sequence=[x["status"] for x in (first, second, third, fourth)],
            total_krw=second["total_krw"],
            sent=0,
        )


def child(root, action, *options, data=b""):
    proc = subprocess.run(
        [
            sys.executable,
            "-I",
            "-B",
            str(Path(__file__).resolve()),
            action,
            "--dir",
            str(root),
            *options,
        ],
        capture_output=True,
        input=data,
        timeout=10,
        check=True,
    )
    demand(len(proc.stdout) <= 512 and not proc.stderr)
    return json.loads(proc.stdout)


def receive(root, defer):
    """One local receiver. Only acknowledge after a durable, deduplicated insert."""
    msg = run("deposit", root)
    if msg["status"] != "stored":
        return msg
    inserted = msg["inserted"]
    if defer:
        return result("stored", inserted=inserted)
    ack = child(root, "ack", data=msg["id"].encode("ascii"))
    return result(ack["status"], inserted=inserted)


def recovery_demo():
    """All commands use separate processes and a private synthetic directory."""
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp).resolve() / "session"
        child(root, "sample")
        child(root, "start", "--approved", "--handoff")
        old = read(root, "cart")
        os.replace(root / "second.json", root / "cart.json")
        child(root, "check")  # Discard the initial result before any deposit.
        write(root, "cart", dict(old, revision=3))
        withheld = child(root, "receive")
        demand(withheld == result("above_limit"))
        write(root, "cart", dict(old, revision=4, shipping_krw=0, total_krw=90000))
        first = child(root, "receive", "--defer-ack")
        snapshot = read(root, "inbox")
        second = child(root, "receive")
        demand(
            first == result("stored", inserted=True)
            and second == result("accepted", inserted=False)
        )
        demand(read(root, "inbox") == snapshot and snapshot["total_krw"] == 90000)
        after = child(root, "check")
        demand(after == result("repeat"))
        child(root, "stop")
        return result(
            "ok",
            withheld=withheld["status"],
            inbox_rows=1,
            inserts=[int(x["inserted"]) for x in (first, second)],
            after_ack=after["status"],
            sent=0,
        )


def resume_demo():
    """Separate local processes. No renderer, network or external notifications."""
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp).resolve() / "session"
        child(root, "sample")
        child(root, "start", "--approved", "--handoff", "--display-slot")
        old = read(root, "cart")
        os.replace(root / "second.json", root / "cart.json")
        accepted = child(root, "receive")
        demand(accepted == result("accepted", inserted=True))
        write(root, "cart", dict(old, revision=3))
        held = child(root, "claim")
        demand(held == result("above_limit"))
        write(root, "cart", dict(old, revision=4, shipping_krw=0, total_krw=90000))
        claim = child(root, "claim")
        demand(claim["status"] == "claimed")
        retry = child(root, "claim")
        demand(retry == result("uncertain"))
        child(root, "stop")
        return result(
            "ok",
            after_restart=held["status"],
            authorized_attempts=1,
            interrupted=retry["status"],
            sent=0,
        )


def plan(window_seconds, lead_seconds, latency_seconds, first_seconds):
    """Two relative checks, keeping an existing early one if useful. No enrollment."""
    demand(integer(window_seconds, 1, 30 * 86400 + 1))
    demand(integer(first_seconds, 0, window_seconds))
    demand(integer(lead_seconds, 0, 30 * 86400 + 1))
    demand(integer(latency_seconds, 1, 30 * 86400 + 1))
    # A zero lead still requires display strictly before expiry.
    latest = window_seconds - max(1, lead_seconds) - latency_seconds
    checks = []
    if latest >= 0:
        if first_seconds + latency_seconds <= latest:
            checks.append(first_seconds)
        checks.append(latest)
    return result(
        "planned" if checks else "too_short",
        offsets_seconds=checks,
        kept_first=first_seconds in checks,
        armed=False,
        sent=0,
    )


def main():
    cli = argparse.ArgumentParser(
        allow_abbrev=False,
        description="One authorized local price watch. Try demo, recovery-demo or resume-demo without a directory. No network or external notifications.",
    )
    cli.add_argument(
        "action",
        choices=[
            "start",
            "stop",
            "status",
            "check",
            "plan",
            "demo",
            "recovery-demo",
            "sample",
            "follow",
            "ack",
            "receive",
            "claim",
            "submitted",
            "resume-demo",
        ],
    )
    cli.add_argument(
        "--dir", type=Path, help="absolute private directory for a single watch"
    )
    cli.add_argument(
        "--approved", action="store_true", help="start only with explicit user consent"
    )
    cli.add_argument(
        "--handoff",
        action="store_true",
        help="start only, opt into retryable receiver mode",
    )
    cli.add_argument(
        "--defer-ack",
        action="store_true",
        help="receive only, simulate a lost acknowledgement after deposit",
    )
    cli.add_argument("--seconds", type=int, help="follow duration, 1 to 120 seconds")
    cli.add_argument("--window", type=int, help="plan only, seconds until earliest authorized end")
    cli.add_argument("--lead", type=int, help="plan only, seconds needed to act after display")
    cli.add_argument("--latency", type=int, help="plan only, upper estimate from check to display in seconds")
    cli.add_argument("--first", type=int, help="plan only, original first check offset in seconds")
    cli.add_argument(
        "--display-slot",
        action="store_true",
        help="start with --handoff, allow a trusted local test renderer to reserve a single attempt",
    )
    args = cli.parse_args()
    try:
        demand(
            (args.action in ("demo", "recovery-demo", "resume-demo", "plan"))
            == (args.dir is None)
        )
        demand(not args.approved or args.action == "start")
        demand(not args.defer_ack or args.action == "receive")
        demand(not args.handoff or args.action == "start")
        demand(not args.display_slot or args.handoff)
        demand((args.action == "follow") == (args.seconds is not None))
        timings = (args.window, args.lead, args.latency, args.first)
        demand(args.action == "plan" or all(v is None for v in timings))
        if args.action == "plan":
            out = plan(*timings)
        elif args.action == "demo":
            out = demo()
        elif args.action == "recovery-demo":
            out = recovery_demo()
        elif args.action == "resume-demo":
            out = resume_demo()
        elif args.action == "follow":
            out = follow(args.dir, args.seconds)
        elif args.action == "receive":
            out = receive(args.dir, args.defer_ack)
        elif args.action in ("ack", "submitted"):
            demand(not sys.stdin.isatty())
            data = sys.stdin.buffer.read(34)
            demand(re.fullmatch(rb"[0-9a-f]{32}\n?", data))
            out = run(args.action, args.dir, recorded=data.decode("ascii").rstrip("\n"))
        else:
            out = run(
                args.action,
                args.dir,
                args.approved,
                handoff=args.handoff,
                display=args.display_slot,
            )
    except (
        KeyError,
        TypeError,
        ValueError,
        OverflowError,
        OSError,
        RuntimeError,
        subprocess.SubprocessError,
    ):
        print('{"status":"invalid"}')
        return 2
    print(encode(out).decode("ascii"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
