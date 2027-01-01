"""Follow-up to the back-to-back test. Include a quiet 51 seconds."""

import asyncio
import hashlib
import json
import socket
import tempfile
import time
from contextlib import ExitStack
from pathlib import Path

from tools.offerwatch_renew_watchlist import require

from .catch_renew_switchboard_scale import ROOT, fingerprints
from .catch_renew_switchboard_scale_live import (
    LOCAL,
    Origin,
    Receiver,
    api,
    collect,
    elapsed,
    sw,
)


def inputs():
    paths = [
        "optional/catch_renew_switchboard_scale_idle.py",
        "optional/catch_renew_switchboard_scale_idle_run.sh",
    ]
    return fingerprints() | {
        p: hashlib.sha256((ROOT / p).read_bytes()).hexdigest() for p in paths
    }


async def main():
    require(
        Path.cwd() == Path("/lab") and [n for _, n in socket.if_nameindex()] == ["lo"]
    )
    with tempfile.TemporaryDirectory() as folder, ExitStack() as stack:
        origin = Origin(Path(folder))
        async with await asyncio.start_server(origin.handle, LOCAL, 0) as store:
            origin.port = store.sockets[0].getsockname()[1]
            groups = []
            for heartbeat in (0, 2, 15, 25):
                clients = [Receiver() for _ in range(8)]
                if heartbeat:
                    board = stack.enter_context(
                        sw.service(folder, origin.fetch, heartbeat=heartbeat)
                    )
                    port, path = board.server_address[1], sw.STREAM
                else:
                    port, path = origin.port, api.BULLETIN
                groups.append((clients, port, path))
                for client in clients:
                    stack.callback(client.close)

            async def read_all(start):
                return await asyncio.gather(
                    *(
                        collect(clients, origin, port, start, path)
                        for clients, port, path in groups
                    )
                )

            initial = await read_all(time.monotonic_ns())
            start = time.monotonic_ns()
            reads = origin.reads
            await asyncio.sleep(51)
            gap = elapsed(start)
            idle_reads = origin.reads - reads
            changed = time.monotonic_ns()
            origin.change(1)
            final = await read_all(changed)
            print(
                json.dumps(
                    {
                        "source": inputs(),
                        "intervals": [0, 2, 15, 25],
                        "gapUs": gap,
                        "idleReads": idle_reads,
                        "initial": initial,
                        "final": final,
                        "totalReads": origin.reads,
                    }
                )
            )


if __name__ == "__main__":
    asyncio.run(main())
