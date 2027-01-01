"""Offline inbox, anonymized store fixtures and original timing summary."""

import argparse
import zipfile
from collections import Counter
from io import BytesIO

from tools import lantern_latch_audit as audit
from tools import lantern_latch_snapshot as snapshot
from tools.bookmark_kit import ROOT, archive, read

from . import lantern_latch_found as found
from . import lantern_latch_loss as loss
from . import lantern_latch_recall as recall
from . import lantern_latch_reconnect as reconnect
from . import lantern_latch_trial as trial
from . import lantern_latch_wire as wire
from .lantern_latch_run import merchant, seller

NAME = "OfferWatch-Latch"
HTML = ROOT / "artifacts" / (NAME + ".ko.html")
ZIP = ROOT / "artifacts" / (NAME + ".zip")
WEB = "docs/lantern-latch.ko.html"
GUIDE = "pilot/lantern-latch.ko.md"


def example(doc):
    first = doc["rows"][0]
    data = {
        "initial": seller.head(first["edits"][0]["full"][1][0]),
        "registered": first["init"][0],
        "cases": [],
    }
    for row in doc["rows"]:
        edits = row["edits"]
        packets = [s["full"][1][0] for s in edits]
        now = row["host"][0]
        record = {
            "label": row["case"],
            "arrival": row["accept"][0],
            "notice": edits[1]["notice"][1],
            "now": now,
            "decision": {
                "head": seller.head(packets[-1]),
                "proof": row["issued"][1],
                "take_once": True,
            },
        }
        if row["case"] in ("return", "new_sale"):
            # This independent new episode was not shown on the four desktops.
            # Recheck just its relevant sample in the final verified public carts.
            msg, _, samples = merchant.prepare(packets[-2:], now)
            proofs = [r for r in row["checks"][1] if r["sample"] in samples.values()]
            current = merchant.authorize(packets[-2:], proofs, now)
            record["new_notice"] = msg
            record["new_decision"] = record["decision"] | {"proof": current}
        data["cases"].append(record)
    return data


def histories(doc, log):
    # Reset between lab scenarios. An independent test is not a later price.
    sums = {k: Counter() for k in ("before_expiry", "without_clock")}
    counts = Counter()
    for row in doc["rows"]:
        report = audit.screen(step["full"][1][0] for step in row["edits"])
        for key, aggregate in sums.items():
            aggregate.update(report.pop(key))
        counts.update(report)
    return {"route": audit.audit(BytesIO(log)), "separate_cases": dict(counts) | sums}


def build():
    doc = trial.load()
    log = trial.original.archive(trial.original.load("repeat")["record"])
    public = snapshot.publish(BytesIO(log))
    watch = {
        "series": "ShopTrial",
        "item": 10,
        "sku": "LOC01",
        "seq": 1,
        "expected": 25,
        "code": "63122",
        "cap": 101000,
    }
    trial.exact(
        snapshot.inspect(public, watch),
        {"result": "recheck", "origin": 11, "may_display": False},
    )
    inside = next(case for case in doc["rows"] if case["case"] == "inside")
    _, events = wire.program(inside, "short")
    evidence = {
        "missed_entry": found.verify(found.read()),
        "reconnect": reconnect.verify(reconnect.read()),
        "original": trial.verify(doc),
        "method": recall.verify(recall.load(False), False),
        "map": recall.verify(recall.load(True), True),
        "repeat": loss.evaluate(loss.read()),
        "audit": histories(doc, log),
    }
    web = read(WEB)
    files = {
        WEB: web,
        "tools/__init__.py": b"",
        "START.ko.md": read(GUIDE).replace(b"](../", b"]("),
        "example.json": trial.canonical(example(doc)),
        "lab.json": trial.canonical(evidence),
        "route.jsonl": log,
        "watch.json": trial.canonical(watch),
        "public.json": snapshot.f.encode(public),
        "public.html": snapshot.resume.page(public),
        "inside.json": events["/peaks"][-1],
        "inside.html": events["/html"][-1],
    }
    for name in (
        "flash",
        "latch",
        "latch_cancel",
        "latch_board",
        "latch_recover",
        "latch_resume",
        "latch_snapshot",
        "latch_continue",
        "latch_demo",
        "latch_audit",
        "sprint",
        "route",
        "tap",
        "peak",
        "bell",
        "tag_local",
    ):
        path = "tools/lantern_" + name + ".py"
        files[path] = read(path)
    # Keep the original unpacked paths. Python also looks for a root entry point
    # when handed the ZIP directly, even when the archive has been renamed.
    bundle = BytesIO(archive(files, NAME))
    with zipfile.ZipFile(bundle, "a") as package:
        entry = zipfile.ZipInfo("__main__.py")
        entry.create_system = 3
        entry.external_attr = 0o100644 << 16
        package.writestr(
            entry,
            read("tools/lantern_latch_entry.py"),
            compress_type=zipfile.ZIP_DEFLATED,
        )
    return web, bundle.getvalue()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--write", action="store_true")
    mode.add_argument("--check", action="store_true")
    args = parser.parse_args()
    for p, content in zip((HTML, ZIP), build(), strict=True):
        if args.write:
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_bytes(content)
        if args.check and p.read_bytes() != content:
            raise SystemExit("Regenerate " + p.name)
        print(p.name, len(content), "bytes")
