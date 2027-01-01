"""Coalesce already waiting first reads for one approved public lab page.

The trusted host pins one origin, no Origin or credentials, gzip, no redirects
and a direct connection. It rejects all token/cookie headers before constructing
Reply. Each job owns its grant, clock, database and cart. Jobs are trusted,
bounded calls, not plugins. There is no HTTP client, scheduler or durable cache.
"""

import time
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from dataclasses import dataclass
from email.utils import formatdate, parsedate_to_datetime
from threading import Barrier, BrokenBarrierError, Lock, get_ident

from . import lantern_duet
from .lantern_board import Page
from .lantern_cart import integer, need

POLICY = "public, max-age=5, must-revalidate"


@dataclass(frozen=True)
class Reply:
    merchant: str
    path: str
    data: dict
    headers: tuple
    anonymous: bool


def _validate(page, reply, start, finish):
    need(
        type(reply) is Reply
        and reply.anonymous is True
        and type(reply.headers) is tuple
    )
    header = {}
    vary = []
    for key, value in reply.headers:
        need(type(key) is str and type(value) is str)
        if key == "vary":
            vary.append(value)
        else:
            need(key not in header)
            header[key] = value
    need(sorted(vary) == ["Accept-Encoding", "Origin"])
    need(set(header) == {"date", "x-offerwatch-public", "cache-control"})
    need(
        header["cache-control"] == POLICY and header["x-offerwatch-public"] == "wave-v1"
    )
    date = header["date"]
    stamp = int(parsedate_to_datetime(date).timestamp())
    need(
        formatdate(stamp, usegmt=True) == date
        and start // 1000 <= stamp <= finish // 1000
    )
    data = reply.data
    need(
        type(data) is dict and set(data) == {"id", "slug", "link", "status", "content"}
    )
    need(
        type(data["content"]) is dict
        and set(data["content"]) == {"rendered", "protected"}
    )
    html = page.body(reply.merchant, reply.path, True, data)
    need(html.endswith("\n"))
    body = html[:-1]
    offer = lantern_duet.parse(body, "json")
    expiry = min(stamp * 1000 + 5000, offer["end"] * 1000 - 599)
    return body, expiry


class _Reading:
    """Only the first simultaneous requests can access this one result."""

    def __init__(self, page, clock, permitted, load):
        self.page, self.clock, self.permitted, self.load = page, clock, permitted, load
        self.lock = Lock()
        self.started = False
        self.snapshot = None

    def read(self):
        with self.lock:
            need(self.permitted(self.page) is True)
            path = self.page.path()
            if not self.started:
                # Never retry the shared call after a failure.
                self.started = True
                start = self.clock()
                self.origin = time.monotonic_ns()
                need(integer(start))
                reply = deepcopy(self.load(path))
                finish = self.clock()
                need(integer(finish) and start <= finish)
                try:
                    body, self.expiry = _validate(self.page, reply, start, finish)
                except (
                    KeyError,
                    TypeError,
                    IndexError,
                    AttributeError,
                    OverflowError,
                    RecursionError,
                ) as exc:
                    raise ValueError("Invalid public response") from exc
                self.last = finish
                self.budget = (self.expiry - start) * 1000000
                reply.data["content"]["rendered"] = body
                self.snapshot = reply.data
            need(self.snapshot is not None and self.permitted(self.page) is True)
            now = self.clock()
            need(integer(now) and self.last <= now < self.expiry)
            need(0 <= time.monotonic_ns() - self.origin < self.budget)
            self.last = now
            return self.page.merchant, path, True, deepcopy(self.snapshot)


def fresh(page, *, clock, permitted, load):
    """One direct public origin read. Always used after an individual cart."""
    need(type(page) is Page)
    return _Reading(page, clock, permitted, load).read()


def collect(page, jobs, *, clock, permitted, load, wait_ms=2000):
    """A closed tuple of up to 100 tasks. Returns results in submission order.

    Each task receives a single-use fetch pair bound to this page. No database
    or private cart is provided to another task. A worker that never reads
    (e.g. revoked) retires from the barrier. Always check individual authority
    in each reader and at final display, separately from publisher permission.
    """
    need(type(page) is Page and type(jobs) is tuple and 1 <= len(jobs) <= 100)
    need(
        integer(wait_ms) and 1 <= wait_ms <= 5000 and all(callable(job) for job in jobs)
    )
    path = page.path()
    gate = Barrier(len(jobs), timeout=wait_ms / 1000)
    source = _Reading(page, clock, permitted, load)

    def run(job):
        owner = get_ident()
        uses = 0
        open_job = True

        def get(route):
            nonlocal uses
            need(open_job and owner == get_ident() and route == path and uses < 2)
            uses += 1
            if uses == 1:
                try:
                    gate.wait()
                except BrokenBarrierError as exc:
                    raise ValueError("Late group") from exc
                return source.read()
            return fresh(page, clock=clock, permitted=permitted, load=load)

        try:
            return job(get)
        finally:
            open_job = False
            if uses == 0:
                try:
                    gate.wait()
                except BrokenBarrierError:
                    pass

    with ThreadPoolExecutor(max_workers=len(jobs)) as pool:
        return tuple(pool.map(run, jobs))
