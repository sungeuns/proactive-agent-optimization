"""Serialize the four shelf protocols and check the evidence they retain."""

import gzip
import json
import zlib
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from multiprocessing import get_context
from pathlib import Path

from . import catch_renew_firststock_history_source as source

PLAN = source.ROOT / "research/catch-renew-firststock-history-codes-plan.ko.md"
MODES = ("list", "updates", "explicit", "marked")
need = source.need


class Publisher:
    def __init__(self):
        self.roster = {}
        self.last = {}
        self.ever = set()
        self.out = set()
        self.step = 0

    def publish(self, table):
        newcomers = sorted(
            table.keys() - self.roster.keys(),
            key=lambda k: source.data.digest(source.data.encode(k)),
        )
        for k in newcomers:
            self.roster[k] = len(self.roster) + 1
        self.step += 1
        content = {mode: [] for mode in MODES}
        for k, slot in self.roster.items():
            now = source.code(*table.get(k, source.data.ABSENT))
            if now > 0:
                content["list"].append([slot, now])
            prev = self.last.get(slot)
            if prev == now:
                continue
            v = now if now > 0 else False if now < 0 else None
            content["explicit"].append([slot, v])
            if now > 0:
                content["updates"].append([slot, now])
                row = [slot, now]
                if slot in self.ever and slot in self.out:
                    row.append(1)
                content["marked"].append(row)
                self.ever.add(slot)
                self.out.discard(slot)
            else:
                if prev and prev > 0:
                    content["updates"].append([slot, None])
                    content["marked"].append([slot, None])
                if now < 0:
                    self.out.add(slot)
            self.last[slot] = now
        return {
            k: source.data.encode([self.step, len(self.roster), v])
            for k, v in content.items()
        }


class Reader:
    """One shop, one fixed delivery lane, one format. Reject gaps before any commit."""

    def __init__(self, mode):
        need(mode in MODES)
        self.mode = mode
        self.step = self.total = 0
        self.items = {}

    def read(self, body):
        need(type(body) is bytes and 0 < len(body) <= 16 * 1024 * 1024)
        doc = json.loads(body)
        need(type(doc) is list and len(doc) == 3)
        step, n, rows = doc
        need(type(step) is int and step == self.step + 1)
        need(type(n) is int and self.total <= n <= 100000)
        need(type(rows) is list and len(rows) <= n)
        work = {} if self.mode == "list" else self.items.copy()
        last = 0
        marks = set()
        for row in rows:
            need(type(row) is list and len(row) in (2, 3))
            slot, value = row[:2]
            need(type(slot) is int and last < slot <= n)
            last = slot
            before = work.get(slot)
            if value is False:
                need(self.mode == "explicit")
                price = -1
            elif value is None:
                need(
                    self.mode == "explicit"
                    or (self.mode != "list" and before is not None and before > 0)
                )
                price = 0
            else:
                need(type(value) is int and 0 < value < 10**10)
                price = value
            if len(row) == 3:
                need(
                    self.mode == "marked"
                    and type(row[2]) is int
                    and row[2] == 1
                    and price > 0
                    and before == 0
                )
                marks.add(slot)
            need(before != price)
            work[slot] = price
        if self.mode == "explicit":
            need(len(work) == n)
        self.total, self.step, self.items = n, step, work
        return marks, len(rows)


def score(views, flags):
    stats = {}
    for gap in source.GAPS:
        truth = source.vector()
        matched = source.vector()
        price_only = source.vector()
        for j in range(gap, len(views)):
            for slot, price in views[j].items():
                if price <= 0:
                    continue
                limit = views[j - gap].get(slot, 0)
                if price > limit:
                    continue
                mid = [views[i][slot] for i in range(j - gap + 1, j)]
                high = int(max(mid) > limit)
                came_back = any(slot in flags[i] for i in range(j - gap + 1, j + 1))
                truth[high + 2 * int(-1 in mid)] += 1
                matched[high + 2 * int(came_back)] += 1
                price_only[high + 2 * int(min(mid) <= 0)] += 1
                need(came_back == (-1 in mid))
        stats[str(gap)] = {"explicit": truth, "marked": matched, "assume": price_only}
    return stats


class Trial:
    def __init__(self):
        self.publisher = Publisher()
        self.readers = {k: Reader(k) for k in MODES}
        self.meters = {k: Counter() for k in MODES}
        self.views = []
        self.flags = []

    def add(self, table):
        for mode, body in self.publisher.publish(table).items():
            marks, n = self.readers[mode].read(body)
            self.meters[mode].update(
                rows=n,
                bytes=len(body),
                gzip=len(gzip.compress(body, compresslevel=6, mtime=0)),
                marks=len(marks),
            )
            if mode == "marked":
                self.flags.append(marks)
        self.views.append(self.readers["explicit"].items)
        need(self.views[-1] == self.publisher.last)
        for view in self.readers.values():
            need(
                {i: p for i, p in view.items.items() if p > 0}
                == self.readers["list"].items
            )

    def result(self):
        return {"sizes": self.meters, "gaps": score(self.views, self.flags)}


def work(root, market, files):
    wool = market == "wool"
    codes = (1002, 1003) if wool else (0, 205)
    shops = {s: Trial() for s in codes}
    audits = {s: Counter() for s in codes}
    for rec in files:
        tables, _ = source.data.panel(root, rec, wool, codes, audits)
        for s, t in tables.items():
            shops[s].add(t)
    return {str(k): v.result() for k, v in shops.items()}


def capture(root):
    with ProcessPoolExecutor(max_workers=4, mp_context=get_context("spawn")) as pool:
        jobs = {
            k: pool.submit(work, root, k, v) for k, v in source.data.files().items()
        }
        return {
            "plan": source.sha(PLAN),
            "source": source.sha(Path(__file__)),
            "zlib": zlib.ZLIB_RUNTIME_VERSION,
            "markets": {k: f.result() for k, f in jobs.items()},
        }


if __name__ == "__main__":
    print(json.dumps(capture(source.ROOT / "artifacts"), sort_keys=True, indent=2))
