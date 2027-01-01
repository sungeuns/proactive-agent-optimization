"""Isolated shipping threshold experiment, never overwrite an existing run."""

import json
import subprocess
import sys
import tempfile
from pathlib import Path

from . import catch_renew_outbid_choice_run as original
from .catch_renew_dispatch import ROOT, compact, need, sha

worker_file = original.worker_file


def agent():
    code = (ROOT / "optional/catch_renew_outbid.cjs").read_text()
    a = code.index("    const result = api.choose(")
    b = code.index("    const index = result.pick;", a)
    return (
        code[:a]
        + """
    const api2 = require("/lab/tools/offerwatch_renew_twins.js");
    const unit=offers.map(x=>x.unit);
    const meta=JSON.parse(terms.text);
    r.cache=sha(JSON.stringify(local.tables));
    const result=policy==="one"||policy==="rules"
      ? api2.reuse(local.open,unit,local.tables,meta.keys,format,policy,sha)
      : api2.decide(local.open,unit,policy==="free"?meta.free.map(x=>x?0:null):offers.map(x=>x.shipping),policy);
"""
        + code[b:]
    )


def sources():
    paths = ["optional/catch_renew_twins" + s for s in (".php", "_run.py", "_live.py")]
    paths += [
        "research/catch-renew-twins-plan.ko.md",
        "tools/offerwatch_renew_twins.js",
    ]
    return (
        original.sources()
        | {p: sha((ROOT / p).read_bytes()) for p in paths}
        | {"pick": sha(agent().encode())}
    )


def path(mode):
    need(mode in ("first", "repeat"))
    return ROOT / f"results/measured/catch-renew-twins-{mode}.json"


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
            "optional.catch_renew_twins_live",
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
