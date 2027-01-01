"""One address/commit handshake with a changing loopback shop and private display."""

import argparse
import hashlib
import json
import os
import select
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from tools import handoff as h
from tools.sale_times import require

from . import select_live as fixture

s, c = fixture.s, h.c
ROOT = s.kit.ROOT
REPORT = ROOT / "results/handoff-live.json"
FREE = [0, 0, 0]
FIRST = [2200, 0, 0]
ALL = [2200, 2200, 2200]
CASES = {
    "steady": (FREE, FREE),
    "waive": (FIRST, FREE),
    "raise": (FREE, FIRST),
    "block": (FREE, ALL),
    "open": (ALL, FREE),
    "after": (FREE, FIRST),
    "leave": (FREE, FREE),
    "refuse": (FREE, FREE),
}
ARMS = ("early", "start", "address", "final")


def launcher():
    raw = (ROOT / "results/measured/handoff-control.zip").read_bytes()
    require(
        hashlib.sha256(raw).hexdigest()
        == "f62575079829f290416ac5fb79c573163b45f457c49a5332c719020ccb032abe"
    )
    return raw


def trial(root, arm, case, link, audit, screen, assign, cart, home):
    prior, after = CASES[case]
    rec = {
        "initial": assign(prior),
        "before": [cart(f"cart:{i}")["total"] for i in (10, 11, 12)],
        "gates": [],
    }
    require(rec["initial"] == prior)
    audit.rows.clear()

    def change():
        rec["edit"] = [c.millis(), assign(after), c.millis()]
        require(rec["edit"][1] == after)

    def act():
        rec["began"] = start = c.millis()

        def ready():
            if "ready" in rec:
                return
            fixture.prior.wait(start + 1200)
            if case != "after":
                change()
            fixture.prior.wait(start + 2000)
            rec["ready"] = c.millis()

        if arm == "early":
            reply = fixture.invoke("tick", home, root / "early.zip", link)
        else:
            with subprocess.Popen(
                [
                    sys.executable,
                    "-I",
                    "-B",
                    "-c",
                    fixture.BOOT,
                    link[0],
                    root / "work.zip",
                    "tick",
                    home,
                ],
                env={
                    "HOME": str(root),
                    "SSL_CERT_FILE": link[1],
                    "PATH": os.defpath,
                    "LANG": "C.UTF-8",
                },
                cwd=root,
                stdout=subprocess.PIPE,
                stdin=subprocess.PIPE,
                stderr=subprocess.PIPE,
            ) as proc:
                try:
                    for _ in range(3):
                        require(select.select([proc.stdout], [], [], 20)[0])
                        raw = proc.stdout.readline(4096)
                        if not raw:
                            reply = None
                            break
                        reply = json.loads(raw)
                        phase = reply["state"]
                        if phase not in ("wait-ready", "confirm-ready"):
                            break
                        at = c.millis()
                        ready()
                        yes = not (
                            case == "leave"
                            or (case == "refuse" and phase == "confirm-ready")
                        )
                        rec["gates"].append(
                            [phase, at, reply["before"], yes, c.millis()]
                        )
                        proc.stdin.write(
                            c.compact({"ready": reply["id"] if yes else False}) + b"\n"
                        )
                        proc.stdin.flush()
                    exit_code = proc.wait(timeout=8)
                    if exit_code:
                        require(
                            exit_code == 2
                            and reply is None
                            and proc.stderr.read().startswith(b"No confirmed alert.")
                        )
                        reply = {
                            "state": "rejected",
                            "next": None,
                            "hide": [],
                            "alerts": [],
                        }
                    require(type(reply) is dict and "alerts" in reply)
                finally:
                    if proc.poll() is None:
                        proc.kill()
        rec["answered"] = c.millis()
        ready()
        if case == "after":
            change()
        rec["traffic"] = audit.rows.copy()
        return reply

    def revoke():
        rec["restart"] = fixture.invoke(
            "tick", home, root / ("early.zip" if arm == "early" else "work.zip"), link
        )
        require(
            fixture.invoke(
                "stop",
                home,
                root / ("early.zip" if arm == "early" else "work.zip"),
                link,
            )["state"]
            == "stopped"
        )
        require(json.loads((home / "watch.json").read_text()) == {"stopped": True})
        require(not audit.failed and rec["traffic"] == audit.rows)

    rec.update(fixture.observe(screen, act, revoke))
    rec["actual"] = [cart(f"cart:{i}")["total"] for i in (10, 11, 12)]
    return rec


def run(*, release=False):
    from tools import handoff_kit

    path = "handoff-release-progress.json" if release else "handoff-progress.json"
    with (
        tempfile.TemporaryDirectory(dir="/tmp") as tmp,
        s.merchant("select") as (cart, change, assign, endpoint, _),
        s.relay(endpoint) as (link, audit),
        fixture.desktop() as screen,
    ):
        root = Path(tmp)
        code = handoff_kit.package() if release else launcher()
        (root / "work.zip").write_bytes(code)
        (root / "early.zip").write_bytes(s.kit.package())
        change([[i, None, None, None] for i in (10, 11, 12)])
        epoch = int(time.time())
        policy = s.field.lab.grant(epoch * 1000, "plain")
        policy.update(times=[epoch + 11], until=epoch + 245, lead=7)
        queue = []
        for i, case in enumerate(CASES):
            order = (
                ARMS[i % 4 :] + ARMS[: i % 4]
                if case not in ("leave", "refuse")
                else ("address",)
            )
            if release:
                order = ("list", "address") if i % 2 == 0 else ("address", "list")
            for arm in order:
                home = root / (case + "-" + arm)
                queue.append((case, arm, home))
                if arm == "early":
                    fixture.invoke(
                        "begin", home, root / "early.zip", link, policy, select=True
                    )
                else:
                    h.begin(home, policy, arm)
        require(not audit.rows)
        fixture.prior.wait((epoch + 8) * 1000)
        sale = int(time.time())
        require(sale <= epoch + 10)
        edits = change([[i, sale, epoch + 242, 97500] for i in (10, 11, 12)])
        fixture.prior.wait((epoch + 11) * 1000)
        out = {
            "epoch": epoch,
            "edits": edits,
            "launcher": hashlib.sha256(code).hexdigest(),
            "calibration": {v: k for k, v in screen.templates.items()},
            "cases": {},
        }
        for case, arm, home in queue:
            row = trial(root, arm, case, link, audit, screen, assign, cart, home)
            out["cases"].setdefault(case, {})[arm] = row
            print(
                case, arm, row["result"]["state"], row["frames"]["states"], flush=True
            )
            (ROOT / "artifacts" / path).write_bytes(c.compact(out))
        return out


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--release", action="store_true")
    release = cli.parse_args().release
    report = REPORT.with_name("handoff-release.json") if release else REPORT
    raw = c.compact(run(release=release))
    require(all(x not in raw for x in (b"Cart-Token", b"X-OfferWatch-", b'"04524"')))
    report.write_bytes(raw + b"\n")
