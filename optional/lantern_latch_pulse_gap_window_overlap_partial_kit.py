"""Build a portable missing-product replay using the browser's seller pipeline."""

import argparse
import io
import json
import subprocess
import sys
import tempfile
import zipfile
from datetime import datetime, timezone
from pathlib import Path

from tools.sale_times import unique

from . import lantern_latch_pulse_gap_window_overlap_agent as trail
from .lantern_forecast_trial import canonical, exact
from .lantern_latch_pulse_http import ROOT, digest, need

STEM = trail.STEM + "-partial"
GUIDE = ROOT / "pilot" / (STEM + ".ko.md")
KIT = ROOT / "artifacts/OfferWatch-Trail-Partial.zip"
BASE = ROOT / "tools" / STEM.replace("-", "_")
FEED = BASE.with_name("lantern_latch_pulse_gap_window_witness_feed.js")
BOOK = {"series": "Trial", "sku": "BOOK", "cap": 100000, "stop": 1700080000}
WATCHES = {"book": BOOK, "pen": BOOK | {"sku": "PEN"}, "gone": BOOK | {"sku": "PEN"}}
EXPECTED = {
    "visits": 6,
    "reviews": [["book", 1700000300], ["pen", 1700000700]],
    "missing": 2,
    "resumed": 1,
    "sent": False,
}


def sheets():
    totals = [(99, 99), (120, 120), (99, None), (99, 99), (99, 99), (99, 101), (99, 99)]
    files = []
    for i, prices in enumerate(totals):
        at = datetime.fromtimestamp(1700000100 + 100 * i, timezone.utc).strftime(
            "%Y-%m-%dT%H:%M:%SZ"
        )
        rows = ["id,price,shipping,availability,observed_at"]
        for sku, price in zip(("BOOK", "PEN"), prices, strict=True):
            if price is not None:
                rows.append(
                    f"{sku},{price * 1000 - 3000} KRW,KR:::3000 KRW,in_stock,{at}"
                )
        files.append({"name": f"{i}.csv", "text": "\n".join(rows) + "\n"})
    return files


def public(files):
    """Use adjacent pairs so the absent row also affects the next export."""
    js = """
const feed = require(process.argv[1]);
const trail = require(process.argv[2]);
const files = JSON.parse(require("node:fs").readFileSync(0, "utf8"));
const packets = files.slice(1).map((_, i) => {
    const report = feed.inspect(files.slice(i, i + 2), 1700000700);
    return [report.held.length, trail.fromReport("Trial", report)];
});
process.stdout.write(JSON.stringify(packets));
"""
    raw = subprocess.check_output(
        ["node", "-e", js, str(FEED), str(trail.PUBLISHER)],
        input=canonical(files),
        cwd=ROOT,
        timeout=10,
    )
    packets = json.loads(raw)
    exact([n for n, _ in packets], [0, 1, 1, 0, 0, 0])
    return {
        f"public/{i}.json": packet.encode("ascii")
        for i, (_, packet) in enumerate(packets, 1)
    }


def build():
    files = sheets()
    members = {
        "START.ko.md": trail.readfile(GUIDE),
        "partial.py": trail.readfile(BASE.with_suffix(".py")),
        "wait.py": trail.readfile(BASE.with_name(BASE.name + "_wait.py")),
        "demo.py": trail.readfile(BASE.with_name(BASE.name + "_demo.py")),
        "private/watches.json": canonical(WATCHES),
        **{"seller/" + f["name"]: f["text"].encode("ascii") for f in files},
        **public(files),
    }
    for local, module in (("batch", "batch"), ("watch", "watch"), ("merchant", "mcp")):
        source = trail.ENGINE.with_name(trail.ENGINE.name + f"_{module}.py")
        members[local + ".py"] = trail.readfile(source)
    data = io.BytesIO()
    with zipfile.ZipFile(data, "w") as out:
        for name, body in sorted(members.items()):
            entry = zipfile.ZipInfo(name)
            entry.create_system = 3
            entry.external_attr = 0o100600 << 16
            out.writestr(entry, body)
    return data.getvalue()


def verify(raw):
    """Check the demo and independent CLI processes against a clean private DB."""
    need(raw == build())
    with tempfile.TemporaryDirectory() as tmp, zipfile.ZipFile(io.BytesIO(raw)) as z:
        need(z.testzip() is None)
        z.extractall(tmp)
        root = Path(tmp).resolve()

        def invoke(*args, sheet=None):
            body = (root / "public" / f"{sheet}.json").read_bytes() if sheet else b""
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

        exact(invoke("demo.py"), EXPECTED)

        def cli(op, *args, sheet=None):
            return invoke("partial.py", op, "private/demo.db", *args, sheet=sheet)

        def view(status, **extra):
            return dict(
                status=status, may_display=False, scheduled=False, sent=False, **extra
            )

        opening = "1700000200"
        exact(
            cli("init", "private/watches.json", opening, opening, sheet=1),
            dict.fromkeys(WATCHES, view("started", through=int(opening))),
        )
        closed = view("withdrawn")
        exact(cli("withdraw", "gone"), {"gone": closed})
        for i in range(2, 7):
            stamp = 1700000100 + 100 * i
            clock = str(stamp)
            absent = i in (2, 3)
            actual = cli("sync", clock, clock, sheet=i)
            exact(
                actual,
                {
                    "book": view("advanced", through=stamp, pending=i == 2),
                    "pen": view(
                        "missing" if absent else "resumed" if i == 4 else "advanced",
                        through=stamp,
                        pending=i == 6,
                    ),
                    "gone": closed,
                },
            )
            quiet = {
                "book": view("empty"),
                "pen": view("missing" if absent else "empty"),
                "gone": closed,
            }
            tickets = quiet.copy()
            for tag, at in EXPECTED["reviews"]:
                if stamp == at:
                    tickets[tag] = view(
                        "review", observed=stamp, over_at=stamp - 100, total=99000
                    )
            exact(cli("take", clock, clock), tickets)
            replay = view("replay", through=stamp, pending=False)
            exact(
                cli("sync", clock, clock, sheet=i),
                {
                    "book": replay,
                    "pen": actual["pen"] if absent else replay,
                    "gone": closed,
                },
            )
            exact(cli("take", clock, clock), quiet)

        def waitlist(op, *args, sheet=None):
            return invoke("wait.py", op, "private/wait.db", *args, sheet=sheet)

        # A separate, pre-consented watch starts on a packet without PEN.
        opening = "1700000300"
        waiting = view("waiting", through=int(opening), pending=False)
        exact(
            waitlist("init", "private/watches.json", opening, opening, sheet=2),
            {
                "book": view("started", through=int(opening)),
                "pen": waiting,
                "gone": waiting,
            },
        )
        exact(waitlist("withdraw", "gone"), {"gone": closed})
        for i, status in enumerate(("waiting", "started", "advanced", "advanced"), 3):
            stamp = 1700000100 + 100 * i
            clock = str(stamp)
            exact(
                waitlist("sync", clock, clock, sheet=i),
                {
                    "book": view("advanced", through=stamp, pending=False),
                    "pen": view(status, through=stamp, pending=i == 6),
                    "gone": closed,
                },
            )
        quiet = {"book": view("empty"), "pen": view("empty"), "gone": closed}
        exact(
            waitlist("take", clock, clock),
            quiet
            | {"pen": view("review", observed=stamp, over_at=stamp - 100, total=99000)},
        )
        exact(waitlist("take", clock, clock), quiet)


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
