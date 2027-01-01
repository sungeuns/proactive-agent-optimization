"""Repeat the minute with eight calibrated, private Linux notification desktops."""

import argparse
import json
import threading
import time
from contextlib import ExitStack

from pilot.display import grade

from .window import REPORT as WINDOW
from .window import run

REPORT = WINDOW.with_name("woo-screens.json")


def encode(series):
    states = []
    for i, (_, value) in enumerate(series):
        if not i or value != series[i - 1][1]:
            states.append([i, value])
    return {"ticks": [t for t, _ in series], "states": states}


def decode(data):
    transitions = dict(data["states"])
    samples = []
    state = None
    for i, t in enumerate(data["ticks"]):
        state = transitions.get(i, state)
        samples.append([t, state])
    if encode(samples) != data:
        raise ValueError("Invalid compressed trace")
    return samples


def inspect(data, *, start=0, end=60000, eligible=True):
    score = grade(
        samples=decode(data), start=start, end=end, eligible=eligible, max_gap=100
    )
    score["confirmed"] = (
        score["outcome"] == "hit" and score["coverage"] and not score["flags"]
    )
    return score


class Session:
    def __init__(self, stack, *, prefix="woo_"):
        from optional.native_display import desktop

        self.screens = []
        for _ in range(8):
            screen = stack.enter_context(desktop())
            screen.calibrate(prefix=prefix)
            self.screens.append(screen)
        self.stop = threading.Event()
        self.thread = None
        stack.callback(self.shutdown)

    def watch(self):
        from optional.native_trials import check_drift, ms, now, observe

        try:
            epoch, steady = now(), ms()
            while now() < self.origin - 300:
                if self.stop.wait(0.03):
                    return
            while now() < self.origin + self.coverage_ms + 400:
                observe(self.screens, self.traces, self.origin)
                if self.stop.wait(0.023):
                    return
            check_drift(epoch, steady)
        except Exception as exc:  # noqa: BLE001 - re-raise in the parent after join
            self.error = exc

    def start(self, start, keys, *, coverage_ms=60000):
        self.origin = start * 1000
        self.coverage_ms = coverage_ms
        self.keys = keys
        self.error = None
        self.traces = [[] for _ in self.screens]
        self.sent = dict.fromkeys(keys)
        self.thread = threading.Thread(target=self.watch)
        self.thread.start()

    def show(self, inbox):
        for screen, key in zip(self.screens, self.keys, strict=True):
            row = inbox["cases"][key]
            if row["received"] is None:
                continue
            if (
                row["decision"] != "recorded"
                or row["guess"] != 90000
                or inbox["verified_total"] != 90000
            ):
                raise RuntimeError("Unrecognized synthetic receipt")
            t = time.time_ns() // 1000000 - self.origin
            if 0 <= t < 60000:
                screen.send("woo_exact", timeout=750)
                self.sent[key] = t

    def shutdown(self):
        self.stop.set()
        if self.thread is not None:
            self.thread.join(timeout=3)

    def finish(self, **bounds):
        self.thread.join(timeout=2)
        if self.thread.is_alive():
            raise RuntimeError("Observer still running")
        if self.error is not None:
            raise self.error
        out = {}
        for key, trace in zip(self.keys, self.traces, strict=True):
            data = encode(trace)
            out[key] = {
                "requested_ms": self.sent[key],
                "samples": data,
                "score": inspect(data, **bounds),
            }
        return out


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--save", action="store_true")
    args = parser.parse_args()
    with ExitStack() as stack:
        report = run(observer=Session(stack))
    print({k: v["score"]["outcome"] for k, v in report["screens"].items()})
    output = json.dumps(report, sort_keys=True, separators=(",", ":")) + "\n"
    if args.save:
        REPORT.write_text(output, encoding="utf8")
    else:
        print(output, end="")
