"""Collect synthetic Store API observations in disposable, network-disabled stores."""

import json
import tempfile
from pathlib import Path
from unittest.mock import patch

from .woo import runtime

ROOT = Path(__file__).resolve().parents[1]
DEST = ROOT / "artifacts/ow-firstpage-native"
PHP = Path(__file__).with_name("catch_renew_firstpage_native.php")


def measure(folder, zone):
    src = (runtime.HERE / "bootstrap.php").read_text()
    tag = "if ($role==='discovery') {"
    if src.count(tag) != 1:
        raise RuntimeError("Unexpected lab bootstrap")
    (folder / "bootstrap.php").write_text(
        src.replace(
            tag, "if ($role==='firstpage') require __DIR__.'/native.php';\n" + tag
        )
    )
    (folder / "native.php").write_bytes(PHP.read_bytes())
    unpack = runtime.unpack

    def split(dest):
        # Keep only small files and the short private socket path on tmpfs.
        for suffix in (
            "wordpress/wp-includes",
            "wordpress/wp-admin",
            "wordpress/wp-content",
            "db",
        ):
            target = folder / suffix
            target.mkdir(parents=True)
            link = dest / suffix
            link.parent.mkdir(parents=True, exist_ok=True)
            link.symlink_to(target, target_is_directory=True)
        unpack(dest)

    with (
        patch.object(runtime, "HERE", folder),
        patch.object(runtime, "unpack", split),
        runtime.store(zone=zone) as ask,
    ):
        row = {"versions": ask("versions")}
        for op in ("seed", "before", "race", "final", "withdraw", "check"):
            row[op] = ask("firstpage", op=op, t=row.get("race", {}).get("t"))
        return row


def main():
    DEST.mkdir(parents=True, exist_ok=True)
    rows = []
    for zone in ("UTC", "Asia/Seoul", "America/New_York"):
        with tempfile.TemporaryDirectory(dir=DEST) as tmp:
            rows.append(measure(Path(tmp), zone))
        print(
            zone, {k: v[0]["total"] for k, v in rows[-1]["final"].items()}, flush=True
        )
    target = DEST / "catch-renew-firstpage-native.json"
    target.write_text(json.dumps(rows, separators=(",", ":")) + "\n")
    print(target)


if __name__ == "__main__":
    main()
