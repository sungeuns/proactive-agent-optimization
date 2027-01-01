"""Controlled child. The parent kills this process at an observed boundary."""

import json
import sys
from pathlib import Path

from tools import offerwatch_renew_firstinbox as inbox

pages = inbox.pages


def send(record):
    print(json.dumps(record), flush=True)


def pause(stage):
    send({"stage": stage, "at": inbox.clock(None)})
    if sys.stdin.readline() != "exit\n":
        raise ValueError("Missing release")


def main():
    m = json.loads(sys.stdin.readline())
    legacy = m["mode"] == "grid"
    gate = pages.review if legacy else inbox.review
    cut = m["cut"]
    args = Path(m["folder"]), m["watch"], Path(m["db"])

    def trace(frame, event, arg):
        if frame.f_code is not gate.__code__:
            return None
        if cut == "write" and event == "line":
            loc = frame.f_locals
            conn = loc.get("conn" if legacy else "c")
            if (
                conn
                and conn.in_transaction
                and (
                    (
                        legacy
                        and not conn.execute("SELECT count(*) FROM pending").fetchone()[
                            0
                        ]
                    )
                    or (not legacy and "card" in loc)
                )
            ):
                pause("write")
        if cut == "commit" and event == "return" and arg:
            pause("commit")
        return trace

    sys.settrace(trace)
    card = gate(*args, m["quote"], inbox.clock(None) // 1000 if legacy else None)
    sys.settrace(None)
    send({"card": card, "at": inbox.clock(None)})
    if card["action"] == "over":
        if sys.stdin.readline() != "exit\n":
            raise ValueError("Missing release")
        return
    if sys.stdin.readline() != "shown\n":
        raise ValueError("Missing paint")
    if not legacy:
        receipt = {k: card[k] for k in ("store", "sku", "request", "card")}
        inbox.shown(*args, receipt)
    pause("finished")


if __name__ == "__main__":
    main()
