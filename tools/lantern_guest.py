"""Local Tap adapter for a fresh public guest example. No customer cart or network."""

import argparse
import os
import sqlite3
import subprocess
import sys
import time
from contextlib import closing
from pathlib import Path

if __package__:
    from . import lantern_tap_watch as watch
else:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import lantern_tap_watch as watch

tap, peak, check = watch.tap, watch.peak, watch.check
PROFILE = "KR-04524-guest-1"
PHP = Path(__file__).resolve().with_suffix(".php")
LIMIT_MS = 2000
ERRORS = (
    OSError,
    ValueError,
    sqlite3.Error,
    subprocess.SubprocessError,
    RecursionError,
)


def now():
    return time.time_ns() // 1_000_000


def join(path, identity, limit):
    """A generic Tap subscription is not consent for a sample-price notification."""
    watch.join(path, identity, limit)
    with closing(peak.core.connect(path, identity[0])) as db, db:
        db.execute("CREATE TABLE guest(profile TEXT PRIMARY KEY)")
        db.execute("INSERT INTO guest VALUES(?)", (PROFILE,))


def state(db, shop):
    check(db.execute("SELECT profile FROM guest").fetchall() == [(PROFILE,)])
    row = peak.state(db, shop)
    check(row[1] == "peaks")
    return row


def notice(msg, stamp):
    peak.fields(msg, tap.KEYS)
    check(tap.valid(msg))
    expected = ["_", msg["series"], msg["id"], msg["sku"]]
    watch.parse(tap.encode(msg), expected, stamp // 1000)


def quote(prefix, root, env, msg):
    """The seller gets only the public item, series, revision and deadline."""
    start = now()
    notice(msg, start)
    check(msg["seq"] > 1)
    result = subprocess.run(
        [
            *prefix,
            "--skip-packages",
            "--no-color",
            "eval-file",
            PHP,
            str(msg["id"]),
            msg["series"],
            str(msg["rev"]),
            str(msg["expires"]),
        ],
        cwd=root,
        env=env,
        capture_output=True,
        check=False,
        stdin=subprocess.DEVNULL,
        timeout=min(8, (msg["expires"] * 1000 - start) / 1000),
    )
    check(not result.returncode and not result.stderr and 0 < len(result.stdout) < 3072)
    row = peak.decode(result.stdout)
    peak.fields(row, "cart at end queries sizes adds series rev")
    check(
        all(type(row[k]) is int for k in ("at", "end", "queries", "adds", "rev"))
        and start <= row["at"] <= row["end"] <= now()
        and type(row["sizes"]) is list
        and len(row["sizes"]) == 3
        and all(peak.number(n) for n in row["sizes"])
        and row["queries"] > 0
        and row["adds"] >= 0
        and row["rev"] == msg["rev"]
        and row["series"] == msg["series"]
    )
    return row


def packet(msg, fetch):
    notice(msg, now())
    sample = None
    if msg["seq"] > 1:
        proof = fetch(msg)
        sample = {k: proof[k] for k in ("at", "end", "cart", "series", "rev")}
    envelope = {"event": msg, "profile": PROFILE, "sample": sample}
    validate(envelope)
    return envelope


def validate(data):
    """Check the complete projection on a dedicated trusted pipe, never on public input."""
    peak.fields(data, "event profile sample")
    check(data["profile"] == PROFILE)
    msg, sample = data["event"], data["sample"]
    stamp = now()
    notice(msg, stamp)
    deadline = msg["expires"] * 1000
    if msg["seq"] == 1:
        check(sample is None)
        return deadline
    peak.fields(sample, "at end cart series rev")
    check(all(type(sample[k]) is int for k in ("at", "end", "rev")))
    check(sample["rev"] == msg["rev"] and sample["series"] == msg["series"])
    cutoff = min(sample["at"] + LIMIT_MS, deadline)
    check(0 < sample["at"] <= sample["end"] <= stamp < cutoff)
    cart = sample["cart"]
    price = peak.core.cart.receipt(cart)
    check(
        cart["id"] == msg["id"]
        and price["sku"] == msg["sku"]
        and price["unit"] == msg["unit"]
        and price["shipping"] == msg["fee"]
    )
    return cutoff


def claim(path, shop, data):
    """Repeat consent, clock and amount checks under the SQLite write lock."""
    with closing(peak.core.connect(path, shop)) as db, db:
        identity, _, seq, raw, limit, inside, pending = state(db, shop)
        msg = data["event"]
        check(inside and pending and msg["seq"] == seq and raw == tap.encode(msg))
        check(identity == [shop, msg["series"], msg["id"], msg["sku"]])
        cutoff = validate(data)
        check(tap.total(msg) <= limit and now() < cutoff)
        changed = db.execute("UPDATE watch SET pending=0 WHERE pending=1")
        check(changed.rowcount == 1)
        return {
            "sku": msg["sku"],
            "sample_krw": tap.total(msg),
            "checked_ms": data["sample"]["at"],
            "use_before_ms": cutoff,
        }


def accept(path, shop, msg):
    with closing(peak.core.connect(path, shop)) as db, db:
        state(db, shop)
    return watch.receive(path, shop, tap.encode(msg))


def process(paths, shop, data, fetch=None):
    """One host consumes a checked public sample or fetches one for a waiting group."""
    check(1 <= len(paths) <= 100 and len(set(paths)) == len(paths))
    if fetch is None:
        validate(data)
        msg = data["event"]
    else:
        msg = data
        notice(msg, now())
    waiting, held, ready = [], [], []
    for slot, path in enumerate(paths):
        try:
            if accept(path, shop, msg)["check"]:
                waiting.append(slot)
        except ERRORS:
            held.append(slot)
    if waiting and fetch is not None:
        data = packet(msg, fetch)
    for slot in waiting:
        try:
            ready.append({"slot": slot, **claim(paths[slot], shop, data)})
        except ERRORS:
            held.append(slot)
    stamp = now()
    held.extend(row["slot"] for row in ready if row["use_before_ms"] <= stamp)
    return {
        "seq": msg["seq"],
        "profile": PROFILE,
        "held": sorted(held),
        "ready": [r for r in ready if stamp < r["use_before_ms"]],
    }


def lines(stream):
    while line := stream.readline(4096):
        check(len(line) < 4096 and line.endswith(b"\n"))
        yield peak.decode(line)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    commands = p.add_subparsers(dest="op", required=True)
    signup = commands.add_parser("join")
    signup.add_argument("db", type=Path)
    signup.add_argument("shop")
    signup.add_argument("series")
    signup.add_argument("product", type=int)
    signup.add_argument("sku")
    signup.add_argument("krw", type=int)
    cancel = commands.add_parser("withdraw")
    cancel.add_argument("db", type=Path)
    cancel.add_argument("shop")
    seller = commands.add_parser("publish")
    seller.add_argument("directory", type=Path)
    seller.add_argument("product", type=int)
    seller.add_argument("--wp", default="wp")
    for key in ("watch", "demand"):
        client = commands.add_parser(key)
        client.add_argument("shop")
        client.add_argument("files", nargs="+", type=Path)
        if key == "demand":
            client.add_argument("--wp", default="wp")
    args = p.parse_args()

    def emit(obj):
        print(tap.encode(obj).decode("ascii"), flush=True)

    try:
        if args.op == "withdraw":
            peak.stop(args.db.absolute(), args.shop)
            emit({"watching": False})
            return
        if args.op == "join":
            join(
                args.db.absolute(),
                [args.shop, args.series, args.product, args.sku],
                args.krw,
            )
            emit({"watching": True, "profile": PROFILE})
            return
        root = Path.cwd()
        env = dict(os.environ, WP_CLI_DISABLE_AUTO_CHECK_UPDATE="1")
        if args.op in ("demand", "publish"):
            check((root / "wp-load.php").is_file())

        def fetch(msg):
            return quote([args.wp], root, env, msg)

        if args.op == "publish":
            folder = args.directory.absolute()
            check(not folder.is_relative_to(root))

            def read():
                return tap.collect([args.wp], root, env, args.product)

            with closing(tap.events(folder, read)) as events:
                for item in events:
                    if item["notice"]:
                        emit(packet(item["notice"], fetch))
        else:
            paths = [path.absolute() for path in args.files]
            check(
                args.op != "demand"
                or all(not p.resolve().is_relative_to(root) for p in paths)
            )
            for row in lines(sys.stdin.buffer):
                emit(
                    process(
                        paths, args.shop, row, fetch if args.op == "demand" else None
                    )
                )
    except KeyboardInterrupt:
        return
    except ERRORS:
        p.error("Hold. Check consent, publisher, sequence, age and fresh guest price.")


if __name__ == "__main__":
    main()
