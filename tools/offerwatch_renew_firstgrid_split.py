"""Local seller export and stateful agent shortlist. No network or checkout actions."""

import argparse
import html
import json
import re
import sqlite3
import tempfile
import time
import zlib
from collections import defaultdict
from hashlib import sha256
from pathlib import Path

if __package__:
    from . import offerwatch_renew_firstgrid_read as reader
elif __file__.endswith("offerwatch_renew_firstgrid_split.py"):
    import offerwatch_renew_firstgrid_read as reader
else:
    import Read as reader

grid = reader.sell
need = reader.need
LABELS = "상품 번호 · SKU · 원화 가격 · 재고 · 시작 · 종료 · 이름"


def compact(rows):
    grid.checked(rows)
    days = {grid.stamp(r[k])[:10] for r in rows for k in ("start", "stop")}
    need(len(days) == 1)
    header = grid.HEADER.split("<p>")[0]
    header += f"<p>UTC {days.pop()} · {LABELS}</p>\n"
    lines = []
    for row in rows:
        stock = "있음" if row["stock"] else "품절"
        t1, t2 = (grid.stamp(row[k])[11:-1] for k in ("start", "stop"))
        lines.append(
            f"<p>{row['id']} · {row['sku']} · {row['price']:,}원 · {stock} · {t1} · {t2} · {html.escape(row['name'])}</p>"
        )
    return header + "\n".join(lines) + "\n" + grid.FOOTER


def bucket(sku, n):
    need(
        type(n) is int
        and n in (16, 32)
        and type(sku) is str
        and re.fullmatch("[a-zA-Z0-9_-]{1,48}", sku)
    )
    return zlib.crc32(sku.encode()) % n


def content(raw):
    need(type(raw) is bytes and 0 < len(raw) <= reader.LIMIT)
    return json.loads(raw, object_pairs_hook=reader.unique)


def load(path):
    need(
        not path.is_symlink()
        and path.is_file()
        and 0 < path.stat().st_size <= reader.LIMIT
    )
    with path.open("rb") as f:
        return f.read(reader.LIMIT + 1)


def valid_store(store):
    need(type(store) is str and re.fullmatch("[a-zA-Z0-9_-]{1,48}", store))


def pages(document, n=32):
    need(type(document) is dict and set(document) == {"store", "asof", "public"})
    valid_store(document["store"])
    at = document["asof"]
    need(type(at) is int and at > 0)
    rows = grid.checked(document["public"])
    groups = defaultdict(list)
    for row in rows:
        need(row["start"] <= at < row["stop"])
        groups[bucket(row["sku"], n)].append(row)
    files = {"all.html": grid.render(rows, "linked").encode()}
    for k, part in groups.items():
        files[f"sku-{k:02}.html"] = grid.render(part, "linked").encode()
        if (
            len(
                {grid.stamp(r[field])[:10] for r in part for field in ("start", "stop")}
            )
            == 1
        ):
            files[f"text-{k:02}.html"] = compact(part).encode()
    manifest = {
        "store": document["store"],
        "asof": at,
        "groups": n,
        "files": {name: sha256(raw).hexdigest() for name, raw in files.items()},
    }
    files["index.json"] = (json.dumps(manifest, sort_keys=True) + "\n").encode()
    return files


def publish(document, dest, n=32):
    files = pages(document, n)
    dest.mkdir(mode=0o700)
    for name, data in files.items():
        with (dest / name).open("xb") as f:
            f.write(data)
    return {"files": len(files), "products": len(document["public"]), "groups": n}


def read_current(folder, watch, now, seconds=300):
    need(type(seconds) is int and 0 < seconds <= 3600 and type(now) is int)
    need(type(watch) is dict and set(watch) == {"store", "items"})
    valid_store(watch["store"])
    items = watch["items"]
    need(type(items) is list and 1 <= len(items) <= 100)
    active = {}
    seen = set()
    for r in items:
        need(type(r) is dict and set(r) == {"id", "sku", "enabled", "cap"})
        need(type(r["id"]) is int and 0 < r["id"] < 10**15 and r["id"] not in seen)
        need(
            type(r["cap"]) is int
            and 0 < r["cap"] < 10**10
            and type(r["enabled"]) is bool
        )
        bucket(r["sku"], 16)
        need(r["sku"] not in seen)
        seen.update((r["id"], r["sku"]))
        if r["enabled"]:
            active[r["sku"]] = r
    if not active:
        return {}, {}, [], None
    raw = load(folder / "index.json")
    index = content(raw)
    need(
        set(index) == {"store", "asof", "files", "groups"}
        and index["store"] == watch["store"]
    )
    need(type(index["asof"]) is int and 0 <= now - index["asof"] <= seconds)
    n = index["groups"]
    parts = {bucket(sku, n) for sku in active}
    targets = ["all.html"] if len(parts) > 1 else [f"sku-{min(parts):02}.html"]
    rows = {}
    for path in targets:
        data = load(folder / path)
        need(sha256(data).hexdigest() == index["files"][path])
        for r in reader.read(data.decode(), "both"):
            if path != "all.html":
                need(bucket(r["sku"], n) in parts)
            need(r["start"] <= index["asof"] < r["stop"])
            rows[r["sku"]] = r
    need(all(s in rows and rows[s]["id"] == v["id"] for s, v in active.items()))
    need(raw == load(folder / "index.json"))
    return active, rows, targets, index


def visit(folder, watch, db, now, seconds=300, *, include_pending=False):
    active, rows, targets, manifest = read_current(folder, watch, now, seconds)
    name = watch["store"]
    result = {"pages": targets, "check_cart": [], "observed": len(active)}
    need(not db.is_symlink() and (not db.exists() or db.is_file()))
    if not db.exists():
        db.touch(mode=0o600, exist_ok=False)
    conn = sqlite3.connect(db)
    try:
        with conn:
            conn.execute("BEGIN IMMEDIATE")
            conn.execute(
                "CREATE TABLE IF NOT EXISTS watch(store TEXT,sku TEXT,pid INTEGER,cap INTEGER,armed INTEGER,last INTEGER,PRIMARY KEY(store,sku))"
            )
            conn.execute(
                "CREATE TABLE IF NOT EXISTS version(store TEXT PRIMARY KEY, at INTEGER, body TEXT)"
            )
            conn.execute(
                "CREATE TABLE IF NOT EXISTS pending(store TEXT,sku TEXT,pid INTEGER,cap INTEGER,price INTEGER,starts INTEGER,stop INTEGER,PRIMARY KEY(store,sku))"
            )
            pending = {
                x[0]: x[1:]
                for x in conn.execute(
                    "SELECT sku,pid,cap,price,starts,stop FROM pending WHERE store=?",
                    (name,),
                )
            }
            prior = {
                x[0]: x[1:]
                for x in conn.execute(
                    "SELECT sku,pid,cap,armed,last FROM watch WHERE store=?", (name,)
                )
            }
            if manifest is not None:
                at = manifest["asof"]
                body = manifest["files"]["all.html"]
                last = conn.execute(
                    "SELECT at,body FROM version WHERE store=?", (name,)
                ).fetchone()
                need(last is None or at > last[0] or last == (at, body))
                conn.execute(
                    "INSERT OR REPLACE INTO version VALUES(?,?,?)", (name, at, body)
                )
            conn.execute("DELETE FROM watch WHERE store=?", (name,))
            conn.execute("DELETE FROM pending WHERE store=?", (name,))
            for sku, item in active.items():
                r = rows[sku]
                cap = item["cap"]
                old = prior.get(sku)
                armed = bool(old and old[:2] == (item["id"], cap) and old[2])
                terms = (r["id"], cap, r["price"], r["start"], r["stop"])
                existing = pending.get(sku)
                same = existing == terms
                if existing and existing[:2] == terms[:2] and existing[-1] > now:
                    armed = True
                if r["price"] > cap:
                    armed = True
                elif armed and r["stock"] and r["start"] <= now < r["stop"]:
                    conn.execute(
                        "INSERT INTO pending VALUES(?,?,?,?,?,?,?)", (name, sku, *terms)
                    )
                    if not same or include_pending:
                        result["check_cart"].append(
                            {k: r[k] for k in ("id", "sku", "price", "stop")}
                        )
                    armed = False
                conn.execute(
                    "INSERT INTO watch VALUES(?,?,?,?,?,?)",
                    (name, sku, r["id"], cap, int(armed), at),
                )
        return result
    finally:
        conn.close()


def review(folder, watch, db, quote, now):
    """Consume one pending candidate using a local, caller-verified guest total."""
    active, rows, _, manifest = read_current(folder, watch, now)
    need(active and db.is_file() and not db.is_symlink())
    need(
        type(quote) is dict
        and set(quote)
        == {
            "store",
            "id",
            "sku",
            "quantity",
            "stock",
            "price",
            "currency",
            "fee",
            "total",
            "at",
            "stop",
        }
    )
    sku = quote["sku"]
    item = active[sku]
    row = rows[sku]
    for k in ("id", "quantity", "price", "fee", "total", "at", "stop"):
        need(type(quote[k]) is int)
    need(
        quote["store"] == watch["store"]
        and quote["currency"] == "KRW"
        and quote["quantity"] == 1
        and quote["stock"] is True
        and row["stock"]
    )
    need(all(quote[k] == row[k] for k in ("id", "sku", "price", "stop")))
    need(quote["fee"] >= 0 and quote["total"] == row["price"] + quote["fee"])
    need(
        manifest["asof"] <= quote["at"] <= now < row["stop"] and now - quote["at"] <= 30
    )
    identity = (watch["store"], sku)
    conn = sqlite3.connect(db)
    try:
        with conn:
            conn.execute("BEGIN IMMEDIATE")
            version = conn.execute(
                "SELECT at,body FROM version WHERE store=?", (watch["store"],)
            ).fetchone()
            need(version == (manifest["asof"], manifest["files"]["all.html"]))
            prior = conn.execute(
                "SELECT pid,cap,price,starts,stop FROM pending WHERE store=? AND sku=?",
                identity,
            ).fetchone()
            need(
                prior
                == (row["id"], item["cap"], row["price"], row["start"], row["stop"])
            )
            if quote["total"] > item["cap"]:
                return {"action": "over"}
            conn.execute("DELETE FROM pending WHERE store=? AND sku=?", identity)
        return {
            "action": "eligible",
            "id": row["id"],
            "sku": sku,
            "total": quote["total"],
            "stop": row["stop"],
        }
    finally:
        conn.close()


def demo():
    start = 1893456000
    rows = [
        {
            "id": 701 + i,
            "sku": f"OW-{i:03}",
            "name": f"여행 가방 {i + 1}호",
            "price": 118000,
            "stock": True,
            "start": start,
            "stop": start + 3600,
        }
        for i in range(100)
    ]
    doc = {"store": "sample", "asof": start, "public": rows}
    watch = {
        "store": "sample",
        "items": [{"id": 800, "sku": "OW-099", "cap": 110000, "enabled": True}],
    }
    with tempfile.TemporaryDirectory() as td:
        p = Path(td)
        db = p / "private.sqlite"
        publish(doc, p / "base")
        one = visit(p / "base", watch, db, start)
        rows[-1]["price"] = 105000
        doc["asof"] += 30
        publish(doc, p / "sale")
        two = visit(p / "sale", watch, db, start + 30)
        three = visit(p / "sale", watch, db, start + 31)
        return [one, two, three]


def main():
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="action", required=True)
    sub.add_parser("demo")
    pub = sub.add_parser("publish")
    pub.add_argument("input", type=Path)
    pub.add_argument("output", type=Path)
    pub.add_argument("--groups", type=int, choices=(16, 32), default=32)
    check = sub.add_parser("visit")
    check.add_argument("folder", type=Path)
    check.add_argument("watch", type=Path)
    check.add_argument("db", type=Path)
    check.add_argument("--pending", action="store_true")
    gate = sub.add_parser("review")
    for field in ("folder", "watch", "db", "quote"):
        gate.add_argument(field, type=Path)
    args = parser.parse_args()
    try:
        if args.action == "demo":
            result = demo()
        elif args.action == "publish":
            result = publish(content(load(args.input)), args.output, args.groups)
        elif args.action == "review":
            result = review(
                args.folder,
                content(load(args.watch)),
                args.db,
                content(load(args.quote)),
                int(time.time()),
            )
        else:
            result = visit(
                args.folder,
                content(load(args.watch)),
                args.db,
                int(time.time()),
                include_pending=args.pending,
            )
    except (
        sqlite3.Error,
        ValueError,
        KeyError,
        OverflowError,
        IndexError,
        AttributeError,
        RecursionError,
        OSError,
        TypeError,
    ):
        raise SystemExit(
            "Hold. Check the files, store, freshness and configured products."
        )
    print(json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    main()
