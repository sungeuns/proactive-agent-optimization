"""Local, reversible cold storage for the project's large public price histories."""

import argparse
import hashlib
import json
import os
import re
import stat
import subprocess
import tempfile
from contextlib import contextmanager
from pathlib import Path

BASE = Path(__file__).resolve().parents[1] / "artifacts"
VAULT = "local-archive-v1"
FOLDERS = (
    "prices-grocery",
    "clock-sample",
    "catchup-history",
    "terms-panel",
    "folio-history",
    "chime-history",
    "renew-spacing",
    "rollcall-history",
    "shift-history",
    "renew-calendar",
    "steam",
    "cross-market",
    "renew-serbia",
    "renew-chain",
)
MIN_BYTES = 1_000_000
MAX_BYTES = 512 * 1024**2
CHUNK = 1024**2


def require(ok, detail):
    if not ok:
        raise ValueError(detail)


def path_for(key):
    parent, sep, name = key.partition("/")
    require(
        sep
        and parent in FOLDERS
        and re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_-]{0,100}\.csv", name),
        "Expected an approved folder and one direct CSV filename",
    )
    return BASE / parent / name


def directory(p, create=False):
    # Validate existing parents before making or using any subdirectory.
    if p != BASE and not directory(p.parent, create):
        return False
    if create and p != BASE:
        p.mkdir(mode=0o700, exist_ok=True)
    if not p.exists() and not p.is_symlink():
        return False
    require(stat.S_ISDIR(p.lstat().st_mode), "Unexpected directory or symbolic link")
    return True


def info(p):
    s = p.lstat()
    require(
        stat.S_ISREG(s.st_mode) and s.st_nlink == 1 and s.st_uid == os.geteuid(),
        "Unsafe file",
    )
    return (
        s.st_dev,
        s.st_ino,
        s.st_size,
        s.st_mtime_ns,
        s.st_ctime_ns,
        stat.S_IMODE(s.st_mode),
    )


@contextmanager
def reading(p):
    original = info(p)
    with os.fdopen(os.open(p, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as f:
        s = os.fstat(f.fileno())
        require((s.st_dev, s.st_ino) == original[:2], "Input changed before reading")
        yield f
    require(info(p) == original, "Input changed while reading")


def syncdir(p):
    fd = os.open(p, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def stream(f, expected, output=None):
    digest = hashlib.sha256()
    total = 0
    while chunk := f.read(CHUNK):
        total += len(chunk)
        require(total <= expected, "Decoded input exceeded the recorded size")
        digest.update(chunk)
        if output is not None:
            output.write(chunk)
    require(total == expected, "Unexpected byte count")
    return digest.hexdigest()


def checksum(p, size):
    with reading(p) as f:
        return stream(f, size)


def record(metadata):
    body = json.dumps(metadata, separators=(",", ":"), sort_keys=True).encode()
    return body + b"\n" + hashlib.sha256(body).hexdigest().encode() + b"\n"


def verify(archive, key, output=None):
    require(directory(archive), "Missing archive")
    with reading(archive / "metadata") as f:
        doc = f.read(4097)
    require(len(doc) <= 4096, "Oversized manifest")
    data = json.loads(doc.partition(b"\n")[0])
    require(
        isinstance(data, dict)
        and set(data) == {"path", "size", "mtime_ns", "mode", "sha256", "zstd_sha256"}
        and record(data) == doc
        and data["path"] == key
        and type(data["size"]) is int
        and MIN_BYTES <= data["size"] <= MAX_BYTES
        and type(data["mtime_ns"]) is int
        and type(data["mode"]) is int
        and 0 <= data["mode"] <= 0o777,
        "Archive metadata mismatch",
    )
    payload = archive / "data.zst"
    size = info(payload)[2]
    require(
        size <= MAX_BYTES and checksum(payload, size) == data["zstd_sha256"],
        "Compressed digest mismatch",
    )
    with (
        reading(payload) as f,
        subprocess.Popen(
            ["zstd", "-q", "-d", "-c", "-M128MB"],
            stdin=f,
            stdout=subprocess.PIPE,
        ) as proc,
    ):
        digest = stream(proc.stdout, data["size"], output)
        require(
            proc.wait() == 0 and digest == data["sha256"],
            "Decompression or source digest mismatch",
        )
    return data


def store(p, key, archive, before):
    size, mtime, _, mode = before[2:]
    require(
        MIN_BYTES <= size <= MAX_BYTES and mode <= 0o777, "Unsupported size or mode"
    )
    metadata = {
        "path": key,
        "size": size,
        "mtime_ns": mtime,
        "mode": mode,
        "sha256": checksum(p, size),
    }
    directory(archive.parent, create=True)
    # Publish the payload and manifest as one directory. No source is removed here.
    with tempfile.TemporaryDirectory(dir=archive.parent, prefix=".staging-") as tmp:
        staged = Path(tmp)
        payload = staged / "data.zst"
        with reading(p) as src, payload.open("xb") as out:
            subprocess.run(
                ["zstd", "-q", "-3", "-T2", "-c"], stdin=src, stdout=out, check=True
            )
            os.fsync(out.fileno())
        packed = info(payload)[2]
        require(packed < size, "No space saving")
        metadata["zstd_sha256"] = checksum(payload, packed)
        with (staged / "metadata").open("xb") as f:
            f.write(record(metadata))
            f.flush()
            os.fsync(f.fileno())
        syncdir(staged)
        require(
            not archive.exists() and not archive.is_symlink(), "Archive already exists"
        )
        staged.rename(archive)
        for folder in (archive.parent, BASE / VAULT, BASE):
            syncdir(folder)


def match(p, data, before):
    require(
        (before[2], before[3], before[5])
        == (data["size"], data["mtime_ns"], data["mode"])
        and checksum(p, data["size"]) == data["sha256"]
        and before == info(p),
        "Existing file differs from archive. Preserving both.",
    )


def restore(p, key, archive):
    directory(p.parent, create=True)
    with tempfile.NamedTemporaryFile(dir=p.parent, prefix=".restore-") as f:
        data = verify(archive, key, f)
        f.flush()
        os.fchmod(f.fileno(), data["mode"])
        os.utime(f.fileno(), ns=(data["mtime_ns"], data["mtime_ns"]))
        os.fsync(f.fileno())
        temporary = Path(f.name)
        match(temporary, data, info(temporary))
        # An existing target, including a dangling link, fails atomically.
        os.link(temporary, p)
    syncdir(p.parent)
    return data


def process(key, action):
    p = path_for(key)
    archive = BASE / VAULT / (key + ".pack")
    present = directory(p.parent) and (p.exists() or p.is_symlink())
    saved = directory(archive)
    before = info(p) if present else None
    if action == "restore" and not present:
        require(saved, "No archived copy")
        return "restored", restore(p, key, archive)["size"]
    if action == "pack" and not saved:
        require(present, "No input or archive")
        store(p, key, archive, before)
    data = verify(archive, key)
    if present:
        match(p, data, before)
        if action == "pack":
            p.unlink()
            syncdir(p.parent)
            return "packed", data["size"]
    return "verified", data["size"]


def keys(action):
    parent = BASE if action == "pack" else BASE / VAULT
    for name in FOLDERS:
        folder = parent / name
        if directory(folder):
            for p in sorted(folder.glob("*.csv" if action == "pack" else "*.csv.pack")):
                if action != "pack" or info(p)[2] >= MIN_BYTES:
                    yield name + "/" + p.name.removesuffix(".pack")


def main(args=None):
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument(
        "--pack",
        action="store_true",
        help="replace verified originals with compressed archives",
    )
    modes.add_argument(
        "--restore",
        action="store_true",
        help="restore missing CSVs and retain archives",
    )
    parser.add_argument(
        "--file", action="append", help="restrict to folder/name.csv under artifacts"
    )
    opts = parser.parse_args(args)
    action = "pack" if opts.pack else "restore" if opts.restore else "verify"
    if not directory(BASE):
        if action == "verify" and not opts.file:
            print("No local archives")
            return
        parser.error("Missing artifacts folder")
    import fcntl

    fd = os.open(BASE, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        selected = opts.file or list(keys(action))
        for name in selected:
            path_for(name)
        stats = {"packed": 0, "restored": 0, "verified": 0, "raw_bytes": 0}
        for key in selected:
            status, size = process(key, action)
            stats[status] += 1
            stats["raw_bytes"] += size
        print(json.dumps(stats, sort_keys=True))
    finally:
        os.close(fd)


if __name__ == "__main__":
    main()
