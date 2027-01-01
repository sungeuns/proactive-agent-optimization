"""Offline research pilot. Private, opt-in cart checks for one public regional CSV."""

import json
import os
import sqlite3
import stat
import sys
import tempfile
from contextlib import contextmanager
from pathlib import Path

from tools import offerwatch_catch_origin_mcp as rpc
from tools import offerwatch_renew_pocket as w

need, p, post = w.need, w.p, w.postage
URI = "offerwatch://local/cart-checks"
SERVER = {"name": "offerwatch-roster", "version": "0.1.0"}
RESOURCE = {
    "uri": URI,
    "name": "Local KRW cart checks. Recheck consent, stock and cart before display.",
    "mimeType": "application/json",
}
ERRORS = rpc.ERRORS + (sqlite3.Error, KeyError, IndexError, AttributeError)
MAX_WATCHES = 1000
LIMITS = "sku,budget_krw"


def signature(path, private=False):
    need(path.is_absolute() and path == path.resolve(strict=True))
    st = path.lstat()
    need(stat.S_ISREG(st.st_mode) and st.st_nlink == 1)
    if private:
        need(st.st_uid == os.getuid() and stat.S_IMODE(st.st_mode) == 0o600)
    return rpc.signature(st)


def stable(path, private=False):
    before = signature(path, private)
    need(0 < before[2] <= p.LIMIT)
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    try:
        need(rpc.signature(os.fstat(fd)) == before)
        with os.fdopen(fd, "rb", closefd=False) as stream:
            raw = stream.read(before[2] + 1)
        need(len(raw) == before[2] and rpc.signature(os.fstat(fd)) == before)
        need(signature(path, private) == before)
        return post.clean(raw.decode("ascii")), before
    finally:
        os.close(fd)


def parse(text):
    """A file is a snapshot. Gaps in per-item evidence are allowed, guesses aren't."""
    header, *lines = post.clean(text).split("\n")
    need(header == post.HEADER and 1 <= len(lines) <= w.LIMIT)
    region = None
    items = {}
    for line in lines:
        fields = line.split(",")
        need(len(fields) == 9 and fields[7] in ("0", "1"))
        shop, sku, zone = fields[:3]
        p.scope(fields[:3])
        region = region or [shop, zone]
        need(region == [shop, zone])
        r, t, u, fee, ok, end = map(post.decimal, fields[3:])
        row = [r, t, u, fee, bool(ok), end]
        p.validate([row])
        rows = items.setdefault(sku, [])
        if rows:
            need(0 < r - rows[-1][0] <= t - rows[-1][1])
        rows.append(row)
    return region, items


@contextmanager
def device(db, create=False):
    """One private transaction for all watched rows. A failed validation rolls back."""
    path = w.safe_path(db)
    if create:
        fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        os.close(fd)
    signature(path, True)
    conn = sqlite3.connect(
        path.as_uri() + "?mode=rw", uri=True, isolation_level=None, timeout=1
    )
    try:
        conn.execute("PRAGMA trusted_schema=OFF")
        conn.execute("BEGIN IMMEDIATE")
        before = None
        if create:
            conn.execute(
                "CREATE TABLE roster(id INTEGER PRIMARY KEY CHECK(id=1), doc TEXT NOT NULL)"
            )
            data = {}
        else:
            before = conn.execute("SELECT doc FROM roster WHERE id=1").fetchone()[0]
            data = json.loads(before, object_pairs_hook=rpc.board.unique)
            need(data["profile"] == "roster-1")
        yield data
        raw = p.pack(data)
        need(len(raw) <= 2 * p.LIMIT)
        if raw != before:
            conn.execute("INSERT OR REPLACE INTO roster VALUES (1,?)", (raw,))
        conn.commit()
    finally:
        conn.close()


def enroll(db, csv, limits, consent):
    need(consent is True)
    header, *lines = stable(limits, True)[0].split("\n")
    need(header == LIMITS and 1 <= len(lines) <= MAX_WATCHES)
    region, items = parse(stable(csv)[0])
    watches = {}
    for line in lines:
        sku, raw = line.split(",")
        cap = post.decimal(raw)
        need(sku in items and sku not in watches and p.number(cap, 10**11, 1))
        row = items[sku][-1]
        w.fresh(row, w.now())
        watches[sku] = [cap, [row]]
    with device(db, True) as d:
        d.update(profile="roster-1", region=region, watches=watches)
    return {"status": "watching", "count": len(watches)}


def revoke(db, sku):
    with device(db) as d:
        need(sku in d["watches"])
        del d["watches"][sku]
    return {"status": "revoked"}


def project(d, region, items, now):
    need(region == d["region"])
    checks = []
    for sku, (cap, old) in sorted(d["watches"].items()):
        if sku not in items:
            continue
        rows = w.merge(old, items[sku], old[0][0])
        rev, observed, unit, fee, stock, end = rows[-1]
        need(observed <= now)
        d["watches"][sku][1] = rows
        until = min(end, observed + post.AGE + 1)
        if not stock or unit + fee > cap or until <= now + 1000:
            continue
        if any(x[4] and x[2] + x[3] > cap for x in rows[:-1]):
            checks.append(dict(sku=sku, revision=rev, total=unit + fee, until=until))
    need(sum(len(v[1]) for v in d["watches"].values()) <= w.LIMIT)
    return checks


def inspect(db, csv):
    text, stamp = stable(csv)
    region, items = parse(text)
    with device(db) as d:
        checks = project(d, region, items, w.now())
        need(signature(csv) == stamp)
    now = w.now()
    checks = [x for x in checks if now + 1000 < x["until"]]
    return {"status": "check" if checks else "empty", "items": checks}


def route(q):
    if type(q) is not dict or type(q.get("params")) is not dict:
        return q
    args = q["params"]
    if q.get("method") == "subscriptions/listen":
        ok = args.get("notifications") == {"resourceSubscriptions": [URI]}
        target = {"resourceSubscriptions": [rpc.URI]} if ok else {}
        return {**q, "params": {**args, "notifications": target}}
    if (
        q.get("method")
        in ("resources/read", "resources/subscribe", "resources/unsubscribe")
        and "uri" in args
    ):
        return {**q, "params": {**args, "uri": rpc.URI if args["uri"] == URI else ""}}
    return q


class Session(rpc.Session):
    """Only the resulting short list can wake the caller. Reads always verify again."""

    def __init__(self, db, csv):
        self.db, self.path = Path(db), Path(csv)
        need(self.db.is_absolute() and self.path.is_absolute() and self.db != self.path)
        self.phase = "new"
        self.listeners = {}
        self.at = 0
        self.text = None
        self.stamp = None
        self.expiry = None

    def update(self, text):
        if self.text != text:
            self.at += 1
        self.text = text

    def query(self):
        body = inspect(self.db, self.path)
        self.expiry = min((x["until"] - 1000 for x in body["items"]), default=None)
        return p.pack(body)

    def stamps(self):
        return signature(self.path), signature(self.db, True)

    def read(self):
        try:
            before = self.stamps()
            text = self.query()
            # If either file changed while reading, repeat the read on the next tick.
            # In particular a concurrent revocation must not be marked as processed.
            after = self.stamps()
            need(before[0] == after[0])
            self.stamp = after if before == after else None
            self.update(text)
            return text
        except ERRORS:
            self.stamp = None
            self.update(None)
            raise ValueError("unavailable") from None

    def updates(self):
        if not self.listeners:
            return []
        try:
            if self.stamps() != self.stamp or (
                self.expiry is not None and w.now() >= self.expiry
            ):
                self.read()
        except ERRORS:
            self.stamp = None
            self.update(None)
        notices = []
        for key, seen in self.listeners.items():
            if seen != self.at:
                self.listeners[key] = self.at
                notices.append(
                    rpc.notice("notifications/resources/updated", key, uri=URI)
                )
        return notices

    def handle(self, request):
        reply = super().handle(route(request))
        if reply is None or "error" in reply:
            return reply
        if "method" in reply:
            reply["params"]["notifications"] = {"resourceSubscriptions": [URI]}
            return reply
        result = reply["result"]
        if "resources" in result:
            result["resources"] = [RESOURCE.copy()]
        if "serverInfo" in result:
            result["serverInfo"] = SERVER.copy()
        if "_meta" in result:
            result["_meta"][rpc.PREFIX + "serverInfo"] = SERVER.copy()
        if "contents" in result:
            result["contents"][0]["uri"] = URI
        return reply


def demo():
    with tempfile.TemporaryDirectory() as home:
        db, csv, caps = (
            Path(home).resolve() / f for f in ("watch.db", "public.csv", "private.csv")
        )
        caps.write_text(LIMITS + "\nMug,100000\nCup,100000\n")
        caps.chmod(0o600)
        t = w.now()

        def row(name, i, extra=0, ok=1):
            return f"Demo,{name},04524,{i},{t - 4000 + i * 1000},96000,{4000 + extra},{ok},{t + 20000}\n"

        first = post.HEADER + "\n" + row("Mug", 1) + row("Cup", 1)
        csv.write_text(first)
        start = enroll(db, csv, caps, True)
        csv.write_text(
            first
            + row("Mug", 2, 1)
            + row("Cup", 2, 1, 0)
            + row("Mug", 3)
            + row("Cup", 3)
        )
        check = inspect(db, csv)
        revoke(db, "Mug")
        return {
            "enrollment": start,
            "before": check,
            "after": inspect(db, csv),
            "orders": 0,
            "alerts": 0,
        }


def main(args=None):
    args = sys.argv[1:] if args is None else args
    try:
        if args == ["demo"]:
            out = demo()
        elif len(args) == 5 and args[0] == "enroll" and args[-1] == "--consent":
            out = enroll(*map(Path, args[1:4]), True)
        elif len(args) == 3 and args[0] == "revoke":
            out = revoke(Path(args[1]), args[2])
        elif len(args) == 3 and args[0] == "inspect":
            out = inspect(*map(Path, args[1:]))
        elif len(args) == 3 and args[0] == "mcp":
            rpc.serve(Session(*args[1:]), sys.stdin.buffer, sys.stdout.buffer)
            return 0
        else:
            print(
                "OfferWatch Roster   demo | enroll DB CSV LIMITS --consent | inspect DB CSV | revoke DB SKU | mcp ABS_DB ABS_CSV"
            )
            return 0 if not args or args == ["--help"] else 2
    except ERRORS:
        print('{"status":"hold"}', file=sys.stderr)
        return 2
    print(p.pack(out))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
