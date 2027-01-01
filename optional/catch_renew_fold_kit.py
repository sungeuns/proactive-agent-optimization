"""Build or byte-check the offline seller and agent correction kit."""

import argparse
import io
import zipfile
from hashlib import sha256
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "docs/downloads/OfferWatch-Fold.zip"
SOURCES = ("tools/offerwatch_renew_fold.py", "docs/downloads/offerwatch_clear.py")


def bundle():
    files = {
        "__main__.py": (
            b"from tools.offerwatch_renew_fold import main\nraise SystemExit(main())\n"
        ),
        "docs/__init__.py": b"",
        "docs/downloads/__init__.py": b"",
        "tools/__init__.py": b"",
    }
    for name in SOURCES:
        path = ROOT / name
        if path.resolve() != path or not path.is_file():
            raise ValueError(f"Missing or indirect source: {name}")
        files[name] = path.read_bytes()
    data = io.BytesIO()
    with zipfile.ZipFile(data, "w") as archive:
        for name, content in sorted(files.items()):
            info = zipfile.ZipInfo(name)
            info.create_system = 3
            info.external_attr = 0o100644 << 16
            archive.writestr(info, content, compress_type=zipfile.ZIP_STORED)
    return data.getvalue()


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--write", action="store_true")
    args = parser.parse_args()
    if OUT.resolve() != OUT or (OUT.exists() and not OUT.is_file()):
        raise SystemExit("Expected a regular local download path.")
    content = bundle()
    if args.write:
        OUT.write_bytes(content)
    if not OUT.is_file() or OUT.read_bytes() != content:
        raise SystemExit("Missing or stale Fold download. Rebuild with --write.")
    print(OUT.name, len(content), sha256(content).hexdigest())


if __name__ == "__main__":
    main()
