"""Start a lab from local, read-only installations. No external interfaces or home."""

import json
import subprocess
import sys
from pathlib import Path

from . import catch_finish_host as original

ROOT = Path(__file__).resolve().parents[1]


def run(mode):
    if mode not in ("smoke", "measure"):
        raise ValueError(mode)
    args = original.sandbox(ROOT / "tools/offerwatch_renew_roundtrip.js")[:-3]
    args[args.index(original.WORKER)] = ROOT / "optional/catch_renew_roundtrip.cjs"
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
        "optional.catch_renew_roundtrip_live",
        mode,
    ]
    return json.loads(
        subprocess.check_output(args, env={}, stdin=subprocess.DEVNULL, timeout=360)
    )


if __name__ == "__main__":
    print(
        json.dumps(
            run(sys.argv[1]), separators=(",", ":"), ensure_ascii=False
        )
    )
