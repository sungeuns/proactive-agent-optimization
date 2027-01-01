"""Check that a Launchpad kit contains the host code measured with Compact."""

import argparse
import json
import subprocess
import tempfile
from io import BytesIO
from pathlib import Path
from zipfile import ZipFile

from . import catch_renew_launch_host as host
from . import catch_renew_launch_kit as kit


def compare(blob):
    compact = host.kit.bundle()
    host.exact(host.lab.digest(compact), host.read()["sources"]["archive"])
    with (
        ZipFile(BytesIO(compact)) as original,
        ZipFile(BytesIO(kit.bundle())) as expected,
        ZipFile(BytesIO(blob)) as launch,
    ):
        names = launch.namelist()
        host.need(sorted(names) == sorted(expected.namelist()))
        shared = {
            name
            for name in original.namelist()
            if name.startswith("tools/") and name.endswith(".py")
        }
        host.need(shared.issubset(names))
        for name in names:
            # Guide edits do not change the host. Check all executable members, including the entry point.
            if name == "README.ko.md":
                continue
            source = (original if name in shared else expected).read(name)
            host.need(
                launch.getinfo(name).file_size == len(source)
                and launch.read(name) == source
            )
        return {"launchpad": host.lab.digest(blob), "same_python_modules": len(shared)}


def replay(blob):
    report = compare(blob)
    with tempfile.TemporaryDirectory(dir=host.ROOT) as tmp:
        app = Path(tmp).resolve() / "OfferWatch-Launchpad.zip"
        app.write_bytes(blob)
        raw = subprocess.check_output(
            host.sandbox(app), env={}, stdin=subprocess.DEVNULL, timeout=60
        )
    trace = json.loads(raw, object_pairs_hook=host.lab.unique)
    host.check_host(trace, report["launchpad"])
    return {**report, "openclaw": trace["openclaw"], "summary": host.summarize([trace])}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument(
        "--replay", action="store_true", help="start one isolated session trial"
    )
    args = parser.parse_args()
    print(
        json.dumps(
            (replay if args.replay else compare)(args.archive.read_bytes()),
            sort_keys=True,
        )
    )


if __name__ == "__main__":
    main()
