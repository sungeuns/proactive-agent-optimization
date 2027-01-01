"""Read a local merchant list, then check prices. This program never sends alerts."""

import argparse
import http.client
import json
import re
import time
from pathlib import Path

if __package__:
    from . import offerwatch_renew_firstlist as protocol
elif __file__.endswith("offerwatch_renew_firstlist_follow.py"):
    import offerwatch_renew_firstlist as protocol
else:
    import Changes as protocol

need = protocol.need
BASE = "/wp-content/uploads/offerwatch-firstlist/"
PRICE = "/?rest_route=/wc/store/v1/products&per_page=100&_fields=id,sku,prices,is_in_stock,is_purchasable&include="


def unique(items):
    result = dict(items)
    need(len(result) == len(items))
    return result


def local(port):
    need(type(port) is int and 1024 <= port <= 65535)

    def read(path):
        c = http.client.HTTPConnection("127.0.0.1", port, timeout=4)
        try:
            c.request(
                "GET",
                path,
                headers={
                    "Cache-Control": "no-cache, no-store",
                    "Accept-Encoding": "identity",
                },
            )
            r = c.getresponse()
            need(
                r.status == 200
                and r.getheader("Content-Encoding", "identity") == "identity"
            )
            cap = 2048 if path.startswith(BASE) else 1_000_000
            raw = r.read(cap + 1)
            need(len(raw) <= cap)
            return raw.decode("utf-8")
        finally:
            c.close()

    return read


def prices(raw, ids, watches):
    rows = json.loads(raw, object_pairs_hook=unique)
    need(type(rows) is list and len(rows) <= len(ids))
    selected = {}
    seen = set()
    for item in rows:
        code = item["id"]
        need(protocol.natural(code) and code in ids and code not in seen)
        seen.add(code)
        if item.get("sku") != watches[code]["sku"]:
            continue
        p = item["prices"]
        need(
            p["currency_code"] == "KRW"
            and type(p["currency_minor_unit"]) is int
            and p["currency_minor_unit"] == 0
        )
        value = p["price"]
        need(type(value) is str and re.fullmatch("[1-9][0-9]{0,8}", value))
        need(all(type(item[k]) is bool for k in ("is_in_stock", "is_purchasable")))
        selected[code] = (int(value), item["is_in_stock"] and item["is_purchasable"])
    return selected


def tally(raw):
    need(type(raw) is str and re.fullmatch("c1 [0-9a-f]{512}\n", raw))
    return [int(raw[i : i + 8], 16) for i in range(3, 515, 8)]


def compare(before, after, observed):
    need(len(before) == len(after) == len(observed) == 64)
    return {i for i in range(64) if (before[i] + observed[i]) % (2**32) != after[i]}


class Follower:
    """A process restart always takes a new baseline. One local shop, fixed watches."""

    def __init__(self, rows, read, mode="head", counts=False):
        need(type(counts) is bool and (not counts or mode == "head"))
        self.counts = counts
        self.observed = [0] * 64
        self.previous = None
        self.above = set()
        need(
            type(rows) is list
            and 0 < len(rows) <= 10000
            and mode in ("head", "hybrid", "tail")
        )
        self.read = read
        self.mode = mode
        self.watches = {}
        seen = set()
        for row in rows:
            need(type(row) is dict and set(row) == {"id", "cap", "sku", "enabled"})
            pid = row["id"]
            need(
                protocol.natural(pid)
                and pid
                and pid not in seen
                and protocol.natural(row["cap"])
                and row["cap"]
            )
            need(
                type(row["enabled"]) is bool
                and type(row["sku"]) is str
                and re.fullmatch("[A-Za-z0-9_-]{1,48}", row["sku"])
            )
            seen.add(pid)
            if row["enabled"]:
                self.watches[pid] = row.copy()
        self.values = {}
        self.retry = set()
        self.cursor = None
        self.since = 0
        self.failed = False

    def step(self):
        self.since += 1
        parts = []

        def read(name):
            raw = self.read(BASE + name)
            if self.counts and "-" in name:
                parts.append(raw)
            return raw

        result = protocol.choose(
            list(self.watches),
            self.cursor,
            read,
            self.mode,
            self.failed or (not self.counts and self.since >= 12),
        )
        kind = result["kind"]
        chosen = set(result["check"])
        if self.counts and self.watches:
            if kind == "changes":
                for raw in parts:
                    row = protocol.decode(raw, "part")
                    for pos, pid in enumerate(row["ids"], row["end"] - len(row["ids"])):
                        if self.cursor["end"] <= pos < result["checkpoint"]["end"]:
                            self.observed[pid % 64] += 1
            if (
                self.previous is None
                or self.since >= 12
                or kind not in ("changes", "idle")
            ):
                try:
                    newest = tally(self.read(BASE + "counts.txt"))
                except protocol.ERRORS:
                    newest = None
                if newest is None or self.previous is None:
                    chosen.update(self.watches)
                    if kind in ("changes", "idle"):
                        kind = "audit"
                elif kind in ("changes", "idle"):
                    gaps = compare(self.previous, newest, self.observed)
                    chosen.update(pid for pid in self.watches if pid % 64 in gaps)
                    kind = "mismatch" if gaps else "matched"
                self.previous = newest
                self.observed = [0] * 64
                self.since = 0
        ids = sorted(self.retry.union(chosen))
        current = {}
        for start in range(0, len(ids), 100):
            part = ids[start : start + 100]
            try:
                raw = self.read(PRICE + ",".join(map(str, part)))
                current.update(prices(raw, part, self.watches))
            except protocol.ERRORS:
                continue
        # Retry an unchanged value once. Never advance a partial checkpoint.
        self.retry = {
            pid
            for pid in chosen
            if pid in current
            and kind in ("changes", "matched", "mismatch")
            and current[pid] == self.values.get(pid)
        }
        ask = []
        for pid, (price, available) in current.items():
            if price > self.watches[pid]["cap"]:
                self.above.add(pid)
            elif available and pid in self.above:
                ask.append(pid)
                self.above.remove(pid)
        self.values.update(current)
        self.failed = len(current) != len(ids)
        if self.failed:
            self.previous = None
            if not current:
                return {"kind": "hold", "check_cart": []}
            kind = "partial"
        else:
            self.cursor = result["checkpoint"]
        if not self.counts and len(current) == len(self.watches):
            self.since = 0
        return {"kind": kind, "checked": len(current), "check_cart": sorted(ask)}


def demo():
    key = "0123456789abcdef"
    seq = 0

    def read(path):
        if path.startswith(PRICE):
            return json.dumps(
                [
                    {
                        "id": 10,
                        "sku": "OW-D",
                        "is_in_stock": True,
                        "is_purchasable": True,
                        "prices": {
                            "price": "105000" if seq == 65 else "118000",
                            "currency_code": "KRW",
                            "currency_minor_unit": 0,
                        },
                    }
                ]
            )
        obj = {"run": key, "end": seq}
        if path == BASE + key + "-0.json":
            obj.update(end=64, ids=[10] + [74] * 63)
        elif path == BASE + key + "-1.json":
            obj.update(ids=[74])
        else:
            need(path == BASE + "head.json")
        return json.dumps(obj, separators=(",", ":"))

    f = Follower([{"id": 10, "sku": "OW-D", "cap": 110000, "enabled": True}], read)
    out = [f.step(), f.step()]
    seq = 65
    return out + [f.step(), f.step()]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--watch", type=Path)
    parser.add_argument("--port", type=int)
    parser.add_argument("--mode", choices=("head", "hybrid", "tail"), default="head")
    parser.add_argument("--counts", action="store_true")
    parser.add_argument("--steps", type=int, default=4)
    parser.add_argument("--seconds", type=int, default=15)
    args = parser.parse_args()
    if args.watch is None and args.port is None:
        print(json.dumps(demo()))
        return
    if (
        not args.watch
        or args.port is None
        or not 1 <= args.steps <= 60
        or not 2 <= args.seconds <= 3600
    ):
        parser.error(
            "Provide --watch and --port with 1..60 steps, 2..3600 seconds apart"
        )
    rows = json.loads(args.watch.read_text(encoding="utf-8"), object_pairs_hook=unique)
    f = Follower(rows, local(args.port), args.mode, args.counts)
    for i in range(args.steps):
        if i:
            time.sleep(args.seconds)
        print(json.dumps(f.step()), flush=True)


if __name__ == "__main__":
    main()
