"""A separately stoppable lab worker for the local tray."""

import sys

from tools import offerwatch_renew_watchtray as tray


def receive():
    return tray.decode(sys.stdin.buffer.readline(65537))


def send(phase, view=None):
    sys.stdout.buffer.write(
        tray.encode({"phase": phase, "at": tray.stamp(), "view": view}) + b"\n"
    )
    sys.stdout.buffer.flush()


def mark(phase):
    send(phase)
    receive()


def main():
    path = sys.argv[1]
    while True:
        event = receive()
        if not event:
            break
        view = tray.apply(path, event["op"], event["data"], mark=mark)
        send("ready", view)


if __name__ == "__main__":
    main()
