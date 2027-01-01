"""Run isolated OpenClaw sessions with four private outboxes. No live gateway."""

import json
import subprocess
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch

from . import catch_renew_pricecast_host as old
from . import catch_renew_readycast_build as build

ROOT = old.ROOT
WORKER = Path(__file__).with_name("catch_renew_readycast_live.cjs").resolve()
PLAN = "research/catch-renew-readycast-plan.ko.md"


def apps():
    files = build.adapters()
    files["readyqueue.cjs"] = build.change(
        files["readyqueue.cjs"].decode(),
        "function request(cfg, input, signal) {",
        """function request(cfg,input,signal){
  return globalThis.observeQueue(cfg,input,signal,send);
}
function send(cfg, input, signal) {""",
    ).encode()
    files["channel.cjs"] = build.change(
        files["channel.cjs"].decode(),
        "  let dead = false,",
        "  globalThis.addWorker(child);\n  let dead = false,",
    ).encode()
    return files


def sources():
    files = [
        Path(__file__),
        Path(build.__file__),
        WORKER,
        ROOT / PLAN,
        *old.APPS.values(),
        Path(old.__file__),
        Path(old.host.__file__),
        Path(old.lab.__file__),
        ROOT / "optional/skill_openclaw.py",
    ]
    return {str(p.relative_to(ROOT)): old.lab.digest(p.read_bytes()) for p in files} | {
        k: old.lab.digest(v) for k, v in apps().items()
    }


def path(mode):
    old.need(mode in ("probe", "first", "repeat"))
    return ROOT / f"results/measured/catch-renew-readycast-{mode}.json"


def measure(mode):
    before = sources()
    with tempfile.TemporaryDirectory(dir=ROOT / "artifacts") as tmp:
        files = dict(old.APPS)
        for k, v in apps().items():
            p = Path(tmp) / k
            p.write_bytes(v)
            files[k] = p
        with patch.object(old, "WORKER", WORKER), patch.object(old, "APPS", files):
            cmd = old.sandbox()
        raw = subprocess.check_output(
            [*cmd, mode], env={}, stdin=subprocess.DEVNULL, timeout=154
        )
    trace = json.loads(raw, object_pairs_hook=old.lab.unique)
    old.exact(sources(), before)
    return {"sources": before, "trace": trace}


def capture(mode):
    dest = path(mode)
    if dest.exists():
        raise FileExistsError(dest)
    data = measure(mode)
    for run in data["trace"]["runs"] + data["trace"]["races"]:
        hits = [
            r["callback"][0] - w["received"]
            for w in run["rows"]
            for r in w["results"]
            if r["emitted"]
        ]
        print(
            mode,
            run["arm"],
            run["deadline"],
            run["memory"],
            len(hits),
            sorted(hits)[:3],
            flush=True,
        )
    if mode != "probe":
        with dest.open("xb") as f:
            f.write(old.lab.canonical(data))
        print(mode, old.lab.digest(dest.read_bytes()), flush=True)


if __name__ == "__main__":
    for mode in sys.argv[1:]:
        capture(mode)
