"""Price checks after a public, append-only list. No price or watch goes in a file."""

import json
from collections import Counter, defaultdict
from dataclasses import dataclass

from . import catch_renew_firstknock_scale_replay as sim

need = sim.need
WIDTH = KEEP = 64
RUN = "0123456789abcdef"
HEAD = "headPages"
INLINE = {f"inline{k}": k for k in (1, 2, 4, 8, 16, 32)}
METHODS = (
    "baseline",
    "mod64",
    "unsafeTail",
    "tailFull",
    HEAD,
    *INLINE,
    "tailPages",
    "ids",
)
GAPS = (1, 24, 168, 336, 720)
PHASES = 10


def body(end, ids=None):
    data = {"run": RUN, "end": end}
    if ids is not None:
        data["ids"] = ids
    return json.dumps(data, separators=(",", ":")).encode()


class Book:
    """Each save rewrites the last page. Count complete and incomplete bodies exactly."""

    def __init__(self):
        self.ids = []
        self.head = len(body(0))
        self.tail = len(body(0, []))
        self.last = 0
        self.prefix = [0]
        self.published = Counter()

    def add(self, item):
        self.ids.append(item)
        end = len(self.ids)
        page = (end - 1) // WIDTH
        self.head = len(body(end))
        self.tail = len(body(end, self.ids[-WIDTH:]))
        self.last = len(body(end, self.ids[page * WIDTH :]))
        p = self.published
        p["headBodyBytes"] += self.head
        p["tailBodyBytes"] += self.tail
        p["pageBodyBytes"] += self.last
        p["peakPagesBytes"] = max(
            p["peakPagesBytes"], self.pages(max(0, page + 1 - KEEP), page)
        )
        p["records"] = end
        p["distinctPages"] = page + 1
        p["retainedPages"] = min(KEEP, page + 1)
        if end % WIDTH == 0:
            self.prefix.append(self.prefix[-1] + self.last)

    def pages(self, first, last):
        # A fully written last page may or may not already have entered prefix.
        stop = (
            self.prefix[last] + self.last
            if last == (len(self.ids) - 1) // WIDTH
            else self.prefix[last + 1]
        )
        return stop - self.prefix[first]

    def fetch(self, cursor, inline=0, keep=KEEP):
        """Return number of requested pages, their bytes and whether full recovery is needed."""
        end = len(self.ids)
        need(0 <= cursor <= end and keep > 0 and 0 <= inline <= WIDTH)
        stop = end - inline
        if cursor >= stop:
            return 0, 0, False
        first = cursor // WIDTH
        last = (stop - 1) // WIDTH
        if (end - 1) // WIDTH - first >= keep:
            return 0, 0, True
        return last - first + 1, self.pages(first, last), False


def reads(items):
    return len(items), len({sim.key(x)[1] for x in items})


def bill(payload, prices=(0, 0), pages=(0, 0, False)):
    count, size, full = pages
    rows, split = prices
    return {
        "signals": int(payload > 0),
        "signalBytes": payload,
        "pages": count,
        "pageBytes": size,
        "fullRepairs": int(full),
        "productReads": rows,
        "priceRequests": (rows + 99) // 100,
        "splitPriceRequests": split,
    }


def cost(line, audience=1):
    price = line["priceRequests" if audience == 1 else "splitPriceRequests"]
    calls = (line["signals"] + line["pages"]) * audience + price
    content = (line["signalBytes"] + line["pageBytes"]) * audience
    return {
        "requests": calls,
        "priceRequests": price,
        "signalRequests": audience * line["signals"],
        "pageRequests": audience * line["pages"],
        "markerAndPageBytes": content,
        "productReads": line["productReads"],
        **{
            f"bytesAt{fixed}": calls * fixed + content + 12 * line["productReads"]
            for fixed in (32, 256, 1024)
        },
    }


def score(windows, now, active, visible):
    # Evaluation only. A watch that has ended cannot yield a current opportunity.
    counts = Counter()
    for item, short, long in windows:
        need(item in visible)
        for name, until in (("short", short), ("long", long)):
            if now < until:
                need(item in active)
                for sec in range(4):
                    counts[f"{name}{sec}"] += int(now + sec < until)
    return counts


@dataclass
class Frame:
    cursor: int
    changed: list
    windows: list
    head: int
    charges: dict
    hits: Counter


def page_only(book, cursor, active, windows, now):
    names = set(book.ids[cursor:])
    pages = book.fetch(cursor)
    items = active if pages[2] else names & active
    return bill(book.head, reads(items), pages), score(windows, now, active, names)


class Faults:
    """Delta for replacing adjacent successes by a hold followed by a merged retry."""

    def __init__(self):
        self.changes = [Counter() for _ in range(PHASES)]
        self.missed = [0] * PHASES
        self.stale = [0] * PHASES
        self.corrupt = [Counter() for _ in range(PHASES)]
        self.no_page = [Counter() for _ in range(PHASES)]
        self.prices = [Counter() for _ in range(PHASES)]

    def attempt(self, index, size, old):
        # Every poll is attempted, even when it returns no body.
        k = index % PHASES
        self.missed[k] += size
        self.stale[k] += size - old

    def recover(self, index, prev, cur, book, active, now):
        if not prev or not prev.changed:
            return
        k = (index - 1) % PHASES
        diff = Counter()
        # The failing poll did not confirm any prices. Charge all fetched
        # pages separately if the last page had a different run identifier.
        diff["held"] += 1
        diff["pendingRecords"] += len(prev.changed)
        diff.subtract(prev.hits)
        diff.subtract(prev.charges)
        diff.update(signals=1, signalBytes=prev.head)
        self.corrupt[k].update(
            pages=prev.charges["pages"], pageBytes=prev.charges["pageBytes"]
        )
        if cur is None:
            diff["unrecoveredAtEnd"] += len(prev.changed)
        else:
            diff.subtract(cur.hits)
            diff.subtract(cur.charges)
            merged, hits = page_only(
                book, prev.cursor, active, prev.windows + cur.windows, now
            )
            diff.update(merged)
            diff.update(hits)
        self.changes[k].update(diff)
        if not prev.charges["pages"]:
            self.no_page[k].update(diff)
        if prev.charges["priceRequests"]:
            self.prices[k].update(diff)
            self.prices[k].update(prev.charges)
            self.prices[k].subtract({"signals": 1, "signalBytes": prev.head})

    def report(self, overall, hits):
        cases = defaultdict(list)
        for k, delta in enumerate(self.changes):
            base = Counter(overall)
            base.update(hits)
            for case in ("lostHead", "staleHead", "wrongRunPage", "badPrice"):
                line = base.copy()
                line.update(self.prices[k] if case == "badPrice" else delta)
                if case == "wrongRunPage":
                    line.update(self.corrupt[k])
                    line.subtract(self.no_page[k])
                elif case != "badPrice":
                    line["signalBytes"] -= (
                        self.missed[k] if case == "lostHead" else self.stale[k]
                    )
                cases[case].append(
                    {
                        **cost(line),
                        **{
                            k: line[k]
                            for k in (
                                "held",
                                "pendingRecords",
                                "unrecoveredAtEnd",
                                "short0",
                                "long0",
                                "short3",
                                "long3",
                            )
                        },
                    }
                )
        return dict(cases)


def resume(outages, step, index, ends, book, active):
    """Sample every hour; consider a single absence, not 145 days of sparse subscriptions."""
    if index * step % 3600:
        return
    for hours in GAPS:
        old = index - hours * 3600 // step
        if old < 0:
            continue
        cursor = ends[old]
        n = len(book.ids) - cursor
        first = cursor // WIDTH
        required = (len(book.ids) - 1) // WIDTH - first + 1 if n else 0
        count, size, full = book.fetch(cursor)
        rows = len(set(book.ids[cursor:]) & active)
        r = outages[str(hours)]
        r["samples"] += 1
        r["peakChanges"] = max(r["peakChanges"], n)
        r["peakPagesNeeded"] = max(r["peakPagesNeeded"], required)
        r["peakPagesRead"] = max(r["peakPagesRead"], count)
        r["idealReads"] += rows
        r["tailFullRepairs"] += int(n > WIDTH)
        r["tailReads"] += len(active) if n > WIDTH else rows
        for k in (1, 4, 16, 32, 64, 128):
            r[f"fallbackAt{k}"] += int(required > k)
        r.update(
            bill(book.head, (len(active) if full else rows, 0), (count, size, full))
        )


def quantiles(ns):
    ns = sorted(ns)
    if not ns:
        return {}
    return {f"p{q}": ns[(len(ns) * q - 1) // 100] for q in (50, 90, 95, 99, 100)}


def replay(events, step, end):
    need(end % step == 0 and 3600 % step == 0)
    active = sim.Active()
    book = Book()
    totals = {name: Counter() for name in METHODS}
    outages = defaultdict(Counter)
    hits = Counter()
    lost = Counter()
    records = []
    files = []
    ends = []
    prev = None
    faults = Faults()
    audit = Counter()
    rounds = end // step
    cursor = 0
    last_head = book.head
    sizes = dict.fromkeys(INLINE, book.tail)
    for index in range(rounds):
        now = index * step
        start = len(book.ids)
        windows = []
        while cursor < len(events) and events[cursor][0] <= now:
            t, kind, item, x, y = events[cursor]
            need(index == 0 or t > now - step)
            cursor += 1
            if kind == "interest":
                active.change(item, x)
            elif kind == "target":
                windows.append((item, x, y))
            else:
                need(kind in ("down", "up"))
                book.add(item)
        values = book.ids[start:]
        n = len(values)
        names = set(values)
        end_id = len(book.ids)
        ends.append(end_id)
        full = len(active.items), active.clients.bit_count()
        audit["nonemptyShards"] += full[1]
        totals["baseline"].update(bill(0, full))
        totals["mod64"].update(bill(516, active.match(sim.MODULO, names)))
        exact = reads(names & active.items)
        api = len(body(end_id, sorted(names)))
        totals["ids"].update(bill(api, exact))
        cut = n > WIDTH
        recent = set(values[-WIDTH:]) if cut else names
        partial = reads(recent & active.items) if cut else exact
        totals["unsafeTail"].update(bill(book.tail, partial))
        totals["tailFull"].update(bill(book.tail, full if cut else exact, (0, 0, cut)))
        for label, width in INLINE.items():
            if n:
                sizes[label] = len(body(end_id, book.ids[-width:]))
            extra = book.fetch(start, inline=width)
            totals[label].update(bill(sizes[label], full if extra[2] else exact, extra))
        pages = book.fetch(start, inline=WIDTH)
        totals["tailPages"].update(bill(book.tail, full if pages[2] else exact, pages))
        line, found = page_only(book, start, active.items, windows, now)
        totals[HEAD].update(line)
        hits.update(found)
        if n:
            audit["unique"] += len(names)
            records.append(n)
            files.append(line["pages"])
        if cut:
            audit["overflowEvents"] += n
            audit["overflowWatches"] += full[0]
            lost.update(
                score(
                    [w for w in windows if w[0] not in recent], now, active.items, names
                )
            )
        cur = Frame(start, values, windows, book.head, line, found)
        faults.attempt(index, book.head, last_head)
        faults.recover(index, prev, cur, book, active.items, now)
        last_head = book.head
        prev = cur
        resume(outages, step, index, ends, book, active.items)
    faults.recover(rounds, prev, None, book, active.items, end)
    audit.update(rounds=rounds, changed=len(records), polledEvents=sum(records))
    for t, kind, item, _, _ in events[cursor:]:
        need(t <= end)
        if kind in ("up", "down"):
            book.add(item)
    for row in outages.values():
        del row["splitPriceRequests"]
    return {
        "audit": dict(audit),
        "seller": dict(book.published),
        "changesPerNonemptyPoll": quantiles(records),
        "pagesPerNonemptyPoll": quantiles(files),
        "hits": dict(hits),
        "unsafeLoss": dict(lost),
        "traffic": {k: dict(v) for k, v in totals.items()},
        "faults": faults.report(totals[HEAD], hits),
        "reconnectHours": {k: dict(v) for k, v in outages.items()},
    }
