"""Change only the local transport between the saved product and the agent."""

import sys
import threading
from concurrent.futures import ThreadPoolExecutor
from contextlib import nullcontext
from unittest.mock import patch

from tools import offerwatch_renew_reprice as link
from tools.shift_watch import Watch

from . import catch_renew_intraday_live as live
from . import catch_renew_intraday_recovery_cases as trial

NS, MS = live.NS, live.MS
need = live.need
agent = live.agent
base_run = live.run


def listen(record, path, stop):
    period = trial.PERIODS[record["method"]]
    box = path.parent
    ctx = Watch(box) if period == 0 else nullcontext()
    with ctx as watcher:
        if watcher:
            need(watcher.native)
            record["native"] = True
        while not stop.is_set():
            now = NS()
            try:
                raw = agent.load(path, True)
            except (OSError, ValueError):
                # The synchronized file can be atomically replaced between stat and open.
                # Discard the failed read and repeat the original validation once.
                record["reads"].append([now, NS(), 0])
                now = NS()
                raw = agent.load(path, True)
            record["reads"].append([now, NS(), len(raw)])
            if raw != agent.PENDING:
                return raw
            if watcher:
                # Periodic shutdown checks do not reopen an unchanged product file.
                while not stop.is_set():
                    ids = watcher.wait(0.05)
                    need(watcher.native and ids is not None)
                    if 1 in ids:
                        break
            else:
                stop.wait(period / 1000)
    return None


class Channel:
    listen = staticmethod(link.listen)

    def __init__(self, scene, n, rep, pool):
        self.scene, self.n, self.rep, self.pool = scene, n, rep, pool
        self.states = {}

    def update(self, path, raw):
        if path.name != "seller":
            return link.update(path, raw)
        screen = int(path.parent.name)
        folder = path.parent / "cache"
        src = folder / "1.json"
        if raw == agent.PENDING:
            link.update(path, raw)
            folder.mkdir(mode=0o700)
            link.update(src, raw)
            _, method = trial.plan.order(self.n, screen, self.rep)
            record = {"method": method, "native": False, "reads": []}
            stop = threading.Event()
            task = (
                None
                if method == "queue"
                else self.pool.submit(listen, record, src, stop)
            )
            self.states[screen] = (record, stop, task)
            return
        r, stop, task = self.states[screen]
        start = agent.decode(raw)[0][4]
        live.sleep_until((start + trial.ORIGIN.get(self.scene, 0)) * MS)
        r["save"] = NS()
        link.update(src, raw)
        r["ready"] = NS()
        limit = (start + trial.queue(self.scene)) * MS
        got = None
        if task and NS() < limit:
            try:
                got = task.result(timeout=max(0, limit - NS()) / 10**9)
            except TimeoutError:
                pass
        if got is None:
            live.sleep_until(limit)
            r["via"] = "queue"
        else:
            need(got == raw)
            r["via"] = "cache"
        r["chosen"] = NS()
        stop.set()
        link.update(path, raw)


def run(ctx, desk, pool, scene, n, rep):
    with ThreadPoolExecutor(max_workers=10) as workers:
        channel = Channel(scene, n, rep, workers)
        try:
            with patch.object(live, "link", channel):
                result = base_run(ctx, desk, pool, scene, n, rep)
        finally:
            for _, stop, _ in channel.states.values():
                stop.set()
        for r in result["lanes"]:
            rec, _, task = channel.states[r["screen"]]
            if task:
                task.result()
            r["transport"] = rec
        return result


if __name__ == "__main__":
    with trial.configure(), patch.object(live, "run", run):
        live.main(sys.argv[1])
