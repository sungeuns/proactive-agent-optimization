"""Rehearse a local mapper, store, SMTP, IMAP and eight isolated desktops."""

import argparse
import hashlib
import json
import zipfile
from contextlib import ExitStack
from pathlib import Path
from tempfile import TemporaryDirectory

from optional import promo_panel as panel
from optional.inbox_lab import PIN, lab
from optional.native_trials import publish
from optional.perk_panel import PRICE, SKU
from optional.variant_panel import utc
from pao.core import require
from tools.promo_import import convert

from . import runtime
from .feed_export import PLUGIN, SHA256, VERSION
from .perk_store import lab as commerce
from .perk_trial import Monitors
from .resend_trial import trial
from .skill_trial import compact


def unpack(dest):
    runtime.unpack(dest)
    with PLUGIN.open("rb") as fp:
        require(hashlib.sha256(fp.read()).hexdigest() == SHA256)
        fp.seek(0)
        with zipfile.ZipFile(fp) as archive:
            archive.extractall(dest)


class Mapping:
    keys = panel.KEYS

    def decode(self, key, body):
        return panel.decode(key, body, self.paired)

    def mail(self, n, key, payload, v):
        return panel.message(n, key, payload, v, self.paired)

    pick = staticmethod(panel.pick)

    def __init__(self, n, paired):
        self.paired = paired
        self.follow = panel.KEYS if paired else panel.FOLLOW
        self.case = panel.CASES[n]
        self.messages = []
        self.frames = []
        self.permit = None

    def capture(self, ask, pid, result, doc, at):
        if not self.permit:
            self.permit = {
                "public_approved": True,
                "sku": SKU,
                "item": f"gla_{pid}",
                "language": "en",
                "window": {"startTime": utc(at - 10), "endTime": doc["until"]},
                "approved": {
                    f"gla_{v}": f"perk{i:02d}" for i, v in enumerate(result["ids"], 1)
                },
            }
        snapshot = ask("capture", ids=result["ids"])
        converted = convert(self.permit, snapshot, utc(at))
        require(converted == doc)
        self.frames.append({"snapshot": snapshot, "at": utc(at)})
        self.messages.append(converted)


def run(smoke, paired):
    report, step = (panel.PAIRED, panel.PSTEP) if paired else (panel.REPORT, panel.STEP)
    require(smoke or not report.exists())
    data = (
        json.loads(step.read_bytes())
        if not smoke and step.exists()
        else {"smtp": PIN, "plugin": VERSION, "sha256": SHA256, "rows": []}
    )
    rows = data["rows"]
    cases = (2, 14) if smoke else range(len(panel.CASES))
    require(
        [r["case"] for r in rows] == [list(panel.CASES[i]) for i in cases[: len(rows)]]
    )
    with ExitStack() as stack, lab(8) as box, commerce(promotions=True) as ask:
        require(data.setdefault("versions", ask("versions")) == ask("versions"))
        pid = ask(
            "seed",
            items=[{"sku": SKU, "price": PRICE}, {"sku": "OTHER", "price": 90000}],
            before_coupon=False,
        )["ids"][SKU]
        require(ask("perk", op="prepare") == {"ready": True})
        phones = Monitors(stack)
        phones.prepare(panel.lag.labels())
        offset = len(rows) % 8
        phones.screens = phones.screens[offset:] + phones.screens[:offset]
        for n in cases[len(rows) :]:
            source = Mapping(n, paired)
            with TemporaryDirectory() as folder:
                row = trial(
                    n, box, ask, pid, phones, None, Path(folder), mapping=source
                )
            phones.screens.append(phones.screens.pop(0))
            rows.append(row | {"permit": source.permit, "frames": source.frames})
            if not smoke:
                publish(step, compact(data))
            print(
                n,
                row["case"],
                row["ready"],
                [
                    (k, v["chosen"], row["screens"][k]["score"]["outcome"])
                    for k, v in row["read"].items()
                ],
                flush=True,
            )
    if not smoke:
        with report.open("xb") as out:
            out.write(compact(data) + b"\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--smoke", action="store_true")
    mode.add_argument("--measure", action="store_true")
    mode.add_argument("--pair", action="store_true")
    opts = parser.parse_args()
    run(opts.smoke, opts.pair)
