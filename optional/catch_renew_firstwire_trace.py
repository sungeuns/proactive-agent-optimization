"""Project the verified merchant and cohort timeline to a local replay. No raw IDs."""

import argparse
import hashlib
import json
import tempfile
from collections import Counter, defaultdict
from pathlib import Path
from unittest.mock import patch

from . import catch_renew_firstlook_cache as prior

d = prior.d
need = d.need
T = d.WEEK
END = d.END
OUT = d.ROOT / "results/catch-renew-firstwire-trace.json"
PLAN = d.ROOT / "research/catch-renew-firstwire-trace-plan.ko.md"
TRACE = d.ROOT / "artifacts/ow-firstwire/trace.tsv"
PLAN_PIN = "cfcc1b01d33ebddafc83c7397de0fb7d1bd554601bdb8cf1e6ead8f9abc768d2"
PIN = "b73f7c96e40ee621e0ba0ff3e5633227bab0989b77f413c8701a85135cd21a2a"
KINDS = "-+PDW"


class Recorder(prior.Shared):
    def __init__(self):
        super().__init__()
        self.runs = defaultdict(list)
        self.records = []
        self.audit = Counter()

    def finish(self, item, who, now):
        live = self.active[item]
        if now > T and len(live) == 1 and who in live:
            a = max(T, live.start)
            spans = self.runs[item]
            if spans and spans[-1][1] == a:
                spans[-1][1] = now
            else:
                spans.append([a, now])
        super().finish(item, who, now)

    def drop(self, item, now):
        super().drop(item, now)
        count = sum(start < now for start in self.active[item].values())
        self.records.append((now, 3, item, self.now_prices[item], count))

    def offer(self, item, t, start, span):
        self.last_item = item
        super().offer(item, t, start, span)

    def count(self, row, age, short, long, reason):
        self.records.append((self.last_offer[0], 4, self.last_item, short, long))
        super().count(row, age, short, long, reason)

    def prices(self, events, end=END):
        state = {}

        def flush(item, start, last, price, stop, invalid):
            if stop <= T or not price or last + d.DAY <= T or start >= end:
                return
            self.records.append((max(T, start), 2, item, price, 0))
            if last + d.DAY < stop:
                self.records.append((last + d.DAY, 2, item, 0, 0))
                self.audit["stale"] += 1
            elif invalid and stop < end:
                self.records.append((stop, 2, item, 0, 0))
                self.audit["invalid"] += 1

        for now, views, actions in events:
            self.now_prices = views
            for item, price in views.items():
                if item in state:
                    start, last, old = state[item]
                    if old == price and now - last <= d.DAY:
                        state[item] = (start, now, price)
                        continue
                    flush(item, start, last, old, now, not price)
                state[item] = (now, now, price)
            yield now, views, actions
        for item, (start, last, price) in state.items():
            flush(item, start, last, price, end, False)

    def rows(self):
        records = self.records.copy()
        for item, spans in self.runs.items():
            for a, b in spans:
                records.append((a, 1, item, 0, 0))
                records.append((b, 0, item, 0, 0))
        records.sort()
        ids = {}
        for t, kind, item, x, y in records:
            key = ids.setdefault(item, len(ids) + 1)
            yield t - T, KINDS[kind], key, x, y


def capture(folder, path):
    need(hashlib.sha256(PLAN.read_bytes()).hexdigest() == PLAN_PIN)
    need(not path.exists())
    work = Recorder()
    base = d.frozen()
    counts = {}
    with patch.object(d, "tally", work.count):
        audit, groups = d.replay(
            work.prices(d.source.timeline(folder, "cosmetics", counts)), work=work
        )
    need(
        counts == base["rows"]
        and groups == base["groups"]
        and audit == base["audit"]
        and work.usage == base["work"]
    )
    need(work.summary() == prior.frozen())
    print("FirstLook replay identical. Writing temporary trace.", flush=True)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("x", encoding="ascii", newline="") as f:
        for t, k, i, a, b in work.rows():
            f.write(f"{t}\t{k}\t{i}\t{a}\t{b}\n")
    return work.audit


def summarize(rows, end=END - T):
    """Rebuild grids, eligible windows and signals from time-ordered events alone."""
    prices = {}
    active = set()
    known = set()
    recent = {}
    until = {}
    tick = 0
    last = (-1, -1)
    pressure = Counter()
    kinds = Counter()
    hit = Counter()
    peak = 0
    stale = 0
    known_active = 0
    seconds = 0
    for t, k, i, x, y in rows:
        order = KINDS.index(k)
        need(0 <= t <= end and (t, order) >= last and i > 0)
        if t != last[0]:
            recent.clear()
        seconds += max(0, t - max(0, last[0])) * len(active)
        while tick < t:
            pressure["ticks"] += 1
            pressure["reads"] += len(active)
            pressure["requests"] += (len(active) + 99) // 100
            pressure["missing"] += len(active) - known_active
            peak = max(peak, len(active))
            tick += 300
        last = t, order
        kinds[k] += 1
        known.add(i)
        if k == "-":
            need(i in active and x == y == 0 and until.get(i, 0) <= t)
            known_active -= bool(prices.get(i))
            active.remove(i)
        elif k == "+":
            need(t < end and i not in active and x == y == 0)
            known_active += bool(prices.get(i))
            active.add(i)
        elif k == "P":
            old = prices.get(i, 0)
            need(0 <= x != old and y == 0 and t < end and until.get(i, 0) <= t)
            known_active += (i in active) * (bool(x) - bool(old))
            prices[i] = x
            stale += x == 0
            need(i not in recent)
            recent[i] = (old, None)
        elif k == "D":
            need(i in recent and recent[i][1] is None)
            old = recent[i][0]
            need(0 < x == prices[i] and (not t or x < old) and y >= 0)
            need(not y or i in active)
            recent[i] = (old, y)
            pressure["broadcasts"] += bool(y)
            pressure["notices"] += y
        else:
            need(
                i in recent
                and i in active
                and recent[i][1]
                and 0 < x <= y <= min(end - t, d.WEEK)
            )
            old, remaining = recent[i]
            recent[i] = old, remaining - 1
            until[i] = max(until.get(i, 0), t + y)
            for label, duration in (("Short", x), ("Long", y)):
                hit["poll" + label] += -t % 300 < duration
                hit["signal" + label] += 60 < duration
    need(bool(known) and not active and not known_active and len(known) == max(known))
    return {
        "products": len(known),
        "peakActive": peak,
        "activeSeconds": seconds,
        "pressure": pressure,
        "kinds": kinds,
        "hits": hit,
        "unknownChanges": stale,
    }


def scan(path):
    h = hashlib.sha256()

    def events():
        with path.open("rb") as f:
            for line in f:
                h.update(line)
                t, k, i, x, y = line.decode("ascii").removesuffix("\n").split("\t")
                yield int(t), k, int(i), int(x), int(y)

    report = summarize(events())
    return report | {
        "sha256": h.hexdigest(),
        "bytes": path.stat().st_size,
        "source": prior.PIN,
        "plan": PLAN_PIN,
    }


def verify(report):
    need(report["source"] == prior.PIN and report["plan"] == PLAN_PIN)
    if PLAN.exists():
        need(hashlib.sha256(PLAN.read_bytes()).hexdigest() == PLAN_PIN)
    cache = prior.frozen()
    base = d.frozen()
    k = report["kinds"]
    need(set(k) == set(KINDS) and k["+"] == k["-"] == cache["all"]["runs"])
    need(k["W"] == base["audit"]["entries"] and k["D"] == base["audit"]["drops"])
    need(report["activeSeconds"] == cache["all"]["seconds"])
    p = report["pressure"]
    need(
        p["broadcasts"] == base["work"]["broadcasts"]
        and p["notices"] == base["work"]["notices"]
    )
    need(p["ticks"] == cache["batch"]["300"]["unlimited"])
    need(
        p["requests"] == cache["batch"]["300"]["hundred"]
        and p["reads"] == cache["all"]["300"]
    )
    need(0 <= p["missing"] <= p["reads"])
    need(0 < report["peakActive"] <= cache["all"]["products"] <= report["products"])
    for label in ("Long", "Short"):
        need(report["hits"]["poll" + label] == cache["hits"]["300" + label])
        need(
            report["hits"]["signal" + label]
            == base["groups"]["all"]["signal60" + label]
        )
    need(report["unknownChanges"] == sum(report["reasons"].values()) <= k["P"])
    return report


def frozen():
    raw = OUT.read_bytes()
    need(hashlib.sha256(raw).hexdigest() == PIN)
    return verify(json.loads(raw))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--raw", type=Path, metavar="COSMETICS_FOLDER")
    parser.add_argument(
        "--local",
        action="store_true",
        help="Verify or retain the private replay in artifacts",
    )
    args = parser.parse_args()
    report = frozen()
    if args.raw:
        TRACE.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=TRACE.parent, prefix="trace-") as folder:
            path = Path(folder) / "trace.tsv"
            reasons = capture(args.raw, path)
            need(scan(path) | {"reasons": reasons} == report)
            if args.local and not TRACE.exists():
                TRACE.hardlink_to(path)
    if args.local:
        need(scan(TRACE) | {"reasons": report["reasons"]} == report)
    print(json.dumps(report, sort_keys=True))


if __name__ == "__main__":
    main()
