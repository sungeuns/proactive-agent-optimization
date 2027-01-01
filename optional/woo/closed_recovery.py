"""Two independent local deadlines. No sale schedule is given to either timer."""

import argparse
import json
import threading
from contextlib import ExitStack
from http.client import HTTPConnection
from pathlib import Path

from examples.companion.notice import emit
from examples.companion.owner import Owner
from optional import native_display as display

from . import closed, closed_signal
from .closed_campaign import Store, listener, send
from .floor_trial import ROOT, SPAN, Guest, chrome, lab, now, require, site, wait

TIMES = {"event": [], "once": [5750], "twice": [1650, 5750]}
CASES = ("normal", "lost", "first", "both", "delayed")


class Current(Store):
    def serve(self, mode, path):
        if path == "schedule":
            return (
                self.current
                if self.current and self.current["at"] <= now() < self.current["end"]
                else {}
            )
        return super().serve(mode, path)


def run(shop, origin, label, reverse):
    with ExitStack() as stack:
        shop.current = {}
        shop.paths = {}
        shop.label = label
        shop.ask("closed", op="after")
        initial = shop.ask("closed", op="start")
        require(
            shop.reference(False) == 105000 and initial["rev"] == 0, "initial checkout"
        )
        keys = list(TIMES)
        if reverse:
            keys.reverse()
        screens = {m: stack.enter_context(display.desktop()) for m in keys}
        lanes = [closed.register(s) | {"mode": m} for m, s in screens.items()]
        ask = stack.enter_context(chrome(lanes, companion=True))
        opened = ask("init")
        display.PANEL.update(
            {
                "utc_exact": (closed.worker.TITLE, closed.worker.BODY),
                "utc_wrong": (
                    closed.worker.TITLE,
                    closed.worker.BODY.replace("90,000", "90,001"),
                ),
            }
        )
        owners = {}
        agents = {}
        routes = {}
        for m, s in screens.items():
            s.calibrate(prefix="utc_")
            owners[m] = Owner(Path(s.env["HOME"]) / "watch.db")
            agents[m] = listener(stack, s, "json", shop, origin)
            token = next(reversed(shop.paths))
            routes[m] = token
            shop.paths[token] = (m, shop.paths[token][1])
        armed = ask("arm")
        exits = ask("close")
        epoch = now()
        checks = {m: [] for m in keys}
        arrivals = {m: [] for m in keys}
        faults = []
        lock = threading.Lock()

        def deliver(m, src, msg):
            with lock:
                arrivals[m].append(
                    {"source": src, "rev": msg["rev"], "stamp": now() - epoch}
                )
                send(agents[m], msg)

        def timer(m):
            try:
                for offset in TIMES[m]:
                    wait(epoch + offset)
                    if owners[m].handle("status")["status"] != "armed":
                        continue
                    path = routes[m]
                    row = {"scheduled": offset, "start": now() - epoch}
                    client = HTTPConnection(
                        "127.0.0.1", int(origin.rsplit(":", 1)[1]), timeout=1
                    )
                    try:
                        client.request(
                            "GET",
                            path + "/schedule",
                            headers={"Origin": shop.paths[path][1]},
                        )
                        r = client.getresponse()
                        raw = r.read(8192)
                        require(r.status == 200, "read failure")
                        result = json.loads(raw)
                    finally:
                        client.close()
                    row.update(bytes=len(raw), end=now() - epoch, rev=result.get("rev"))
                    checks[m].append(row)
                    if result:
                        deliver(m, "timer", result)
            except Exception as ex:  # noqa: BLE001 - foreground reports failure
                faults.append(ex)

        threads = [threading.Thread(target=timer, args=(m,)) for m in keys]
        for t in threads:
            t.start()
        frames = {m: [] for m in keys}
        stop = threading.Event()
        sampler = threading.Thread(
            target=closed.observe, args=(screens, epoch, stop, frames, faults)
        )
        sampler.start()
        windows = []
        try:
            for i, op in enumerate(
                ("before", "after") if label == "first" else ("near", "before")
            ):
                if i and label == "delayed":
                    wait(now() + 1600)
                state = shop.ask("closed", op=op)
                require(
                    state["shipping"] and not state["item"] and state["rev"] == i + 1,
                    "hook",
                )
                shop.rev = i + 1
                shop.due = shop.reference(op == "before")
                shop.bodies = {m: emit("json", state, False) for m in keys}
                shop.rows = []
                shop.index = 0
                start = now() + 260
                shop.at = [start, start + 60000]
                msg = {
                    "at": start,
                    "end": start + SPAN,
                    "rev": i + 1,
                    "html": shop.bodies[keys[0]],
                }
                shop.current = msg
                wait(start)
                sent = label != "both" and not (
                    label in ("lost", "delayed") and i or label == "first" and not i
                )
                if sent:
                    for m in keys:
                        deliver(m, "event", msg)
                wait(start + SPAN + 140)
                shop.index = -1
                shop.current = {}
                require(shop.reference(op == "before") == shop.due, "independent cart")
                windows.append(
                    {
                        "state": state,
                        "start": start - epoch,
                        "sent": sent,
                        "due": shop.due,
                        "requests": shop.rows,
                    }
                )
                wait(start + SPAN + 1190)
            for t in threads:
                t.join()
            for p in agents.values():
                p.stdin.close()
                require(p.wait(timeout=4) == 0, "listener exit")
            reopens = ask("open")
            final = ask("status")
            wait(now() + 1150)
        finally:
            stop.set()
            sampler.join()
            for t in threads:
                t.join()
        ask("quit")
        shop.ask("closed", op="stop")
        if faults:
            raise faults[0]
        require(not shop.errors, "transfer failure")
        rows = {}
        for m, p in agents.items():
            for e in arrivals[m]:
                e["action"] = p.stdout.readline().strip()
                if e["action"] == "quote":
                    require(p.stdout.readline() == "ready\n", "unexpected response")
                    e["trace"] = json.loads(p.stdout.readline())
            require(not p.stdout.read(), "extra response")
            rows[m] = {
                "version": opened[m]["version"],
                "arm": armed[m]["at"] - epoch,
                "closed": exits[m] - epoch,
                "checks": checks[m],
                "arrivals": arrivals[m],
                "open": reopens[m]["opened"] - epoch,
                "status": final[m]["status"],
                "inspect": final[m]["at"] - epoch,
                "frames": frames[m],
            }
        print(
            label,
            [w["start"] for w in windows],
            [(k, len(v["checks"]), v["status"]) for k, v in rows.items()],
            flush=True,
        )
        return {"case": label, "windows": windows, "rows": rows}


def main(reverse):
    dest = (
        ROOT
        / "results"
        / ("closed-recovery-repeat.json" if reverse else "closed-recovery.json")
    )
    require(not dest.exists(), "existing trial")
    with closed_signal.fixture() as f:
        shop = Current(f)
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
                run(shop, origin, label, reverse)
                for label in (CASES[::-1] if reverse else CASES)
            ]
        result = {
            "reverse": reverse,
            "rows": rows,
            "quotes": shop.count[0] - 1,
            "orders": shop.ask("orders")["count"],
            "versions": shop.ask("versions"),
        }
        require(not result["orders"], "unexpected orders")
    with dest.open("xb") as fp:
        fp.write(lab.canonical(result))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    arg = parser.add_mutually_exclusive_group(required=True)
    arg.add_argument("--measure", action="store_true")
    arg.add_argument("--repeat", action="store_true")
    main(parser.parse_args().repeat)
