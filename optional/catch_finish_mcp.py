"""Exercise the public Pages resource using a locally installed TypeScript MCP client."""

import argparse
import io
import json
import shutil
import subprocess
import tempfile
from pathlib import Path
from zipfile import ZipFile, ZipInfo

from .catch_kit import ring_app
from .lantern_forecast_trial import canonical, exact
from .lantern_latch_pulse_http import ROOT, digest, need

PLAN = ROOT / "research/catch-finish-mcp-plan.ko.md"
FILE = ROOT / "results/measured/catch-finish-mcp.json"
WORKER = Path(__file__).resolve().with_suffix(".cjs")
MODULE = "tools/offerwatch_catch_finish_mcp.py"
PLAN_SHA = "bd37cf3af093d8f055e3bad17be76d24e95c095d93dc57ce16ec1b81e903b4fa"
PIN = "0a74d6a617e862095fa4e09bf6bac659e6877f8acc19818aefb2b8bb1811058d"
EXPECTED = {
    "sdk": "2.6.0",
    "protocol": "2025-11-25",
    "interfaces": ["lo"],
    "sessions": 2,
    "verified_pairs": 5,
    "reads": 11,
    "refused": 6,
    "reader_calls": 13,
    "reviews": 1,
    "waiting": 1,
    "spent": 1,
}


def seller(reader):
    files = {
        "__main__.py": b"from tools.offerwatch_catch_finish_mcp import run\nrun()\n",
        MODULE: (ROOT / MODULE).read_bytes(),
    }
    with ZipFile(io.BytesIO(reader)) as source:
        for name in source.namelist():
            if name.startswith("tools/") and "catch_ring" not in name:
                files[name] = source.read(name)
    sink = io.BytesIO()
    with ZipFile(sink, "w") as archive:
        for name, data in sorted(files.items()):
            archive.writestr(ZipInfo(name), data)
    return sink.getvalue()


def sources():
    need(digest(PLAN.read_bytes()) == PLAN_SHA)
    code = Path(__file__).read_bytes()
    marker = f'PIN = "{PIN}"'.encode()
    need(code.count(marker) == 1)
    reader = ring_app()
    return {
        "plan": PLAN_SHA,
        "script": digest(code.replace(marker, b"PIN = " + bytes([34, 34]))),
        "worker": digest(WORKER.read_bytes()),
        "reader": digest(reader),
        "seller": digest(seller(reader)),
    }


def sandbox(folder):
    command = [
        shutil.which("bwrap"),
        "--die-with-parent",
        "--new-session",
        "--unshare-net",
        "--unshare-pid",
        "--unshare-ipc",
        "--clearenv",
        "--proc",
        "/proc",
        "--dev",
        "/dev",
        "--tmpfs",
        "/tmp",
        "--symlink",
        "usr/lib",
        "/lib",
        "--symlink",
        "usr/lib64",
        "/lib64",
        "--symlink",
        "usr/bin",
        "/bin",
        "--dir",
        "/tmp/home",
        "--chdir",
        "/tmp",
        "--setenv",
        "HOME",
        "/tmp/home",
        "--setenv",
        "PATH",
        "/lab:/usr/bin",
        "--setenv",
        "LANG",
        "C.UTF-8",
    ]
    for source, target in (
        (Path("/usr"), "/usr"),
        (Path(shutil.which("node")).resolve(), "/lab/node"),
        (ROOT / "artifacts/mcp/node_modules", "/lab/node_modules"),
        (WORKER, "/lab/worker.cjs"),
        (folder / "seller.pyz", "/lab/seller.pyz"),
        (folder / "reader.pyz", "/lab/reader.pyz"),
    ):
        need(source.resolve(strict=True) == source)
        command.extend(["--ro-bind", source, target])
    return [*command, "--", "/lab/node", "/lab/worker.cjs"]


def check(doc):
    exact(doc, {"sources": sources(), "checks": EXPECTED})
    return doc


def measure():
    sig = sources()
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp).resolve()
        reader = ring_app()
        for role, data in (("seller", seller(reader)), ("reader", reader)):
            need(digest(data) == sig[role])
            (folder / (role + ".pyz")).write_bytes(data)
        raw = subprocess.check_output(
            sandbox(folder), stdin=subprocess.DEVNULL, env={}, timeout=45
        )
    return check({"sources": sig, "checks": json.loads(raw)})


def read():
    raw = FILE.read_bytes()
    doc = json.loads(raw)
    need(digest(raw) == PIN and raw == canonical(doc))
    return check(doc)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    group = cli.add_mutually_exclusive_group()
    group.add_argument("--measure", action="store_true")
    group.add_argument("--replay", action="store_true")
    args = cli.parse_args()
    if args.measure:
        doc = measure()
        with FILE.open("xb") as output:
            output.write(canonical(doc))
        print(digest(FILE.read_bytes()))
    else:
        doc = read()
        if args.replay:
            exact(doc, measure())
    print(json.dumps(doc["checks"], sort_keys=True))
