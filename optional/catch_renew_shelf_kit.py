"""Make a reproducible, local-only Manifest V3 demo for the synthetic store."""

import argparse
import hashlib
import io
import json
import zipfile
from pathlib import Path

from .catch_renew_delivery_kit import _zip

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "artifacts" / "OfferWatch-Shelf.zip"
SOURCES = {
    name: "examples/renew-shelf/" + name
    for name in (
        "manifest.json",
        "worker.js",
        "popup.html",
        "popup.js",
        "popup.css",
        "render.js",
        "seller.js",
    )
}
SOURCES.update(
    {
        "offerwatch_renew_wake.js": "tools/offerwatch_renew_wake.js",
        "시작.md": "pilot/renew-shelf.ko.md",
    }
)


def bundle():
    files = {}
    for name, src in SOURCES.items():
        path = ROOT / src
        if path.resolve() != path or not path.is_file():
            raise ValueError(src)
        files[name] = path.read_bytes()
    return _zip(files)


def check(raw):
    if raw != bundle():
        raise ValueError("Archive differs from the allow-listed sources")
    with zipfile.ZipFile(io.BytesIO(raw)) as package:
        manifest = json.loads(package.read("manifest.json"))
        if (
            package.namelist() != sorted(SOURCES)
            or package.testzip()
            or manifest["manifest_version"] != 3
            or sorted(manifest["permissions"]) != ["alarms", "notifications", "storage"]
            or not manifest.keys().isdisjoint(
                {
                    "host_permissions",
                    "optional_host_permissions",
                    "optional_permissions",
                    "content_scripts",
                    "externally_connectable",
                    "update_url",
                }
            )
            or "connect-src data:;"
            not in manifest["content_security_policy"]["extension_pages"]
            or "fetch(" in package.read("seller.js").decode()
        ):
            raise ValueError("Unexpected extension surface")
    return hashlib.sha256(raw).hexdigest()


def main():
    parser = argparse.ArgumentParser()
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--write", action="store_true")
    mode.add_argument("--verify", action="store_true")
    args = parser.parse_args()
    data = OUT.read_bytes() if args.verify else bundle()
    digest = check(data)
    if args.write:
        OUT.parent.mkdir(parents=True, exist_ok=True)
        OUT.write_bytes(data)
        check(OUT.read_bytes())
    print(OUT.name, len(data), digest)


if __name__ == "__main__":
    main()
