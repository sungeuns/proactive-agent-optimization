"""Paired Chromium vs native host + independent process. Only disposable profiles."""

import argparse
import hashlib
import json
import secrets
import select
import shutil
import subprocess
import threading
import time
from contextlib import ExitStack
from pathlib import Path

from optional import closed_worker as worker
from optional import native_display as display

from . import floor_trial as trial
from .floor_trial import ROOT, SPAN, lab, now, require, wait

PLAN = (
    "open",
    "closed",
    "return",
    "agent_restart",
    "race",
    "offline",
    "resume",
    "blocked",
    "slow",
    "costly",
    "stop",
    "cancel",
    "timeout_only",
)
SOURCE = ROOT / "examples/companion"
RESULT = ROOT / "results/closed.json"


class Shop(trial.Shop):
    def serve(self, mode, path):
        reply = super().serve(mode, path)
        if path == "quote0" and self.label == "cancel":
            if sum(r["op"] == "private" for r in self.rows) == 2:
                self.waiting.set()
            require(self.release.wait(4), "cancel experiment timed out")
        elif path == "quote0" and self.label == "slow":
            wait(self.at[0] + SPAN - 290)
        return reply


def identity(screen):
    d = Path(screen.env["HOME"])
    digest = hashlib.sha256(str(d / "ext").encode()).hexdigest()[:32]
    return "".join(chr(97 + int(n, 16)) for n in digest)


def register(screen):
    d = Path(screen.env["HOME"])
    app = identity(screen)
    caller = "chrome-extension://" + app + "/"
    shutil.copytree(SOURCE / "extension", d / "ext")
    for name in ("host.py", "owner.py"):
        shutil.copyfile(SOURCE / name, d / name)
    (d / "host.py").chmod(0o700)
    (d / "origin.txt").write_text(caller)
    manifest = {
        "name": "org.offerwatch.once",
        "description": "Private OfferWatch trial",
        "path": str(d / "host.py"),
        "type": "stdio",
        "allowed_origins": [caller],
    }
    folder = d / "profile/NativeMessagingHosts"
    folder.mkdir(parents=True)
    (folder / "org.offerwatch.once.json").write_text(json.dumps(manifest))
    return {"env": screen.env, "mode": "agent", "id": app}


def launch(stack, screen, plan):
    p = subprocess.Popen(
        ["/usr/bin/python3", "-I", "-B", ROOT / "optional/closed_worker.py"],
        env=screen.env,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        text=True,
    )

    def close():
        if p.poll() is None:
            p.terminate()
        p.wait(timeout=3)
        p.stdout.close()

    stack.callback(close)
    p.stdin.write(json.dumps(plan) + "\n")
    p.stdin.close()
    require(
        select.select([p.stdout], [], [], 4)[0] and p.stdout.readline() == "ready\n",
        "independent process startup",
    )
    return p


def templates(b, a, ask):
    display.PANEL.update(
        {
            "utc_exact": (worker.TITLE, worker.BODY),
            "utc_wrong": (worker.TITLE, worker.BODY.replace("90,000", "90,001")),
        }
    )
    a.calibrate(prefix="utc_")
    time.sleep(0.15)
    blank = b.stable()
    ask("calibrate")
    time.sleep(0.24)
    exact = b.stable(blank)
    ask("hide")
    time.sleep(0.22)
    require(b.stable(exact) == blank, "calibration")
    b.templates = {blank: "blank", exact: "exact"}


def observe(screens, epoch, stop, frames, fault):
    try:
        while not stop.is_set():
            for label, s in screens.items():
                v = s.state()
                t = now() - epoch
                count = int(s.properties.Get(display.COMMANDS, "displayedLength"))
                queued = int(s.properties.Get(display.COMMANDS, "waitingLength"))
                frames[label].append([t, v, count, queued])
            stop.wait(0.019)
    except Exception as exc:  # noqa: BLE001 - propagated after joining the sampler
        fault.append(exc)


def case(shop, origin, label, reverse):
    with ExitStack() as stack:
        shop.paths = {}
        shop.release = threading.Event()
        shop.waiting = threading.Event()
        shop.rows = []
        shop.label = label
        shop.index = -1
        shop.at = []
        require(shop.set(False) == shop.reference(False) == 105000, "initial shipping")
        b, a = [stack.enter_context(display.desktop()) for _ in range(2)]
        lanes = [
            {**trial.copy(shop, origin, b, "first"), "id": identity(b)},
            register(a),
        ]
        ask = stack.enter_context(
            trial.chrome(lanes[::-1] if reverse else lanes, companion=True)
        )
        opened = ask("init")
        templates(b, a, ask)
        token = "/" + secrets.token_hex(20)
        shop.paths[token] = ("agent", "http://companion.invalid")
        t = now() + 3100
        shop.at = [t, t + 60000]
        config = {
            "renderer": a.processes[-1].pid,
            "at": t,
            "end": t + SPAN,
            "route": token,
            "origin": shop.paths[token][1],
            "port": int(origin.rsplit(":", 1)[1]),
            "timeout_only": label == "timeout_only",
        }
        agents = [launch(stack, a, config)]
        timing = {}
        timing["arm"] = {k: r["at"] - t for k, r in ask("arm").items()}
        if label == "stop":
            timing["stop"] = {k: r["at"] - t for k, r in ask("stop").items()}
        if label not in ("open", "cancel", "slow", "costly", "stop"):
            timing["exit"] = {k: v - t for k, v in ask("close").items()}
        if label in ("agent_restart", "offline"):
            agents[0].terminate()
            agents.pop().wait(timeout=2)
            timing["halt"] = now() - t
        if label == "race":
            agents.append(launch(stack, a, config))
        free = label != "costly"
        wait(t - 1120)
        shop.due = shop.set(free)
        require(shop.reference(free) == shop.due, "pre-sale cart mismatch")
        shop.index = 0
        timing["ready"] = now() - t
        require(now() < t - 150, "setup took too long")
        screens = {"first": b, "agent": a}
        if label in ("blocked", "resume", "timeout_only"):
            for s in screens.values():
                s.pause(True)
        wait(t - 190)
        frames = {k: [] for k in screens}
        stop = threading.Event()
        fault = []
        observer = threading.Thread(
            target=observe, args=(screens, t, stop, frames, fault)
        )
        observer.start()
        try:
            if label == "cancel":
                require(shop.waiting.wait(2), "quotes not issued")
                timing["stop"] = {k: r["at"] - t for k, r in ask("stop").items()}
                timing["release"] = now() - t
                shop.release.set()
            if label == "agent_restart":
                wait(t + 330)
                agents.append(launch(stack, a, config))
            if label == "closed" and not reverse:
                wait(t + 330)
                a.capture(ROOT / "artifacts/OfferWatch-Closed.png")
            if label == "resume":
                wait(t + 650)
                for s in screens.values():
                    s.pause(False)
                timing["unpause"] = now() - t
            if label == "return":
                wait(t + 180)
                timing["relaunch"] = now() - t
                timing["open"] = {k: r["opened"] - t for k, r in ask("open").items()}
            wait(t + SPAN + 60)
            shop.index = -1
            require(shop.reference(free) == shop.due, "post-sale cart mismatch")
            if label in ("blocked", "timeout_only"):
                for s in screens.values():
                    s.pause(False)
                timing["unpause"] = now() - t
            if label == "offline":
                agents.append(launch(stack, a, config))
            if "exit" in timing and "open" not in timing:
                timing["relaunch"] = now() - t
                timing["open"] = {k: r["opened"] - t for k, r in ask("open").items()}
            after = ask("status")
            timing["inspect"] = {k: r["at"] - t for k, r in after.items()}
            time.sleep(1.03)
        finally:
            shop.release.set()
            stop.set()
            observer.join()
        if fault:
            raise fault[0]
        ask("quit")
        traces = []
        for p in agents:
            require(p.wait(timeout=5) == 0, "independent agent stopped unexpectedly")
            traces.append(json.loads(p.stdout.readline()))
        require(not shop.errors, f"local shop errors {shop.errors}")
        print(
            label,
            timing,
            shop.rows,
            traces,
            [(k, len(f), sorted({r[1] for r in f})) for k, f in frames.items()],
            flush=True,
        )
        return {
            "case": label,
            "timing": timing,
            "versions": {k: v["version"] for k, v in opened.items()},
            "due": shop.due,
            "requests": shop.rows,
            "workers": traces,
            "frames": frames,
            "final": {k: r["status"] for k, r in after.items()},
        }


def main(smoke, reverse):
    result = RESULT if not reverse else RESULT.with_name("closed-repeat.json")
    require(smoke or not result.exists(), "recording already exists")
    with lab.fixture(quote_lab=True) as fixture:
        shop = Shop(fixture)
        shop.set(False)
        warm = trial.Guest(shop.port, shop.key, shop.pid, shop.metrics, shop.count)
        require(warm.preview("quote", "KR", "save10")["total"] == 105000, "warm-up")
        with trial.site(shop) as origin:
            plan = ("open", "closed") if smoke else PLAN
            rows = [
                case(shop, origin, label, reverse)
                for label in (plan[::-1] if reverse else plan)
            ]
        data = {
            "rows": rows,
            "versions": shop.ask("versions"),
            "orders": shop.ask("orders")["count"],
            "quotes": shop.count[0] - 1,
            "reverse": reverse,
        }
        require(not data["orders"], "unexpected orders")
    if not smoke:
        with result.open("xb") as stream:
            stream.write(lab.canonical(data))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    for key in ("smoke", "measure", "repeat"):
        mode.add_argument("--" + key, action="store_true")
    options = parser.parse_args()
    main(options.smoke, options.repeat)
