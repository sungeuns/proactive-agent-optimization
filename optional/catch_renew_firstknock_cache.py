"""Rebuild price crossings from NGINX request bytes and Chromium responses offline."""

import json
from collections import defaultdict, deque
from email.utils import formatdate
from math import ceil

from . import catch_renew_firstknock_cache_browser as ui
from . import catch_renew_firstknock_cache_flow as flow
from . import catch_renew_firstknock_cache_live as lab

BASE = lab.ROOT / "results"
NAME = "catch-renew-firstknock-cache"
OUT = BASE / f"{NAME}.json"
PINS = {
    "socket": "1d7f40642d46237c9edf5520c223971c2c0d6f899df069b4491051af7626bf0e",
    "browser": "bc698079555865afdd3189d82a6c69c6f343a990e738cc1b419f427c8b26043e",
}
need = lab.need


def read(kind):
    suffix = "" if kind == "socket" else "-browser"
    raw = (BASE / "measured" / f"{NAME}{suffix}.json").read_bytes()
    need(lab.digest(raw) == PINS[kind])
    return json.loads(raw)


def positive(v):
    need(type(v) is int and v > 0)
    return v


def published(item, epoch, slot, seq, price, pad):
    at, mtime, size, signature = item
    due = epoch + lab.SCHEDULE[slot][0] * 1000
    raw = lab.body(seq, price, pad)
    need(size == len(raw) and lab.digest(raw) == signature)
    need(due <= positive(mtime) // 1000 <= positive(at) < due + 100_000)
    sec = mtime // 1_000_000_000
    need(sec == due // 1_000_000)
    return at, formatdate(sec, usegmt=True), f'"{sec:x}-{size:x}"', raw.decode()


class Score:
    def __init__(self):
        self.response = 0
        self.request = 0
        self.body = 0
        self.held = 0
        self.stale = 0
        self.stale_next = 0
        self.stale_changed = 0
        self.first = []
        self.delays = []
        self.values = {}

    def record(self, run, slot, seq, price, text, status, rq, rp, size, elapsed):
        need(status in (200, 304))
        self.response += positive(rp)
        self.request += positive(rq)
        self.body += size
        self.held += int(status == 304)
        self.delays.append(elapsed)
        got = json.loads(text)
        need(got[1] == "OW-D")
        stale = got != [seq, "OW-D", price]
        if stale:
            need(got[0] < seq and status == 304)
            self.stale += 1
            self.stale_changed += int(lab.SCHEDULE[slot][1] is not None)
            self.stale_next += int(slot in (8, 12))
        prev = self.values.get(run)
        if prev is not None and prev > lab.CAP >= got[2] and not stale:
            self.first.append((run, slot))
        self.values[run] = got[2]

    def metrics(self):
        intervals = []
        open_slot = None
        for i, (ms, price) in enumerate(lab.SCHEDULE):
            if price is None:
                continue
            if price > lab.CAP:
                open_slot = None
            elif open_slot is None:
                open_slot = i
                intervals.append(i)
        need(intervals == [1, 4, 7, 10, 14])
        hits = [0] * len(intervals)
        seen = set()
        for run, slot in self.first:
            index = max(i for i, start in enumerate(intervals) if start <= slot)
            need((run, index) not in seen)
            seen.add((run, index))
            hits[index] += 1
        return {
            "reads": len(self.delays),
            "http304": self.held,
            "olderRevision": self.stale,
            "olderAfterWrite": self.stale_changed,
            "olderNextSecond": self.stale_next,
            "crossingsByStart": hits,
            "hits": sum(hits),
            "requestBytes": self.request,
            "responseBytes": self.response,
            "bodyBytes": self.body,
            "totalBytes": self.response + self.request,
            "p95Us": sorted(self.delays)[ceil(len(self.delays) * 0.95) - 1],
        }


def verify_socket(r, slot, run, states, scores, posted, seq, price, minimum, deadline):
    need(list(r) == lab.order(run, slot))
    for key, (start, end, request, raw, data) in r.items():
        c = lab.CLIENTS[key]
        pub, modified, tag, expected = posted[c.lengths]
        need(max(minimum, pub) <= positive(start) <= positive(end) < deadline)
        headers, old = states.get(key, ({}, None))
        need(request.encode() == lab.request(c, slot, headers))
        code, fields = lab.parse(raw.encode())
        need(
            fields["server"] == "nginx/1.28.3" and fields["connection"] == "keep-alive"
        )
        need(fields["etag"] == tag and fields["last-modified"] == modified)
        if code == 200:
            need(data == expected and int(fields["content-length"]) == len(data))
            states[key] = (fields, data)
        else:
            need(not data and old is not None)
            need(
                f"If-None-Match: {tag}" in request
                or f"If-Modified-Since: {modified}" in request
            )
        scores[key].record(
            run,
            slot,
            seq,
            price,
            states[key][1],
            code,
            len(request),
            len(raw) + len(data),
            len(data),
            end - start,
        )
        minimum = end


def verify_browser(
    r, slot, run, states, scores, posted, seq, price, minimum, deadline, events
):
    replies = r["replies"]
    need(r["calls"] == (slot + 1) * len(ui.ARMS))
    need([a[0] for a in replies] == [job[0] for job in ui.jobs(run, slot)])
    pub, modified, tag, expected = posted[1]
    for target, start, end, code, etag, stamp, cache, data in replies:
        key = list(ui.ARMS)[int(target[1])]
        need(
            code == 200
            and max(pub, minimum) // 1000
            <= positive(start)
            <= positive(end)
            < deadline // 1000
        )
        need(events[target])
        event = events[target].popleft()
        t, url, status, rq, rp, size, control, ims, inm, returned, last, token = event
        need(url == target and start <= int(t.replace(".", "")) <= end)
        status = int(status)
        need(
            modified == last == stamp
            and (etag or "") == token
            and (cache or "") == returned
        )
        need(token == ("" if key == "originOff" else tag))
        need(
            returned
            == {"originNoStore": "no-store", "originNoCache": "no-cache"}.get(key, "")
        )
        need(
            control
            == {
                "noCache": "max-age=0",
                "noStore": "no-cache",
                "reload": "no-cache",
            }.get(key, "")
        )
        prior = states.get(key)
        if ims or inm:
            need(
                prior and (not ims or ims == prior[1]) and (not inm or inm == prior[2])
            )
        if status == 304:
            need(prior and data == prior[0] and int(size) == 0)
            need(inm == tag or ims == modified)
        else:
            need(status == 200 and data == expected and int(size) == len(data))
            states[key] = (data, last, token)
        scores[key].record(
            run,
            slot,
            seq,
            price,
            data,
            status,
            int(rq),
            int(rp),
            int(size),
            1000 * (end - start),
        )


def verify(doc, kind):
    browser = kind == "browser"
    need(browser or kind == "socket")
    need(doc["sources"] == (ui.sources() if browser else lab.sources()))
    need(len(doc["runs"]) == lab.RUNS)
    scores = {k: Score() for k in (ui.ARMS if browser else lab.CLIENTS)}
    events = defaultdict(deque)
    if browser:
        need(
            doc["versions"]
            == {"node": "24.19.0", "browser": "153.0.8010.12", "playwright": "1.63.0"}
        )
        for event in doc["access"]:
            events[event[1]].append(event)
    else:
        need(doc["python"] == "3.14.6")
    last = 0
    for run, row in enumerate(doc["runs"]):
        states = {}
        epoch = positive(row["epoch"])
        need(epoch % 1_000_000 == 0 and epoch > last)
        last = epoch + lab.SCHEDULE[-1][0] * 1000
        seq = 100
        posted = {}
        price = None
        for slot, ((ms, value), r) in enumerate(
            zip(lab.SCHEDULE, row["steps"], strict=True)
        ):
            minimum = epoch + ms * 1000
            deadline = minimum + 100_000
            if value is not None:
                price = value
                seq += 1
                arrays = {"1": r["publish"]} if browser else r["publish"]
                need(set(arrays) == ({"1"} if browser else {"1", "2", "8"}))
                posted = {
                    int(k): published(v, epoch, slot, seq, price, int(k))
                    for k, v in arrays.items()
                }
            else:
                need(not r["publish"])
            args = (slot, run, states, scores, posted, seq, price, minimum, deadline)
            if browser:
                verify_browser(r, *args, events)
            else:
                verify_socket(r["get"], *args)
    need(not any(events.values()))
    return {k: v.metrics() for k, v in scores.items()}


def replay():
    return {
        "evidence": PINS,
        "saveReplay": flow.replay(),
        "startSlots": [1, 4, 7, 10, 14],
        "opportunitiesPerPolicy": lab.RUNS * 5,
        "runs": lab.RUNS,
        "socket": verify(read("socket"), "socket"),
        "browser": verify(read("browser"), "browser"),
    }


def frozen():
    actual = replay()
    need(json.loads(OUT.read_bytes()) == actual)
    return actual


if __name__ == "__main__":
    summary = frozen()
    for group in ("socket", "browser"):
        for arm, row in summary[group].items():
            print(group, arm, row["hits"], row["http304"], row["totalBytes"])
