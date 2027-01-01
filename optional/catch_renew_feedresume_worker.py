"""A disposable buyer process with observable commit boundaries for the lab."""

import sys

from tools import offerwatch_renew_feedresume as agent


def tell(kind, result=None):
    sys.stdout.buffer.write(
        agent.encode({"point": kind, "at": agent.stamp(), "result": result}) + b"\n"
    )
    sys.stdout.buffer.flush()
    return agent.decode(sys.stdin.buffer.readline())


def main():
    path = sys.argv[1]
    event = agent.decode(sys.stdin.buffer.readline())
    tell("read")
    out = agent.apply(path, "check", event, mark=tell)
    message = tell("offer", out)
    if message["seen"]:
        agent.require(out["status"] == "pending")
        result = agent.apply(path, "seen", out["ticket"])
        tell("settled", result)


if __name__ == "__main__":
    main()
