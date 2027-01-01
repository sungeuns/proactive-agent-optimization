"""Load the actual offline ZIP without overriding the store or the scheduler."""

import argparse
import io
import json
import subprocess
import time
import zipfile
from pathlib import Path

from tools import floor_kit as kit

from .native_display import COMMANDS, desktop
from .woo.floor_trial import chrome, now, require, wait


def ordinary(screen, folder):
    # No automation or remote debugging interface during this interval.
    exe = subprocess.check_output(
        ["node", "-e", "console.log(require('playwright').chromium.executablePath())"],
        text=True,
    ).strip()
    return subprocess.Popen(
        [
            exe,
            "--user-data-dir=" + str(folder.parent / "profile"),
            "--no-first-run",
            "--disable-extensions-except=" + str(folder),
            "--load-extension=" + str(folder),
            "--disable-background-networking",
            "--no-proxy-server",
            "--host-resolver-rules=MAP * ~NOTFOUND",
            "--window-position=650,210",
            "--window-size=800,590",
            "about:blank",
        ],
        cwd=folder.parent,
        env=screen.env,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
    )


def run(plain=False):
    raw = kit.ZIP.read_bytes()
    require(raw == kit.package(), "Unexpected exercise")
    with desktop() as screen:
        path = Path(screen.env["HOME"]) / "ext"
        with zipfile.ZipFile(io.BytesIO(raw)) as z:
            require(set(z.namelist()) == set(kit.FILES), "Unexpected archive")
            z.extractall(path)
        with chrome([{"env": screen.env, "mode": "typed"}]) as command:
            browser = command("init")
            time.sleep(0.5)
            blank = screen.stable()
            command("calibrate")
            target = screen.stable(blank)
            command("hide")
            require(screen.stable(target) == blank, "Calibration")
            state = command("arm")[0]["watch"]
            require(
                state["mode"] == "typed" and state["status"] == "armed", "Not armed"
            )
            require(all(command("tabs")[0]), "Popup still open")
            command("close")
            child = ordinary(screen, path) if plain else None
            try:
                if child is None:
                    command("open")
                else:
                    time.sleep(1.5)
                    require(child.poll() is None, "Chromium startup")
                a, b = state["at"]
                require(now() < a and b - a == 35000, "Wrong appointment")
                data = []
                capture = kit.ROOT / (
                    "artifacts/OfferWatch-Plain.png"
                    if plain
                    else "artifacts/OfferWatch-Notification.png"
                )
                for i, t in enumerate([a, b]):
                    wait(t - 180)
                    shown = []
                    samples = 0
                    while now() < t + 12150:
                        snap = screen.snapshot()
                        count = int(screen.properties.Get(COMMANDS, "displayedLength"))
                        require(count <= 1, "Unexpected notification count")
                        samples += 1
                        if snap == target and count:
                            shown.append(now() - t)
                            if len(shown) == 5:
                                screen.capture(capture)
                        time.sleep(0.03)
                    require(
                        shown and 0 <= shown[0] < shown[-1] < 12000 if i else not shown,
                        "Wrong exercise screen",
                    )
                    require(screen.stable() == blank, "Screen did not clear")
                    data.append([samples, len(shown), shown[:1], shown[-1:]])
                    print("display", i, data[-1], flush=True)
            finally:
                if child is not None:
                    child.terminate()
                    child.wait(timeout=12)
            if plain:
                command("open")
            state = command("inspect")[0]
            events = state["watch"]["events"]
            require(
                [e["action"] for e in events] == ["skip", "sent"]
                and events[0]["otherWorker"]
                and state["notes"] == state["alarms"] == 0,
                "Wrong receipt",
            )
            command("quit")
            return {
                "version": browser[0],
                "plain": plain,
                "observed": data,
                "reopened": True,
                "first_ms": events[0]["at"] - a,
                "second_ms": events[1]["at"] - b,
            }


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--plain", action="store_true")
    print(json.dumps(run(parser.parse_args().plain)))
