"""The lab producer has no subscription input. Only the gate gets the public FIFO."""

import json
import os
import runpy
import sys
import time
from types import SimpleNamespace


def us():
    return time.monotonic_ns() // 1000


def path(name, i):
    a = 118000 + (i // 4 % 3) * 400
    b = 108000 + (i // 6 % 2) * 900
    if name == "both" and 3 <= i < 29:
        a = b = 89000
    if name == "A" and 7 <= i < 27:
        a = 89000
    if name == "B" and 5 <= i < 31:
        b = 89000
    if name == "gap":
        if i == 4:
            a = b = None
        if 5 <= i < 27:
            a = b = 89000
    if name == "short" and 8 <= i < 14:
        a = b = 89000
    if name == "again" and 4 <= i < 30:
        a = b = 89000
    return [a, b]


def serve():
    publish = SimpleNamespace(**runpy.run_path("/lab/publish.py"))
    fifo = "/tmp/sales"
    os.mkfifo(fifo, mode=0o600)
    print("ready", flush=True)
    previous = None
    with open(fifo, "wb", buffering=0) as pipe:
        for line in sys.stdin:
            market, name, start = json.loads(line)
            journal = []
            for i in range(33):
                target = start + 40000 * i
                time.sleep(max(0, (target - us()) / 1000000))
                rev = (previous[0] if previous else 0) + 1
                price = path(name, i)
                clock = int(time.time_ns() // 1000000)
                totals = price + [
                    126000 + idx * 419 + ((rev + idx) // 62) % 2 for idx in range(62)
                ]
                current = [rev, clock, totals]
                begin = us()
                packet = publish.encode(
                    json.dumps(
                        {**market, "previous": previous, "current": current}
                    ).encode()
                )
                release = us()
                publish.fg.require(pipe.write(packet) == len(packet))
                journal.append(
                    [rev, i, clock, price, len(packet), begin, release, us()]
                )
                previous = current
            print(json.dumps(journal), flush=True)
    os.unlink(fifo)


if __name__ == "__main__":
    serve()
