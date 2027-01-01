"""Mount the same isolated store and client with a lane-local history of successful reads."""

import json
import subprocess
import tempfile
from pathlib import Path

from . import catch_finish_host as original
from . import catch_renew_dispatch_live as live

ROOT = Path(__file__).resolve().parents[1]
ORDER = [
    "357",
    "375",
    "537",
    "slow357",
    "slow375",
    "slow537",
    "slow573",
    "slow735",
    "slow753",
    "573",
    "735",
    "753",
]
LANES = [("html", True), ("html", True), ("json", True), ("json", True)]


def worker_file():
    js = (ROOT / "optional/catch_renew_dispatch.cjs").read_text()
    patches = {
        "const result = core.choose(state, board, r.loaded, {": """const pace=require("/lab/tools/offerwatch_renew_dispatch_pace.js");
        const hist=fs.existsSync(file("pace"))?read(file("pace")):[];
        r.guard=i%2?pace.forecast(hist):0;
        const result = pace.choose(state,board,r.loaded,{""",
        'skus: ["OW-A", "OW-B", "OW-C"],\n      });': """skus:["OW-A","OW-B","OW-C"]
        },i%2?hist:[]);""",
        "r.received = Date.now();": """r.received=Date.now();
        write(file("pace"),[...hist,r.received-r.loaded].slice(-3));""",
    }
    for before, after in patches.items():
        live.need(js.count(before) == 1)
        js = js.replace(before, after)
    return js


def run():
    with tempfile.TemporaryDirectory() as tmp:
        worker = Path(tmp) / "worker.cjs"
        worker.write_text(worker_file())
        return launch(worker)


def launch(worker):
    args = original.sandbox(ROOT / "tools/offerwatch_renew_dispatch.js")[:-3]
    args[args.index(original.WORKER)] = worker
    args[args.index("/lab/finish.pyz")] = "/lab/client.js"
    args[args.index("--chdir") + 1] = "/lab"
    for src, target in (
        (ROOT / "optional", "/lab/optional"),
        (ROOT / "tools", "/lab/tools"),
        (ROOT / "artifacts/native-tools", "/lab/artifacts/native-tools"),
        (ROOT / "artifacts/woo", "/lab/artifacts/woo"),
        (Path("/etc"), "/etc"),
    ):
        if src.resolve(strict=True) != src:
            raise ValueError
        args += ["--ro-bind", src, target]
    args += [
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
        "optional.catch_renew_dispatch_pace_run",
        "pace",
    ]
    return json.loads(
        subprocess.check_output(args, env={}, stdin=subprocess.DEVNULL, timeout=360)
    )


if __name__ == "__main__":
    live.LANES = LANES
    live.CASES = {case: live.CASES[case.removeprefix("slow")] for case in ORDER}
    live.main()
