"""Run the same single-letter decisions with the local 0.6B Q8 model."""

import hashlib
import json
import subprocess
import sys
import tarfile

from . import announcement_model as base

MODEL = "qwen3-0.6b"
WEIGHT = "9465e63a22add5354d9bb4b99e90117043c7124007664907259bd16d043bb031"


def isolate(calls):
    folder = base.ROOT / "artifacts/models"
    cpu = folder / "cpu"
    weight = folder / "qwen06.gguf"
    tar = folder / "llama.tar.gz"
    for file, want in [(weight, WEIGHT), (tar, base.TARBALL)]:
        if file.resolve() != file:
            raise ValueError("Use a regular model file")
        h = hashlib.sha256()
        with file.open("rb") as f:
            while chunk := f.read(1048576):
                h.update(chunk)
        if h.hexdigest() != want:
            raise ValueError("Wrong model or archive")
    with tarfile.open(tar) as archive:
        members = {m.name.partition("/")[2]: m for m in archive if not m.isdir()}
        files = {f.name: f for f in cpu.iterdir()}
        if cpu.resolve() != cpu or members.keys() != files.keys():
            raise ValueError("Unexpected CPU release")
        for name, item in members.items():
            f = files[name]
            match = (
                (f.is_symlink() and str(f.readlink()) == item.linkname)
                if item.issym()
                else (
                    item.isfile()
                    and not f.is_symlink()
                    and f.read_bytes() == archive.extractfile(item).read()
                )
            )
            if not match:
                raise ValueError("Incorrect server archive")
    cmd = [
        "bwrap",
        "--die-with-parent",
        "--unshare-net",
        "--unshare-pid",
        "--unshare-ipc",
        "--ro-bind",
        "/usr",
        "/usr",
        "--symlink",
        "usr/lib",
        "/lib",
        "--symlink",
        "usr/lib64",
        "/lib64",
        "--symlink",
        "usr/bin",
        "/bin",
        "--proc",
        "/proc",
        "--dev",
        "/dev",
        "--tmpfs",
        "/tmp",
        "--ro-bind",
        cpu,
        "/models/cpu",
        "--ro-bind",
        weight,
        "/models/qwen06.gguf",
        "--ro-bind",
        base.ROOT / "optional",
        "/lab/optional",
        "--ro-bind",
        base.ROOT / "pao",
        "/lab/pao",
        "--clearenv",
        "--setenv",
        "HOME",
        "/tmp",
        "--setenv",
        "PATH",
        "/usr/bin",
        "--setenv",
        "LANG",
        "C.UTF-8",
        "--setenv",
        "LD_LIBRARY_PATH",
        "/models/cpu",
        "--chdir",
        "/lab",
        "--",
        "/usr/bin/python3",
        "-B",
        "-m",
        "optional.lantern_small",
        "--worker",
    ]
    result = subprocess.run(
        cmd,
        input=json.dumps(calls).encode(),
        stdout=subprocess.PIPE,
        check=True,
        timeout=1200,
    )
    return json.loads(result.stdout)


def measure():
    from . import lantern_discovery as d

    calls = [q[-1] for q in d.plan(*d.corpus())]
    return {
        "model": MODEL,
        "weight": WEIGHT,
        "archive": base.TARBALL,
        "sources": d.sources()
        | {
            "optional/lantern_small.py": d.sha("optional/lantern_small.py"),
            "research/lantern-discovery-extra-plan.ko.md": d.sha(
                "research/lantern-discovery-extra-plan.ko.md"
            ),
        },
        "requests": hashlib.sha256(
            json.dumps(calls, ensure_ascii=False).encode()
        ).hexdigest(),
        **isolate(calls),
    }


if __name__ == "__main__":
    if sys.argv[1:] != ["--worker"]:
        sys.exit("Use python3 -B -m optional.lantern_discovery --small")
    base.MODEL = MODEL
    base.SERVER = base.SERVER.copy()
    for key, new in (
        ("-m", "/models/qwen06.gguf"),
        ("-a", MODEL),
        ("--port", str(base.MODELS[MODEL])),
        ("-t", "3"),
        ("-tb", "4"),
    ):
        base.SERVER[base.SERVER.index(key) + 1] = new
    print(json.dumps(base.worker(json.load(sys.stdin))))
