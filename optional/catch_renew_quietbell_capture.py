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
    "research/catch-renew-quietbell-plan.ko.md",
    "optional/catch_renew_quietbell_seller.py",
    "optional/catch_renew_quietbell_screen.py",
    "optional/catch_renew_quietbell_capture.py",
    "optional/catch_renew_quietbell_live.cjs",
    "tools/offerwatch_renew_readycast_publish.py",
]


def programs():
    files = base.apps()
    files["bell.cjs"] = (ROOT / "tools/offerwatch_renew_quietbell.cjs").read_bytes()
    files["gate.py"] = (ROOT / "tools/offerwatch_renew_quietbell_gate.py").read_bytes()
    files["prices.py"] = (ROOT / EXTRA[5]).read_bytes()
    view = change(
        (ROOT / EXTRA[0]).read_text(),
        "module.exports = { open",
        "module.exports = { boot, open",
    )
    files["visual.cjs"] = change(
        view,
        "optional.catch_renew_readycast_visual_live",
        "optional.catch_renew_quietbell_screen",
    ).encode()
    return files


def driver():
    raw = base.WORKER.read_text()
    raw = (
        raw[: raw.index("function observer(")]
        + (ROOT / EXTRA[-2]).read_text()
        + "\n"
        + raw[raw.index("async function trial(") :]
    )
    start = raw.index("    trace.runs = [];")
    end = raw.index("    return trace;", start)
    return (
        raw[:start]
        + """
    trace.templates=await view.open();
    trace.runs=[];
    for(const arm of rev(mode==="probe"?[["entry",1600,0],["periodic",1600,900]]:[["all",1600,0],["watched",1600,0],["drop",1600,0],["entry",1600,0],["periodic",1600,250],["periodic",1600,900],["periodic",250,0]])){
      trace.runs.push(await measure(devices,arm,mode==="probe"));
    }
    await view.close();
    """
        + raw[end:]
    ).encode()


def sources():
    return (
        base.sources()
        | {key: old.lab.digest(data) for key, data in programs().items()}
        | {k: old.lab.digest((ROOT / k).read_bytes()) for k in EXTRA}
        | {"visual-driver": old.lab.digest(driver())}
    )


def path(mode):
    old.need(mode in ("probe", "first", "repeat"))
    return ROOT / f"results/measured/catch-renew-quietbell-{mode}.json"


def sandbox(folder):
    work = folder / "host.cjs"
    work.write_bytes(driver())
    apps = {**old.APPS, "publish.py": ROOT / EXTRA[-1]}
    for k, v in programs().items():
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
        ROOT / EXTRA[6],
        "/lab/" + EXTRA[6],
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
            item["arm"],
            item["stats"],
            len(item["batches"]),
            [len(c["capture"]["events"]) for c in item["cases"]],
            flush=True,
        )
    if mode != "probe":
        with dest.open("xb") as f:
            f.write(old.lab.canonical({"trace": data, "sources": before}))
        print(mode, old.lab.digest(dest.read_bytes()), flush=True)


if __name__ == "__main__":
    for mode in sys.argv[1:]:
        capture(mode)
