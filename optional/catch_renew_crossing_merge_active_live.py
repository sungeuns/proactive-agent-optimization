"""Gated follower arrivals strictly after TCP sendall on the lead request."""

import asyncio
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch

from . import catch_renew_crossing_merge_live as burst
from .catch_renew_crossing_merge_live import Flights, clock, lab, need


async def wave(ctx, pool, flights, rep, arm):
    loop = asyncio.get_running_loop()
    sent = asyncio.Event()
    prefix = {}
    work = []
    key = ("local", ctx[1]["change"]["at"], "04524", "OW-A", 1, "KRW", "public-guest")
    original = lab.socket.create_connection

    class FirstConnection:
        def __init__(self, sock):
            self.sock = sock

        def __enter__(self):
            return self

        def __exit__(self, *_):
            self.sock.close()

        def sendall(self, packet):
            self.sock.sendall(packet)
            prefix["sent"] = clock() - t
            loop.call_soon_threadsafe(sent.set)

        def makefile(self, *args):
            stream = self.sock.makefile(*args)
            read = stream.read

            def observed(*params):
                data = read(*params)
                prefix["read"] = clock() - t
                return data

            stream.read = observed
            return stream

    def monitor(*args, **kwargs):
        conn = original(*args, **kwargs)
        return conn if work else FirstConnection(conn)

    def process(scope):
        begin = clock() - t
        z, k = scope[2:4]
        row = lab.run_one(ctx, "one", k, z, 0)
        index = len(work)
        work.append(
            {"sku": k, "zone": z, "begin": begin, "end": clock() - t, "row": row}
        )
        return index, row["bill"]

    def submit(scope):
        return loop.run_in_executor(pool, process, scope)

    async def agent(i):
        if i:
            await sent.wait()
        arrival = clock() - t
        task = submit(key) if arm == "direct" else flights.join(key, submit)
        index, bill = await asyncio.shield(task)
        return [arrival, clock() - t, index, dict(bill)]

    with patch.object(lab.socket, "create_connection", monitor):
        t = clock()
        agents = await asyncio.gather(*(agent(i) for i in range(64)))
        ns = clock() - t
    need(not flights.pending)
    return {
        "name": "same",
        "rep": rep,
        "arm": arm,
        "ns": ns,
        "work": work,
        "agents": agents,
        **prefix,
    }


async def run(ctx):
    flights = Flights()
    with ThreadPoolExecutor(max_workers=1) as pool:
        return [
            await wave(ctx, pool, flights, i // 2, arm)
            for i, arm in enumerate(("direct", "inflight", "inflight", "direct"))
        ]


if __name__ == "__main__":
    with patch.object(burst, "run", run):
        burst.main()
