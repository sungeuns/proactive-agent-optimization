"""Preserve the actual web_fetch message envelopes for an integration smoke test."""

import json
import tempfile
from pathlib import Path
from unittest.mock import patch

from . import catch_renew_firstplan_field_live as lab

PLAN = lab.ROOT / "research/catch-renew-firstplan-field-bridge.ko.md"
PACKAGE = lab.package


def examples():
    series = [f["public"] for f in lab.stores()[0]["frames"]]
    for fmt in lab.FORMATS:
        for mode in lab.MODES:
            addr = f"/{fmt}/{mode}"
            for frame, lane in ((0, "same"), (2, "same"), (2, "clock")):
                doc = lab.schedule(0, series, frame, "amend")
                yield doc, lab.prep(addr, doc, fmt, mode, 1536, lane)
            doc = lab.lengthy(32)
            yield doc, lab.prep(addr + "/long", doc, fmt, mode, 1536, "same")


def signature():
    files = [PLAN, lab.WORKER, Path(__file__), Path(lab.__file__)]
    return {
        str(p.resolve().relative_to(lab.ROOT)): lab.sha(p.read_bytes()) for p in files
    }


def measure():
    lab.WORK.mkdir(exist_ok=True, parents=True)
    sig = signature()
    with tempfile.TemporaryDirectory(dir=lab.WORK) as temp:
        root = Path(temp).resolve()
        source = lab.WORKER.read_text()
        marker = "out.push(item);"
        lab.need(source.count(marker) == 1)
        worker = root / "bridge.cjs"
        worker.write_text(
            source.replace(marker, "out.push({message:msg,path,gets:current.hits});")
        )
        (root / "inputs.json").write_text(json.dumps([r for _, r in examples()]))
        with (
            patch.object(PACKAGE, "WORKER", worker),
            patch.object(PACKAGE, "SKILL", root),
            patch.object(PACKAGE, "FILES", ("inputs.json",)),
        ):
            result = PACKAGE.measure()
    lab.need(sig == signature())
    result.pop("texts")
    for row in result["out"]:
        message = row["message"]
        if message["truncated"]:
            spill = message["spill"]
            path = spill["path"]
            lab.need(path.startswith("/tmp/") and message["text"].count(path) == 1)
            spill["path"] = "OMITTED"
            message["text"] = message["text"].replace(path, spill["path"])
    buf = (
        json.dumps({"sources": sig, **result}, ensure_ascii=False, indent=2) + "\n"
    ).encode()
    target = lab.WORK / (lab.sha(buf) + ".json")
    with target.open("xb") as f:
        f.write(buf)
    print(target.relative_to(lab.ROOT))


if __name__ == "__main__":
    measure()
