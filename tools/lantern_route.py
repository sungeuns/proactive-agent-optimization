"""Share fresh KR shipping examples over a dedicated local pipe without user locations."""

import argparse
import itertools
import os
import re
import sqlite3
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path

if __package__:
    from . import lantern_tap as tap
else:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import lantern_tap as tap

check, fields, number, encode = tap.check, tap.peak.fields, tap.number, tap.encode
identity = tap.peak.core.valid
SERIES = tap.peak.series_ok
PROFILE = "KR-guest-one-v1"
MAX_AGE = 2000
HERE = Path(__file__).resolve().parent
FAILURES = (
    ValueError,
    OSError,
    sqlite3.Error,
    RecursionError,
    subprocess.SubprocessError,
)


def now():
    return time.time_ns() // 1_000_000


def postcode(code):
    check(type(code) is str and re.fullmatch("[0-9]{5}", code))
    return int(code)


def bounds(item):
    """Inclusive endpoints. Never convert arbitrary strings with int()."""
    check(type(item) is str)
    if re.fullmatch("[0-9]{1,4}[*]", item):
        return int(item[:-1].ljust(5, "0")), int(item[:-1].ljust(5, "9"))
    if "..." in item:
        low, high = item.split("...")
        a, b = postcode(low), postcode(high)
        check(a <= b)
        return a, b
    n = postcode(item)
    return n, n


def partition(state):
    """Compute disjoint runs with the store's first-match ordering, including shadowing."""
    fields(state, "series id sku unit zones")
    check(
        SERIES(state["series"])
        and identity(state["sku"])
        and number(state["id"])
        and number(state["unit"])
    )
    zones = state["zones"]
    check(type(zones) is list and 0 < len(zones) <= 12)
    cuts = {0, 100000}
    regions = {}
    order = (-1, 0)
    methods = set()
    defaults = 0
    for z in zones:
        fields(z, "id order patterns fee method")
        zid = z["id"]
        check(number(zid) and number(z["order"], 0) and zid not in regions)
        check((z["order"], zid) > order)
        order = (z["order"], zid)
        check(number(z["fee"], 0) and number(state["unit"] + z["fee"]))
        method = z["method"]
        check(
            type(method) is str
            and re.fullmatch("(?:free_shipping|flat_rate):[1-9][0-9]{0,11}", method)
        )
        check(not method.startswith("free_shipping:") or z["fee"] == 0)
        instance = method.split(":")[1]
        check(instance not in methods)
        methods.add(instance)
        rules = z["patterns"]
        check(
            type(rules) is list
            and len(rules) <= 32
            and all(type(s) is str for s in rules)
        )
        check(sorted(set(rules)) == rules)
        defaults += int(not rules)
        intervals = regions[zid] = [bounds(rule) for rule in rules]
        for a, b in intervals:
            cuts.update((a, b + 1))
    check(defaults == 1)
    edges = sorted(cuts)
    result = []
    for start, stop in itertools.pairwise(edges):
        zid = next(
            key
            for key, v in regions.items()
            if not v or any(a <= start <= b for a, b in v)
        )
        if result and result[-1][2] == zid:
            result[-1][1] = stop - 1
        else:
            result.append([start, stop - 1, zid])
    return result


def prices(state):
    return {z["id"]: state["unit"] + z["fee"] for z in state["zones"]}


def locate(runs, code):
    n = postcode(code)
    return next(i for lo, hi, i in runs if lo <= n <= hi)


def binding(state):
    return (state["series"], state["id"], state["sku"])


def targets(old, new):
    """Sweep both partitions. Confirm once per current zone, even if several pieces fell."""
    right = partition(new)
    if old is None:
        return {}
    check(binding(old) == binding(new))
    left = partition(old)
    before, after = prices(old), prices(new)
    j = 0
    result = {}
    for first, last, zid in right:
        while left[j][1] < first:
            j += 1
        while True:
            start, end, previous = left[j]
            if after[zid] < before[previous]:
                result.setdefault(zid, f"{max(start, first):05d}")
            if end >= last:
                break
            j += 1
    return result


def verify(old, packet, stamp):
    fields(packet, "profile seq state at expires receipts")
    state = packet["state"]
    check(packet["profile"] == PROFILE and number(packet["seq"]))
    check(type(packet["at"]) is int and type(packet["expires"]) is int)
    check(0 < packet["at"] <= stamp < packet["expires"] <= packet["at"] + 5000)
    need = targets(old, state)
    rows = packet["receipts"]
    check(type(rows) is list and len(rows) == len(need))
    by_id = {z["id"]: z for z in state["zones"]}
    for r, (zid, code) in zip(rows, need.items(), strict=True):
        fields(r, "zone sample at end cart")
        check(number(r["zone"]) and r["zone"] == zid and r["sample"] == code)
        check(type(r["at"]) is int and type(r["end"]) is int)
        check(
            packet["at"] <= r["at"] <= r["end"] <= stamp
            and packet["expires"] <= r["at"] + MAX_AGE
        )
        cart = r["cart"]
        got = tap.peak.core.cart.receipt(cart)
        check(
            cart["id"] == state["id"]
            and got["sku"] == state["sku"]
            and got["unit"] == state["unit"]
        )
        check(
            got["shipping"] == by_id[zid]["fee"]
            and cart["packages"][0]["rates"][0]["rate_id"] == by_id[zid]["method"]
        )


class Reader:
    def __init__(self, prefix, cwd, env, pid, sku):
        check(number(pid) and identity(sku))
        self.prefix = [*prefix, "--skip-packages", "--no-color", "eval-file"]
        self.cwd, self.env, self.pid, self.sku = cwd, env, pid, sku

    def call(self, sample=None):
        args = [HERE / "lantern_route.php", str(self.pid), self.sku]
        if sample is not None:
            postcode(sample)
            args = [HERE / "lantern_route_cart.php", str(self.pid), self.sku, sample]
        result = subprocess.run(
            [*self.prefix, *args],
            cwd=self.cwd,
            env=self.env,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            check=False,
            timeout=12,
        )
        check(
            not result.returncode
            and not result.stderr
            and 0 < len(result.stdout) < 32768
        )
        return tap.peak.decode(result.stdout)


def read(reader):
    d = reader.call()
    fields(d, "id sku series unit until zones signal queries")
    check(
        d["id"] == reader.pid
        and d["sku"] == reader.sku
        and number(d["queries"])
        and number(d["until"])
    )
    signal = d["signal"]
    check(
        type(signal) is list
        and len(signal) == 2
        and all(
            type(k) is str and (not k or re.fullmatch("[0-9a-f]{32}", k))
            for k in signal
        )
    )
    check(not signal[0] or (signal[1] and signal[1] != signal[0]))
    state = {k: d[k] for k in ("id", "sku", "series", "unit", "zones")}
    partition(state)
    return state, d["until"], signal, d["queries"]


def publish(path, reader, *, resume=False):
    """Single publisher per private directory. Keep edit tokens strictly local."""
    check(path.absolute() == path.resolve() and not path.is_symlink())
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        db.execute(
            "CREATE TABLE IF NOT EXISTS source(one INTEGER PRIMARY KEY, token TEXT, record BLOB, boundary INTEGER)"
        )
        row = db.execute(
            "SELECT token, record, boundary FROM source WHERE one=1"
        ).fetchone()
        started = now()
        state, until, signal, count = read(reader)
        previous = None if not row else tap.peak.decode(row[1])
        old = previous["state"] if row else None
        meta = {"queries": [count], "until": until, "checks": []}
        if row:
            check(binding(old) == binding(state))
            if signal[1] == row[0]:
                if old == state:
                    # A passed sale boundary must not authorize an unrelated later edit.
                    if row[2] != until:
                        db.execute("UPDATE source SET boundary=? WHERE one=1", (until,))
                    if (
                        resume
                        and previous["at"]
                        <= now()
                        < previous["expires"]
                        <= until * 1000
                    ):
                        return previous, meta
                    return None, meta
                # Price schedules may cross a boundary without a saved manager edit.
                check(row[2] * 1000 <= started and state["unit"] != old["unit"])
                check(
                    [(z["id"], z["order"], z["patterns"]) for z in state["zones"]]
                    == [(z["id"], z["order"], z["patterns"]) for z in old["zones"]]
                )
            else:
                check(signal[0] == row[0] and signal[1])
        targets_now = targets(old, state)
        receipts = []
        expires = min(started + 5000, until * 1000)
        if targets_now:
            with ThreadPoolExecutor(max_workers=4) as pool:
                proofs = list(pool.map(reader.call, targets_now.values()))
            for p in proofs:
                fields(p, "cart at end queries sizes adds series zone sample")
                check(
                    p["series"] == state["series"]
                    and number(p["queries"])
                    and type(p["adds"]) is int
                    and p["adds"] == 1
                )
                receipts.append(
                    {k: p[k] for k in ("cart", "at", "end", "zone", "sample")}
                )
                meta["checks"].append({k: p[k] for k in ("sizes", "queries", "adds")})
                check(type(p["at"]) is int)
                expires = min(expires, p["at"] + MAX_AGE)
            again, limit, token, sql = read(reader)
            meta["queries"].append(sql)
            check(state == again and signal == token and limit == until)
        msg = {
            "profile": PROFILE,
            "seq": 1 if old is None else previous["seq"] + 1,
            "state": state,
            "at": started,
            "expires": expires,
            "receipts": receipts,
        }
        verify(old, msg, now())
        db.execute(
            "INSERT OR REPLACE INTO source VALUES(1,?,?,?)",
            (signal[1], encode(msg), until),
        )
        return msg, meta


def open_device(path, shop, create=False):
    check(identity(shop) and path.resolve() == path.absolute())
    if create:
        os.close(os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600))
    check(
        path.is_file()
        and not path.is_symlink()
        and path.stat().st_uid == os.getuid()
        and not path.stat().st_mode & 0o077
    )
    db = sqlite3.connect(path)
    try:
        db.execute("BEGIN IMMEDIATE")
        if create:
            db.execute(
                "CREATE TABLE feed(name TEXT PRIMARY KEY, series TEXT, item INTEGER, sku TEXT, seq INTEGER, packet BLOB)"
            )
            db.execute(
                "CREATE TABLE member(slot TEXT PRIMARY KEY, code TEXT, cap INTEGER, baseline INTEGER)"
            )
        else:
            check(db.execute("SELECT name FROM feed").fetchall() == [(shop,)])
        return db
    except BaseException:
        db.close()
        raise


def register(path, shop, series, pid, sku):
    check(SERIES(series) and number(pid) and identity(sku))
    with closing(open_device(path, shop, True)) as db, db:
        db.execute("INSERT INTO feed VALUES(?,?,?,?,0,NULL)", (shop, series, pid, sku))


def add(path, shop, members):
    check(type(members) is list and 0 < len(members) <= 1000)
    with closing(open_device(path, shop)) as db, db:
        for m in members:
            fields(m, "slot code cap")
            check(identity(m["slot"]) and number(m["cap"]))
            postcode(m["code"])
            db.execute(
                "INSERT INTO member SELECT ?,?,?,seq+1 FROM feed",
                (m["slot"], m["code"], m["cap"]),
            )
        check(db.execute("SELECT COUNT(*) FROM member").fetchone()[0] <= 1000)


def withdraw(path, shop, slot):
    with closing(open_device(path, shop)) as db, db:
        check(db.execute("DELETE FROM member WHERE slot=?", (slot,)).rowcount == 1)


def receive(path, shop, msg):
    with closing(open_device(path, shop)) as db, db:
        series, pid, sku, seq, raw = db.execute(
            "SELECT series,item,sku,seq,packet FROM feed"
        ).fetchone()
        fields(msg, "profile seq state at expires receipts")
        check(number(msg["seq"]))
        if seq == msg["seq"]:
            check(encode(msg) == raw)
            return {"seq": seq, "ready": [], "duplicate": True}
        check(msg["seq"] == seq + 1)
        prior = tap.peak.decode(raw) if raw else None
        old = prior["state"] if prior else None
        verify(old, msg, now())
        state = msg["state"]
        check(binding(state) == (series, pid, sku))
        ready = []
        if old:
            check(prior["at"] <= msg["at"])
            prev, here = partition(old), partition(state)
            before, after = prices(old), prices(state)
            # The first update after subscribing establishes a baseline for that member.
            for slot, code, cap in db.execute(
                "SELECT slot,code,cap FROM member WHERE baseline<? ORDER BY slot",
                (msg["seq"],),
            ):
                a, b = before[locate(prev, code)], after[locate(here, code)]
                if b <= cap < a:
                    ready.append(
                        {
                            "slot": slot,
                            "sku": sku,
                            "sample_krw": b,
                            "use_before_ms": msg["expires"],
                        }
                    )
        check(now() < msg["expires"])
        db.execute("UPDATE feed SET seq=?,packet=?", (msg["seq"], encode(msg)))
        return {"seq": msg["seq"], "ready": ready, "duplicate": False}


def stream(folder, reader, interval, resume=False):
    check(number(interval) and interval <= 3600)
    with tap.listen(folder) as sock:
        while True:
            msg, meta = publish(folder / "route.sqlite", reader, resume=resume)
            resume = False
            if msg:
                print(encode(msg).decode(), flush=True)
            sock.settimeout(min(interval, max(0.05, meta["until"] - time.time() + 0.1)))
            try:
                check(sock.recv(16) == b"tap")
            except TimeoutError:
                continue


def lines():
    while line := sys.stdin.buffer.readline(32768):
        check(len(line) < 32768 and line.endswith(b"\n"))
        yield tap.peak.decode(line)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_subparsers(dest="op", required=True)
    for name in ("publish", "init", "add", "watch", "withdraw"):
        mode = modes.add_parser(name)
        mode.add_argument("path", type=Path)
        if name != "publish":
            mode.add_argument("shop")
        if name == "init":
            mode.add_argument("series")
        if name in ("publish", "init"):
            mode.add_argument("product", type=int)
            mode.add_argument("sku")
        if name == "publish":
            mode.add_argument("--wp", default="wp")
            mode.add_argument("--interval", type=int, default=60)
            mode.add_argument(
                "--resume",
                action="store_true",
                help="Replay only the last unchanged, unexpired packet on startup.",
            )
        if name == "withdraw":
            mode.add_argument("slot")
    a = parser.parse_args()
    try:
        path = a.path.absolute()
        if a.op == "publish":
            cwd = Path.cwd()
            check((cwd / "wp-load.php").is_file() and not path.is_relative_to(cwd))
            reader = Reader(
                [a.wp],
                cwd,
                dict(os.environ, WP_CLI_DISABLE_AUTO_CHECK_UPDATE="1"),
                a.product,
                a.sku,
            )
            stream(path, reader, a.interval, a.resume)
        elif a.op == "init":
            register(path, a.shop, a.series, a.product, a.sku)
        elif a.op == "add":
            raw = sys.stdin.buffer.read(131073)
            check(0 < len(raw) <= 131072)
            add(path, a.shop, tap.peak.decode(raw))
        elif a.op == "withdraw":
            withdraw(path, a.shop, a.slot)
        else:
            for msg in lines():
                result = receive(path, a.shop, msg)
                check(not result["ready"] or now() < msg["expires"])
                print(encode(result).decode(), flush=True)
    except KeyboardInterrupt:
        return
    except FAILURES:
        parser.error(
            "Hold. Check approval, binding, delivery rules, sequence, time and guest cart."
        )


if __name__ == "__main__":
    main()
