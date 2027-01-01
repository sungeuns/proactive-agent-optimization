"""One-shot watch intervals and public revisions, streamed in memory only."""

import subprocess
from collections import defaultdict, deque
from pathlib import Path
from tempfile import TemporaryDirectory

from . import catch_renew_firstwire_trace as wire

d = wire.d
need = d.need
WEEK, DAY, END = d.WEEK, d.DAY, d.END
REDUCER = Path(__file__).with_suffix(".cpp")


def project(events, end=END):
    """Emit time spans without account IDs, prices or original product numbers.

    FirstWire collapses concurrent interests. Reconstruct their end times and
    first opportunities before coalescing. Only active carts need account keys.
    """
    products = {}
    watches = defaultdict(dict)
    prices = {}
    queue = deque()

    def revision(item, t):
        return f"P {products.setdefault(item, len(products))} {max(t - WEEK, 0)}\n"

    def flush(item, until, invalid):
        start, last, price = prices[item]
        if until > WEEK and price and last + DAY > WEEK:
            yield revision(item, start)
            if last + DAY < until:
                yield revision(item, last + DAY)
            elif invalid and until < end:
                yield revision(item, until)

    def close_window(item, watch, until):
        if watch[2] >= WEEK and watch[3] == 0:
            last = prices[item][1]
            need(watch[2] <= last < until)
            watch[3] = last + 1
            watch[4] = min(last + DAY, until)

    def finish(item, who, until):
        watch = watches[item].pop(who, None)
        if watch is None or until <= WEEK:
            return
        close_window(item, watch, until)
        slot = products.setdefault(item, len(products))
        start = max(watch[0] - WEEK, 0)
        t, a, b = (max(-1, x - WEEK) for x in watch[2:])
        yield f"R {slot} {who % 100} {start} {until - WEEK} {t} {a} {b}\n"

    def expire(now):
        while queue and queue[0][0] + WEEK <= now:
            start, item, who = queue.popleft()
            watch = watches[item].get(who)
            if watch and watch[0] == start:
                yield from finish(item, who, start + WEEK)

    for now, views, actions in events:
        yield from expire(now)
        if actions:
            batch = {}
            for item, who, value in actions:
                if batch.setdefault((item, who), value) != value:
                    batch[item, who] = None
            for (item, who), value in batch.items():
                yield from finish(item, who, now)
                if value:
                    # start, threshold, crossing, short end, long end
                    watches[item][who] = [now, value * 95 // 100, -1, 0, 0]
                    queue.append((now, item, who))
        for item, price in views.items():
            if item in prices:
                start, last, old = prices[item]
                if price == old and now - last <= DAY:
                    prices[item] = start, now, price
                    continue
                yield from flush(item, now, not price)
                drop = 0 < price < old and now - last <= DAY
                for watch in watches[item].values():
                    close_window(item, watch, now)
                    if (
                        drop
                        and watch[2] == -1
                        and watch[0] < now
                        and price <= watch[1] < old
                    ):
                        watch[2] = now
            prices[item] = now, now, price
    yield from expire(end)
    for item, active in watches.items():
        for who in list(active):
            yield from finish(item, who, end)
    for item in prices:
        yield from flush(item, end, False)


def compile_reducer(folder):
    exe = Path(folder) / "fleet"
    subprocess.run(
        ["g++", "-std=c++17", "-Wall", "-Wextra", "-Werror", "-O3", REDUCER, "-o", exe],
        check=True,
    )
    return exe


def run(exe, lines, ticks=(END - WEEK) // 300):
    with subprocess.Popen(
        [exe, str(ticks)],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        text=True,
        encoding="ascii",
    ) as process:
        with process.stdin as f:
            f.writelines(lines)
        output = process.stdout.read()
        need(process.wait() == 0)
    return parse(output)


def capture(folder):
    counts = {}
    with TemporaryDirectory() as tmp:
        exe = compile_reducer(tmp)
        data = run(exe, project(d.source.timeline(folder, "cosmetics", counts)))
    need(counts == d.frozen()["rows"])
    return data


METRICS = [
    "ticks",
    "watches",
    "items",
    "batches",
    "groups",
    "groupRows",
    "heads",
    "indexRows",
    "cold",
    "refreshed",
    "unrelated",
    "sent",
    "wanted",
    "checks",
    "gone",
    "peak",
    "items10",
    "watches10",
    "items100",
    "watches100",
    "items256",
    "watches256",
    "deltaCold",
    "deltaPages",
    "deltaRows",
    "deltaWanted",
]
SPLITS = ("all", "other")
POLICIES = ("continuous", "short", "long")


def parse(text):
    result = {}
    for line in text.splitlines():
        tag, *values = line.split()
        fields = list(map(int, values))
        if tag == "C":
            need(not result)
            keys = ("products", "pages", "registrations", "revisions", "newVersions")
            result["catalog"] = dict(zip(keys, fields, strict=True))
        elif tag == "D":
            keys = ("initial", "peak1", "peak2", "peak4", "peak8")
            result["delta"] = dict(zip(keys, fields, strict=True))
        elif tag == "H":
            split, *counts = fields
            need(SPLITS[split] not in result)
            result[SPLITS[split]] = {
                "hits": dict(
                    zip(
                        (
                            "offers",
                            "short",
                            "long",
                            "short5",
                            "long5",
                            "short15",
                            "long15",
                            "short30",
                            "long30",
                        ),
                        counts,
                        strict=True,
                    )
                )
            }
        else:
            need(tag == "R")
            mode, owners, split, *row = fields
            dst = result[SPLITS[split]].setdefault(POLICIES[mode], {})
            need(str(owners) not in dst)
            dst[str(owners)] = dict(zip(METRICS, row, strict=True))
    return result
