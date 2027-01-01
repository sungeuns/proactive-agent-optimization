"""Connect the measured host directly to isolated native displays and a local seller."""

import json
import subprocess
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch

from . import catch_renew_readycast_capture as base
from .catch_renew_readycast_build import change

old = base.old
ROOT = base.ROOT
EXTRA = [
    "optional/catch_renew_readycast_visual.cjs",
    "optional/catch_renew_readycast_visual_live.py",
    "optional/catch_renew_readycast_visual_capture.py",
    "optional/native_display.py",
    "research/catch-renew-readycast-visual-plan.ko.md",
    "tools/offerwatch_renew_readycast_publish.py",
]


def driver():
    raw = base.WORKER.read_text()
    raw = change(
        raw,
        'const fs = require("node:fs");',
        """const fs=require("node:fs");
const view=require("/lab/visual.cjs");""",
    )
    raw = change(
        raw,
        "rec.emitted = true;",
        "rec.emitted = true; view.post(d.id,offer.total,d.sku,attempt);",
    )
    raw = change(
        raw,
        "measure(devices, arm, deadline)",
        "measure(devices, arm, deadline, hot, displays)",
    )
    raw = change(
        raw,
        "const start = stamp();",
        "const start = stamp(); const sellerWorker=await view.prices(hot);",
    )
    raw = change(
        raw, 'arm + "-" + (deadline ?? "trace")', 'arm+"-"+Number(hot)+"-"+deadline'
    )
    raw = change(
        raw,
        "const revision = i + 1;",
        "const revision=i+1; if(revision%2===0)view.arm();",
    )
    raw = change(
        raw, "const begin = stamp();", "const begin=stamp(); view.begin(begin);"
    )
    raw = change(
        raw,
        "const packet = seller(previous, current)[1];",
        "const packet = await sellerWorker.event(market,previous,current);",
    )
    raw = change(
        raw,
        "const end = stamp();\n      rows.push",
        "if(revision%2===0) displays.frames.push(await view.finish()); const end=stamp();\n      rows.push",
    )
    raw = change(
        raw,
        "return { arm, deadline, start, prepared, memory: memory(), rows };",
        "displays.sellerKiB=sellerWorker.measure();return { arm,deadline,start,prepared,memory:memory(),rows };",
    )
    raw = change(
        raw,
        "    feed.disconnect();",
        "    await sellerWorker.close(); feed.disconnect();",
    )
    start = raw.index("    trace.runs = [];")
    end = raw.index("    return trace;", start)
    return (
        raw[:start]
        + """
    trace.templates=await view.open();
    trace.runs=[];
    for(const [arm,hot] of rev(mode==="probe"?[["both",true]]:[["start",false],["start",true],["both",false],["both",true]])){
      const screens={hot,frames:[]};
      const metrics=await measure(devices,arm,1500,hot,screens);
      trace.runs.push({screens,metrics});
    }
    await view.close();
    """
        + raw[end:]
    ).encode()


def sources():
    return (
        base.sources()
        | {k: old.lab.digest((ROOT / k).read_bytes()) for k in EXTRA}
        | {"visual-driver": old.lab.digest(driver())}
    )


def path(mode):
    old.need(mode in ("probe", "first", "repeat"))
    return ROOT / f"results/measured/catch-renew-readycast-visual-{mode}.json"


def sandbox(folder):
    work = folder / "host.cjs"
    work.write_bytes(driver())
    apps = {**old.APPS, "visual.cjs": ROOT / EXTRA[0], "publish.py": ROOT / EXTRA[-1]}
    for k, v in base.apps().items():
        f = folder / k
        f.write_bytes(v)
        apps[k] = f
    with patch.object(old, "WORKER", work), patch.object(old, "APPS", apps):
        cmd = old.sandbox()
    i = cmd.index("--remount-ro")
    cmd[i:i] = [
        "--ro-bind",
        "/etc",
        "/etc",
        "--dir",
        "/tmp/.X11-unix",
        "--ro-bind",
        ROOT / "optional/native_display.py",
        "/lab/optional/native_display.py",
        "--ro-bind",
        ROOT / EXTRA[1],
        "/lab/" + EXTRA[1],
        "--ro-bind",
        ROOT / "artifacts/native-tools",
        "/lab/artifacts/native-tools",
        "--tmpfs",
        "/usr/share/glvnd/egl_vendor.d",
        "--ro-bind",
        "/usr/share/glvnd/egl_vendor.d/50_mesa.json",
        "/usr/share/glvnd/egl_vendor.d/50_mesa.json",
    ]
    return cmd


def capture(mode):
    dest = path(mode)
    if dest.exists():
        raise FileExistsError(dest)
    before = sources()
    with tempfile.TemporaryDirectory(dir=ROOT / "artifacts") as folder:
        raw = subprocess.check_output(
            [*sandbox(Path(folder)), mode],
            env={},
            stdin=subprocess.DEVNULL,
            timeout=135,
        )
    data = json.loads(raw, object_pairs_hook=old.lab.unique)
    old.exact(before, sources())
    for item in data["runs"]:
        print(
            item["metrics"]["arm"],
            item["screens"]["hot"],
            [len(f["events"]) for f in item["screens"]["frames"]],
            flush=True,
        )
    if mode != "probe":
        with dest.open("xb") as f:
            f.write(old.lab.canonical({"trace": data, "sources": before}))
        print(mode, old.lab.digest(dest.read_bytes()), flush=True)


if __name__ == "__main__":
    for mode in sys.argv[1:]:
        capture(mode)
