"""Isolated prospective reader. No seller time, price, case or change inputs."""

import json
import sys
import threading
from concurrent.futures import ThreadPoolExecutor
from http.client import HTTPConnection
from pathlib import Path

from tools.notice_changes import decode, tag
from tools.sale_times import parse_time

from .blind import ms
from .fresh_buyer import KEYS, emit
from .prices import require
from .reader import SKU

LANES = (
    "frozen",
    "near",
    "poll",
    "poll_offer",
    "wait",
    "wait_offer",
    "every",
    "return",
)
WAITS = "efh"
TIMES = {
    "a": (),
    "b": (6200,),
    "c": (2200, 6200),
    "d": (2200, 6200),
    "e": (200, None),
    "f": (200, None),
    "g": tuple(range(200, 12000, 1000)),
    "h": (5200, None),
}


def fetch(port, key, previous=None, *, wait=False):
    typed = key in "df"
    path = ("/offer" if typed else "/notice") + ("?wait=6" if wait else "")
    headers = {} if not previous else {"If-None-Match": previous["tag"]}
    start = ms()
    conn = HTTPConnection("127.0.0.1", port, timeout=8)
    try:
        conn.request("GET", path, headers=headers)
        response = conn.getresponse()
        data = response.read(4097)
        token = response.getheader("ETag")
        require(
            response.getheader("Cache-Control") == "no-cache",
            "Unexpected cache directive",
        )
        if response.status == 304:
            require(
                previous and not data and token == previous["tag"], "Bad validation"
            )
            when = previous["start"]
        else:
            require(
                response.status == 200
                and len(data) <= 4096
                and token == tag(data.decode()),
                "Bad reply",
            )
            when = decode(data.decode(), SKU, typed)
        return {
            "sent": start,
            "got": ms(),
            "path": path,
            "if": headers.get("If-None-Match"),
            "tag": token,
            "status": response.status,
            "bytes": len(data),
            "start": when,
        }
    finally:
        conn.close()


def persist(root, key, row):
    path = root / key / "latest.json"
    tmp = path.with_suffix(".pending")
    tmp.write_text(json.dumps(row), encoding="utf8")
    tmp.replace(path)


def due(when):
    return (
        []
        if when is None
        else [int(parse_time(when).timestamp()) * 1000 + t for t in (550, 2550)]
    )


class Reader:
    def __init__(self, folder, port, base, reserve=False):
        self.reserve = reserve
        self.port = port
        self.base = base
        self.root = folder
        self.lock = threading.Lock()
        self.state = {
            k: json.loads((folder / k / "latest.json").read_bytes()) for k in KEYS
        }
        self.log = {k: [] for k in KEYS}
        self.checked = {k: [] for k in KEYS}
        self.closed = {k: threading.Event() for k in KEYS}
        self.next = {k: due(self.state[k]["start"]) for k in KEYS}

    def read(self, key):
        stop = self.closed[key]
        reserve = self.reserve and key in "cd"
        for delta in (200, 3200) if reserve else TIMES[key]:
            if delta is not None and stop.wait(
                max(0, (self.base + delta - ms()) / 1000)
            ):
                return
            if stop.is_set():
                return
            row = fetch(self.port, key, self.state[key], wait=reserve or key in WAITS)
            with self.lock:
                row["applied"] = not stop.is_set()
                row["recorded"] = ms()
                self.log[key].append(row)
                if stop.is_set():
                    return
                if row["status"] == 200:
                    persist(self.root, key, row)
                    self.state[key] = row
                    self.next[key] = due(row["start"])
                    if row["start"] is None:
                        return

    def step(self, finished):
        with self.lock:
            for key in finished:
                self.closed[key].set()
            now = ms()
            ready = {}
            for k in KEYS:
                if (
                    self.closed[k].is_set()
                    or not self.next[k]
                    or self.next[k][0] > now
                    or len(self.checked[k]) >= 2
                ):
                    continue
                ready[k] = {
                    "due": self.next[k].pop(0),
                    "observed": now,
                    "tag": self.state[k]["tag"],
                }
                self.checked[k].append(ready[k])
            return ready

    def follow(self):
        emit(self.state)
        with ThreadPoolExecutor(8) as pool:
            workers = [pool.submit(self.read, k) for k in KEYS]
            for line in sys.stdin:
                request = json.loads(line)
                if request == "end":
                    self.step(KEYS)
                    break
                emit(self.step(request))
            for worker in workers:
                worker.result()
            emit(self.log)


if __name__ == "__main__":
    root = Path(sys.argv[1])
    port = int(sys.argv[2])
    if sys.argv[3] == "first":
        rows = {k: fetch(port, k) for k in KEYS}
        for k, row in rows.items():
            persist(root, k, row)
        emit(rows)
    else:
        Reader(root, port, int(sys.argv[3]), sys.argv[4:] == ["reserve"]).follow()
