"""Build the portable pilot skill with a strict allowlist and no local state."""

import argparse
import io
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "pilot" / "offerwatch"
ZIP = ROOT / "artifacts" / "OfferWatch-Agent.zip"
FILES = ("SKILL.md", "agents/openai.yaml", "references/inputs.md", "scripts/watch.py")


def package():
    stream = io.BytesIO()
    with zipfile.ZipFile(stream, "w") as archive:
        for name in FILES:
            path = SOURCE / name
            if path.resolve() != path or not path.is_file():
                raise ValueError("Expected a regular skill file")
            data = path.read_bytes()
            info = zipfile.ZipInfo("offerwatch/" + name)
            info.create_system = 3
            info.external_attr = 0o100644 << 16
            info.compress_type = zipfile.ZIP_DEFLATED
            archive.writestr(info, data)
    return stream.getvalue()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    check = parser.parse_args().check
    data = package()
    if ZIP.resolve() != ZIP:
        raise SystemExit("Expected a local archive path.")
    if check:
        if not ZIP.is_file() or ZIP.read_bytes() != data:
            raise SystemExit("Missing or outdated agent ZIP.")
    else:
        ZIP.parent.mkdir(exist_ok=True)
        ZIP.write_bytes(data)
    print(ZIP)


if __name__ == "__main__":
    main()
