"""Controlled OpenClaw MCP host, sealed external network, disposable shops and displays."""

import json
import subprocess
import sys
import tempfile
from pathlib import Path

from . import catch_renew_floor_capture as cart
from .catch_renew_dispatch import ROOT, compact, need, sha


def agent():
    code = (ROOT / "optional/catch_renew_outbid.cjs").read_text()
    marker = "const result = api.choose("
    need(code.count(marker) == 1)
    return code.replace(
        marker,
        """const strategy=policy.startsWith("try-")?require("/lab/tools/offerwatch_renew_outbid_choice.js"):api;
    const result = strategy.choose(""",
    )


def worker_file():
    src = (ROOT / "optional/catch_renew_dispatch.cjs").read_text()
    start = src.index("    async function observe(at)")
    end = src.index("    queues[i] = Promise.resolve()", start)
    return (
        src[:start]
        + """    const observe = require("/lab/pick.cjs")({
      i,format,policy,file,read,write,path,log,price,bill,get,core,assert,sha,bus,daemon,execute
    });
"""
        + src[end:]
    )


def sources():
    names = [
        x
        for x in cart.FILES
        if x.startswith("optional/") and "floor" not in x and "dispatch" not in x
    ]
    names += [
        "optional/catch_renew_outbid" + suffix
        for suffix in (".php", ".cjs", "_live.py", "_run.py")
    ]
    names += [
        "research/catch-renew-outbid-plan.ko.md",
        "research/catch-renew-outbid-choice-plan.ko.md",
        "optional/catch_renew_outbid_choice_live.py",
        "optional/catch_renew_outbid_choice_run.py",
        "tools/offerwatch_renew_outbid_choice.js",
        "optional/catch_renew_dispatch.cjs",
        "optional/catch_renew_roundtrip_live.py",
        "optional/catch_renew_floor_capture.py",
        "optional/catch_finish_host.py",
        "tools/offerwatch_renew_dispatch.js",
        "tools/offerwatch_renew_outbid.js",
        "tools/offerwatch_renew_outbid.php",
        "optional/catch_renew_rival_live.py",
    ]
    return {x: sha((ROOT / x).read_bytes()) for x in names} | {
        "worker": sha(worker_file().encode()),
        "pick": sha(agent().encode()),
    }


def path(mode):
    need(mode == "choice")
    return ROOT / f"results/measured/catch-renew-outbid-{mode}.json"


def run(mode):
    from . import catch_finish_host as host

    before = sources()
    if mode != "probe":
        need(not path(mode).exists())
    with tempfile.TemporaryDirectory() as tmp:
        worker = Path(tmp) / "worker.cjs"
        worker.write_text(worker_file())
        pick = Path(tmp) / "pick.cjs"
        pick.write_text(agent())
        args = host.sandbox(ROOT / "tools/offerwatch_renew_dispatch.js")[:-3]
        args[args.index(host.WORKER)] = worker
        args[args.index("/lab/finish.pyz")] = "/lab/client.js"
        args[args.index("--chdir") + 1] = "/lab"
        for src, dst in [
            (ROOT / d, "/lab/" + d)
            for d in ("optional", "tools", "artifacts/native-tools", "artifacts/woo")
        ] + [(Path("/etc"), "/etc")]:
            need(src.resolve(strict=True) == src)
            args += ["--ro-bind", src, dst]
        args += [
            "--ro-bind",
            pick,
            "/lab/pick.cjs",
            "--dir",
            "/tmp/.X11-unix",
            "--tmpfs",
            "/usr/share/glvnd/egl_vendor.d",
            "--ro-bind",
            "/usr/share/glvnd/egl_vendor.d/50_mesa.json",
            "/usr/share/glvnd/egl_vendor.d/50_mesa.json",
            "--setenv",
            "PYTHONPATH",
            "/lab",
            "--",
            "/usr/bin/python3",
            "-B",
            "-m",
            "optional.catch_renew_outbid_choice_live",
            mode,
        ]
        data = json.loads(
            subprocess.check_output(args, env={}, stdin=subprocess.DEVNULL, timeout=400)
        )
    need(before == sources())
    if mode == "probe":
        print(data["environment"], [x["end"] for x in data["shops"]])
        print(data["events"][0]["reports"][3], data["sessions"][3]["activity"][:6])
        return
    with path(mode).open("x") as out:
        out.write(compact({"mode": mode, "sources": before, "data": data}))
    print(mode, sha(path(mode).read_bytes()), flush=True)


if __name__ == "__main__":
    run(*sys.argv[1:])
