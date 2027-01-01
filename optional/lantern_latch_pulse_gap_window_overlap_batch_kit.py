"""Package and replay the offline multi-watch Trail demonstration."""

import argparse
import io
import json
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

from tools.sale_times import unique

from . import lantern_latch_pulse_gap_window_overlap_agent as trail
from . import lantern_latch_pulse_gap_window_overlap_shop_kit as shop
from .lantern_forecast_trial import canonical, exact
from .lantern_latch_pulse_http import ROOT, digest, need

KIT = ROOT / "artifacts/OfferWatch-Trail-Batch.zip"
STEM = trail.STEM + "-batch"
GUIDE = ROOT / "pilot" / (STEM + ".ko.md")
BASE = ROOT / "tools" / STEM.replace("-", "_")
EARLY = {"series": "Trial", "sku": "BOOK", "cap": 100000, "stop": 1700080000}
WATCHES = {
    "early": EARLY,
    "high": EARLY | {"cap": 125000},
    "gone": EARLY,
    "peer": EARLY | {"sku": "PEN"},
}


def build():
    packets = trail.public()
    files = {
        "START.ko.md": trail.readfile(GUIDE),
        "batch.py": trail.readfile(BASE.with_suffix(".py")),
        "demo.py": trail.readfile(BASE.with_name(BASE.name + "_demo.py")),
        "public/opening.json": packets["first.json"],
        "public/seen.json": packets["second.json"],
        "public/return.json": packets["latest.json"],
        "private/watches.json": canonical(WATCHES),
    }
    with zipfile.ZipFile(io.BytesIO(shop.build()[0])) as source:
        for name in (
            "challenge.json",
            "expected.json",
            "watch.py",
            "merchant.py",
            "gate.py",
        ):
            files[name] = source.read(name)
    data = io.BytesIO()
    with zipfile.ZipFile(data, "w") as out:
        for name, body in sorted(files.items()):
            entry = zipfile.ZipInfo(name)
            entry.create_system = 3
            entry.external_attr = 0o100600 << 16
            out.writestr(entry, body)
    return data.getvalue()


def verify(raw):
    """Use a fresh process per operation, and reopen the same temporary private DB."""
    with tempfile.TemporaryDirectory() as tmp, zipfile.ZipFile(io.BytesIO(raw)) as z:
        need(z.testzip() is None)
        z.extractall(tmp)
        root = Path(tmp).resolve()

        def invoke(*args, sheet=None):
            body = (root / "public" / sheet).read_bytes() if sheet else b""
            result = subprocess.run(
                [sys.executable, "-I", "-B", "-S", *args],
                input=body,
                capture_output=True,
                cwd=root,
                check=True,
                timeout=15,
            )
            need(not result.stderr)
            return json.loads(result.stdout, object_pairs_hook=unique)

        exact(
            invoke("demo.py"),
            {"cases": 12, "decisions": 24, "ready": 15, "peer": 1, "sent": False},
        )

        def command(op, *args, sheet=None):
            return invoke("batch.py", op, "private/demo.db", *args, sheet=sheet)

        def reply(status, **details):
            return {
                "status": status,
                "may_display": False,
                "scheduled": False,
                "sent": False,
                **details,
            }

        opening = "1700000200"
        exact(
            command(
                "init", "private/watches.json", opening, opening, sheet="opening.json"
            ),
            dict.fromkeys(WATCHES, reply("started", through=int(opening))),
        )
        closed = reply("withdrawn")
        exact(command("withdraw", "gone"), {"gone": closed})
        empty = dict.fromkeys(WATCHES, reply("empty")) | {"gone": closed}
        for sheet, at, above in (
            ("seen.json", 1700000300, 1700000200),
            ("return.json", 1700000500, 1700000400),
        ):
            clock = str(at)
            quiet = reply("advanced", through=at, pending=False)
            exact(
                command("sync", clock, clock, sheet=sheet),
                dict.fromkeys(WATCHES, quiet)
                | {"gone": closed, "early": quiet | {"pending": True}},
            )
            ticket = reply("review", observed=at, over_at=above, total=99000)
            if sheet == "seen.json":
                exact(command("take", clock, clock, "early"), {"early": ticket})
            else:
                exact(command("take", clock, clock), empty | {"early": ticket})
            exact(
                command("sync", clock, clock, sheet=sheet),
                dict.fromkeys(WATCHES, reply("replay", through=at, pending=False))
                | {"gone": closed},
            )
            exact(command("take", clock, clock), empty)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--build", action="store_true")
    args = parser.parse_args()
    raw = build()
    verify(raw)
    need(KIT.resolve() == KIT)
    if args.build:
        KIT.parent.mkdir(exist_ok=True)
        KIT.write_bytes(raw)
    if KIT.exists():
        need(KIT.read_bytes() == raw)
    print(KIT.name, len(raw), digest(raw))
