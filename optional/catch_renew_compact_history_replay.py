"""Price histories determine changing membership. Row values are synthetic."""

import zlib
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor
from multiprocessing import get_context

from tools import offerwatch_renew_bulletin as api
from tools import offerwatch_renew_compact_codec as codec
from tools import offerwatch_renew_switchboard_server as hub

from .catch_renew_switchboard_history_replay import HOUR, automatic, batch, keepalives
from .catch_renew_watchlist_history import DAY, WEEK, need

EPOCH = 1700000000
LANES = ("previous", "array", "compact")
CADENCE = {"steady": 0, "hourly": 3600, "tenMinutes": 600}


def fake(slot, start, rev=0):
    """Never reuse observed prices, sale deadlines, SKU or customer fields."""
    price = 10000 + (slot * 2741 + start * 31 + rev * 101) % 120000
    return api.wire.Item(
        slot,
        f"CL-{slot:04d}",
        150000,
        price,
        5000,
        True,
        price,
        EPOCH + start,
        EPOCH + start + DAY,
    )


def stores(data, ticks):
    launch = {}
    signs = defaultdict(set)
    moves = defaultdict(list)
    for key, (rank, t) in data.launch.items():
        k = rank // 1000
        launch[k] = max(WEEK, min(t, launch.get(k, t)))
        signs[k].update(ticks.get(key, ()))
    for r in data.rows:
        rank = data.launch[r.sku][0]
        k, i = divmod(rank, 1000)
        moves[k].append((r.start, 1, i + 1))
        moves[k].append((r.end, 0, i + 1))
    peak = -1
    jobs = []
    for k, start in sorted(launch.items()):
        hours = Counter(t // HOUR for t in signs[k])
        job = start, data.end, sorted(signs[k]), sorted(moves[k])
        jobs.append(job)
        for h in range((start + HOUR - 1) // HOUR, data.end // HOUR):
            if hours[h] > peak:
                high = job, h * HOUR, (h + 1) * HOUR
                peak = hours[h]
    return jobs, high


def history(job, begin=None, stop=None):
    opened, end, signs, moves = job
    a = opened if begin is None else begin
    b = end if stop is None else stop
    times = automatic(opened, end, batch(signs, 105, "tick"))
    reads = [m // 1000 for m in times if a * 1000 <= m < b * 1000]

    def pages():
        i = 0
        items = {}
        for t in reads:
            if i < len(moves) and moves[i][0] <= t:
                items = items.copy()
                while i < len(moves) and moves[i][0] <= t:
                    at, on, pid = moves[i]
                    i += 1
                    if on:
                        need(pid not in items)
                        items[pid] = fake(pid, at)
                    else:
                        del items[pid]
                items = dict(sorted(items.items()))
            yield api.Page(EPOCH + t, items, None, False)

    return measure(pages(), EPOCH + a, keepalives(times, a, b, 25000))


def gzipper():
    return zlib.compressobj(level=6, wbits=31)


def size(z, payload, finish=zlib.Z_SYNC_FLUSH):
    return len(z.compress(payload)) + len(z.flush(finish))


def measure(pages, start, beats):
    """All bytes count complete SSE data frames. Flush gzip at every data boundary."""
    singles = {k: 0 for k in LANES}
    raw = {x: Counter() for x in CADENCE}
    gz = {x: Counter() for x in CADENCE}
    sessions = Counter()
    previous = None
    counts = Counter(beats25=beats)
    sizes = Counter()
    changed = Counter()
    zipped = {}
    slot = {}
    decoder = codec.Decoder()
    for index, page in enumerate(pages, 1):
        n = len(page.items)
        counts["frames"] += 1
        counts["rows"] += n
        sizes[n] += 1
        if previous:
            old = previous.items
            up = sum(item != old.get(k) for k, item in page.items.items())
            down = len(old.keys() - page.items.keys())
            counts["insertsOrChanges"] += up
            counts["removals"] += down
            if n:
                counts["sameNonempty"] += int(not up and not down)
            changed[up + down] += 1
        complete = codec.full(index, page)
        delta = codec.delta(index, page, index - 1, previous) if previous else complete
        chosen = delta if len(delta) < len(complete) else complete
        counts["delta"] += int(len(delta) < len(complete))
        need(decoder.packet(chosen) == page)
        conventional = (
            b"data: "
            + codec.dump(
                {
                    "v": 1,
                    "at": page.at,
                    "items": list(page.items.values()),
                    "next": page.next,
                    "more": False,
                }
            )
            + b"\n\n"
        )
        if not previous or previous.items is not page.items:
            need(hub.encode(page) == conventional)
        previous = page
        packets = (conventional, complete, chosen)
        for name, packet in zip(LANES, packets, strict=True):
            singles[name] += size(gzipper(), packet, zlib.Z_FINISH)

        for profile, cadence in CADENCE.items():
            boundary = (page.at - start) // cadence if cadence else 0
            first = slot.get(profile) != boundary
            if first:
                if profile in zipped:
                    for lane, z in zipped[profile].items():
                        gz[profile][lane] += size(z, b"", zlib.Z_FINISH)
                    counts[profile + "Fallback"] += len(conventional) - 8 + 500
                slot[profile] = boundary
                sessions[profile] += 1
                zipped[profile] = {name: gzipper() for name in LANES}
                if chosen is not complete:
                    need(codec.Decoder().packet(complete) == page)
            for name, packet in zip(LANES, packets, strict=True):
                if first and name == "compact":
                    packet = complete
                raw[profile][name] += len(packet)
                gz[profile][name] += size(zipped[profile][name], packet)
    for profile, streams in zipped.items():
        for name, z in streams.items():
            gz[profile][name] += size(z, b"", zlib.Z_FINISH)
    return {
        "observations": counts,
        "histogram": sizes,
        "edits": changed,
        "sessions": sessions,
        "singleGzip": singles,
        **{"raw_" + k: v for k, v in raw.items()},
        **{"gzip_" + k: v for k, v in gz.items()},
    }


def merge(records):
    joined = defaultdict(Counter)
    for r in records:
        for field, values in r.items():
            joined[field].update(values)
    return {key: {str(k): v for k, v in row.items()} for key, row in joined.items()}


def simulate(markets, workers=4):
    out = {}
    # No fork server or shared copy of the raw timeline in worker processes.
    with ProcessPoolExecutor(
        max_workers=workers, mp_context=get_context("spawn")
    ) as pool:
        for name, (data, ticks) in markets.items():
            jobs, hot = stores(data, ticks)
            peak = merge([history(*hot)])
            print(name, "peak", peak["observations"], flush=True)
            totals = []
            for i, r in enumerate(pool.map(history, jobs), 1):
                totals.append(r)
                if i % 10 == 0:
                    print(name, i, "of", len(jobs), flush=True)
            out[name] = {"load": merge(totals), "peak": peak}
    return out
