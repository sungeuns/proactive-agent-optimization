"""Let the actual shipping hook trigger six one-shot listeners with Chromium shut."""

import argparse
import json
import secrets
import select
import shutil
import subprocess
import threading
from contextlib import ExitStack
from pathlib import Path

from examples.companion.notice import MODES, emit
from optional import native_display as display

from . import closed, closed_signal
from .floor_trial import ROOT, SPAN, Guest, Shop, chrome, lab, now, require, site, wait

CASES = ("late", "early", "wording", "lost")


class Store(Shop):
    def serve(self, mode, path):
        reply = super().serve(mode, path)
        if path == "read0":
            reply["head"]["rev"] = self.rev
            reply["doc"] = self.bodies[mode]
            record = next(
                r for r in self.rows if r["mode"] == mode and r["op"] == "public"
            )
            record["length"] = len(lab.canonical(reply))
        else:
            reply["rev"] = self.rev
        return reply


def listener(stack, s, mode, shop, origin):
    token = "/" + secrets.token_hex(20)
    src = "http://companion.invalid"
    shop.paths[token] = (mode, src)
    shutil.copyfile(closed.SOURCE / "notice.py", Path(s.env["HOME"]) / "notice.py")
    process = subprocess.Popen(
        ["/usr/bin/python3", "-I", "-B", ROOT / "optional/closed_listener.py"],
        env=s.env,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        text=True,
    )

    def finish():
        process.stdin.close()
        if process.poll() is None:
            process.terminate()
        process.wait(timeout=4)
        process.stdout.close()

    stack.callback(finish)
    send(
        process,
        {
            "renderer": s.processes[-1].pid,
            "port": int(origin.rsplit(":", 1)[1]),
            "origin": src,
            "route": token,
            "timeout_only": False,
            "mode": mode,
        },
    )
    require(
        select.select([process.stdout], [], [], 4)[0]
        and process.stdout.readline() == "listening\n",
        "listener startup",
    )
    return process


def send(p, data):
    p.stdin.write(json.dumps(data) + "\n")
    p.stdin.flush()


def window(shop, screens, workers, label, op, last, ask):
    begin = now()
    state = shop.ask("closed", op=op)
    shop.rev = state["rev"]
    require(
        state["shipping"] and not state["item"] and shop.rev == 1 + int(last),
        "no change",
    )
    same = shop.ask("closed", op="same")
    require(state | {"shipping": False} == same, "unexpected duplicate")
    free = op == "before"
    shop.due = shop.reference(free)
    shop.bodies = {m: emit(m, state, label == "wording") for m in screens}
    shop.index = 0
    shop.rows = []
    frames = {m: [] for m in screens}
    t = now() + 220
    shop.at = [t, t + 60000]
    stop = threading.Event()
    faults = []
    observer = threading.Thread(
        target=closed.observe, args=(screens, t, stop, frames, faults)
    )
    observer.start()
    sent = {}
    inspection = None
    try:
        wait(t)
        for mode, process in workers.items():
            if (state["item"] if mode == "product" else state["shipping"]) and not (
                last and label == "lost"
            ):
                sent[mode] = now() - t
                send(
                    process,
                    {
                        "rev": shop.rev,
                        "html": shop.bodies[mode],
                        "at": t,
                        "end": t + SPAN,
                    },
                )
        wait(t + SPAN + 160)
        shop.index = -1
        require(shop.due == shop.reference(free), "post-sale mismatch")
        if last:
            opened = ask("open")
            after = ask("status")
            inspection = {
                m: {
                    "opened": opened[m]["opened"] - t,
                    "status": r["status"],
                    "inspect": r["at"] - t,
                }
                for m, r in after.items()
            }
            for m in workers:
                workers[m].stdin.close()
                require(workers[m].wait(timeout=4) == 0, "listener failure")
            wait(now() + 1060)
        else:
            wait(t + SPAN + 1030)
    finally:
        stop.set()
        observer.join()
    if faults:
        raise faults[0]
    traces = {}
    for m in sent:
        p = workers[m]
        require(select.select([p.stdout], [], [], 3)[0], "missing receiver report")
        action = p.stdout.readline().strip()
        rec = {"action": action, "bytes": len(shop.bodies[m].encode())}
        if action == "quote":
            require(p.stdout.readline() == "ready\n", "agent startup")
            rec["trace"] = json.loads(p.stdout.readline())
        traces[m] = rec
    require(not shop.errors, "shop transfer failure")
    print(
        label,
        op,
        shop.due,
        [(m, r["action"], r.get("trace", {}).get("status")) for m, r in traces.items()],
        flush=True,
    )
    return t, {
        "source": state,
        "edit": begin - t,
        "same": same["rev"],
        "sent": sent,
        "due": shop.due,
        "after": inspection,
        "frames": frames,
        "reports": traces,
        "requests": shop.rows,
    }


def campaign(shop, origin, label, reverse):
    with ExitStack() as stack:
        shop.paths = {}
        shop.label = label
        shop.ask("closed", op="after")
        initial = shop.ask("closed", op="start")
        require(shop.reference(False) == 105000, "initial quote")
        screens = {
            m: stack.enter_context(display.desktop())
            for m in (MODES[::-1] if reverse else MODES)
        }
        lanes = [closed.register(s) | {"mode": m} for m, s in screens.items()]
        ask = stack.enter_context(chrome(lanes, companion=True))
        version = ask("init")
        display.PANEL.update(
            {
                "utc_exact": (closed.worker.TITLE, closed.worker.BODY),
                "utc_wrong": (
                    closed.worker.TITLE,
                    closed.worker.BODY.replace("90,000", "90,001"),
                ),
            }
        )
        for s in screens.values():
            s.calibrate(prefix="utc_")
        workers = {m: listener(stack, s, m, shop, origin) for m, s in screens.items()}
        armed = ask("arm")
        exits = ask("close")
        first, one = window(
            shop,
            screens,
            workers,
            label,
            "before" if label == "early" else "near",
            False,
            ask,
        )
        second, two = window(
            shop,
            screens,
            workers,
            label,
            "after" if label == "early" else "before",
            True,
            ask,
        )
        ask("quit")
        shop.ask("closed", op="stop")
        return {
            "case": label,
            "initial": initial,
            "delta": second - first,
            "profiles": {
                m: {
                    "arm": armed[m]["at"] - first,
                    "closed": v - first,
                    "version": version[m]["version"],
                }
                for m, v in exits.items()
            },
            "windows": [one, two],
        }


def main(reverse):
    result = (
        ROOT
        / "results"
        / ("closed-signal-repeat.json" if reverse else "closed-signal.json")
    )
    require(not result.exists(), "existing recording")
    with closed_signal.fixture() as fixture:
        shop = Store(fixture)
        shop.set(False)
        require(
            Guest(shop.port, shop.key, shop.pid, shop.metrics, shop.count).preview(
                "quote", "KR", "save10"
            )["total"]
            == 105000,
            "warm-up",
        )
        with site(shop) as origin:
            rows = [
                campaign(shop, origin, label, reverse)
                for label in (CASES[::-1] if reverse else CASES)
            ]
        data = {
            "reverse": reverse,
            "rows": rows,
            "orders": shop.ask("orders")["count"],
            "versions": shop.ask("versions"),
            "quotes": shop.count[0] - 1,
        }
        require(not data["orders"], "unexpected orders")
    with result.open("xb") as f:
        f.write(lab.canonical(data))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    arg = parser.add_mutually_exclusive_group(required=True)
    arg.add_argument("--measure", action="store_true")
    arg.add_argument("--repeat", action="store_true")
    main(parser.parse_args().repeat)
