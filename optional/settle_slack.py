"""Timed device-only and combined trials using the released executable."""

import tempfile
import time
from pathlib import Path

from tools import settle_slack as owner

from . import settle_live as live

ROOT = live.ROOT
OUT = ROOT / "results/settle-slack.json"
PLAN = ROOT / "research/settle-slack-plan.ko.md"
MODES = ("plain", "slack", "combined")


def scenario(name, width):
    if name == "waive":
        return live.A, live.NONE, width - 470, width - 190
    if name == "early":
        return live.NONE, live.A, width - 130, width - 290
    live.require(name == "lost")
    return live.NONE, live.A, width - 470, 0


def run():
    code = live.settle_kit.package()
    live.require(code == live.settle_kit.ZIP.read_bytes())
    report = {
        "launcher": live.digest(code),
        "sources": {
            str(p.resolve().relative_to(ROOT)): live.digest(p.read_bytes())
            for p in [PLAN, Path(__file__), Path(live.__file__), Path(owner.__file__)]
        },
        "batches": [],
    }
    progress = ROOT / "artifacts/settle-slack-progress.json"
    print(report, flush=True)
    with (
        tempfile.TemporaryDirectory(dir="/tmp") as tmp,
        live.store(code) as (cart, change, assign, endpoint, configure, update, traces),
        live.f.s.relay(endpoint) as (link, audit),
        live.f.desktop() as screen,
    ):
        root = Path(tmp)
        (root / "watch.zip").write_bytes(code)
        report["calibration"] = {v: k for k, v in screen.templates.items()}
        change([[i, None, None, None] for i in (10, 11, 12)])
        epoch = int(time.time())
        policy = live.f.s.field.lab.grant(epoch * 1000, "plain")
        policy.update(times=[epoch + 10], until=epoch + 244, lead=7)
        queue = []
        for width in (750, 1100, 1500):
            for i, name in enumerate(("waive", "early", "lost")):
                shift = (i + (750, 1100, 1500).index(width)) % 3
                for mode in MODES[shift:] + MODES[:shift]:
                    home = root / (str(width) + name + mode)
                    live.h.begin(home, policy, "address")
                    queue.append((home, width, name, mode))
        live.wait((epoch + 7) * 1000)
        sale = int(time.time())
        live.require(sale <= epoch + 9)
        edits = change([[i, sale, epoch + 241, 97500] for i in (10, 11, 12)])
        batch = {"epoch": epoch, "edits": edits, "rows": []}
        report["batches"].append(batch)
        live.wait((epoch + 10) * 1000)
        for home, width, name, mode in queue:
            reader = "guard" if mode == "combined" else "plain"
            row = live.trial(
                root,
                home,
                str(width) + name,
                reader,
                link,
                audit,
                screen,
                assign,
                cart,
                policy,
                configure,
                update,
                traces,
                width=width,
                scenario=scenario(name, width),
                gate_factory=owner.Slack if mode != "plain" else None,
            )
            row["policy"] = mode
            batch["rows"].append(row)
            print(
                row["case"],
                mode,
                row["result"]["state"],
                row["frames"]["states"],
                flush=True,
            )
            progress.write_bytes(live.c.compact(report))
        live.require(live.now() < (epoch + 233) * 1000)
    return report


if __name__ == "__main__":
    raw = live.c.compact(run())
    live.require(
        all(x not in raw for x in (b"Cart-Token", b"X-OfferWatch-", b'"04524"'))
    )
    OUT.write_bytes(raw + b"\n")
