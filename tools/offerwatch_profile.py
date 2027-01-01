"""Build or verify the offline OfferWatch 0.2 release from a fixed source list."""

import argparse
import json
from hashlib import sha256
from io import BytesIO
from pathlib import Path
from tempfile import NamedTemporaryFile
from zipfile import ZIP_STORED, ZipFile, ZipInfo

DOCS = Path(__file__).resolve().parents[1] / "docs"
VERSION = "0.2"
DIRECTORY = f"spec/{VERSION}"
RELEASE = f"{VERSION}.0"
NAME = f"OfferWatch-{RELEASE}"
ARCHIVE = f"downloads/{NAME}.zip"
DISCOVERY = "offerwatch.json"
IDENTITY = {
    "profile": f"pao-offer-watch/{VERSION}",
    "release": RELEASE,
    "status": "proposed",
    "license": "Apache-2.0",
}

# Never crawl the workspace for package members. Only the versioned material
# below is part of the license grant, and byte comparisons require stable paths.
SOURCES = {
    "license": "LICENSE",
    "readme": "README.md",
    "specification": "PROFILE.md",
    "python": "offerwatch.py",
    "javascript": "offerwatch.js",
    "hint_schema": "hint.schema.json",
    "quote_schema": "quote.schema.json",
    "openapi": "openapi.json",
    "example": "example.json",
    "cases": "cases.json",
    "comparator": "check_suite.py",
    "guide": "index.html",
    "controller": "guide.js",
    "stylesheet": "guide.css",
}
RESOURCES = SOURCES | {
    "hint": "hint.json",
    "quote": "quote.json",
    "fixtures": "fixtures.js",
}
MEMBERS = sorted([*RESOURCES.values(), "manifest.json"])
PAGES = (DISCOVERY, ARCHIVE, *(f"{DIRECTORY}/{name}" for name in MEMBERS))


def _path(root, relative):
    path = root / relative
    if path.resolve() != path.absolute():
        raise ValueError(f"Indirect path: {relative}")
    return path


def _json(record):
    return (json.dumps(record, indent=2, allow_nan=False) + "\n").encode()


def _unique(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError("Duplicate field in a profile fixture")
    return obj


def _resource(name, data):
    media = {
        ".css": "text/css",
        ".html": "text/html",
        ".js": "text/javascript",
        ".json": "application/json",
        ".md": "text/markdown",
        ".py": "text/x-python",
        ".zip": "application/zip",
    }.get(Path(name).suffix, "text/plain")
    if name.endswith(".schema.json"):
        media = "application/schema+json"
    return {
        "href": name,
        "media_type": media,
        "sha256": sha256(data).hexdigest(),
        "bytes": len(data),
    }


def _bundle(files):
    buf = BytesIO()
    with ZipFile(buf, "w", compression=ZIP_STORED) as archive:
        for name in MEMBERS:
            info = ZipInfo(f"{NAME}/{name}", date_time=(1980, 1, 1, 0, 0, 0))
            info.create_system = 3
            info.external_attr = 0o100644 << 16
            archive.writestr(info, files[name])
    return buf.getvalue()


def build(root=DOCS):
    """Compute six generated files in memory, without reading earlier output."""
    folder = root / DIRECTORY
    files = {name: _path(folder, name).read_bytes() for name in SOURCES.values()}
    if not all(files.values()):
        raise ValueError("Empty source in the OfferWatch profile")
    example = json.loads(files["example.json"], object_pairs_hook=_unique)
    cases = json.loads(files["cases.json"], object_pairs_hook=_unique)
    if (
        not cases
        or cases[0]["id"] != "eligible"
        or _json(cases[0]["packet"]) != _json(example)
        or len({case["id"] for case in cases}) != len(cases)
    ):
        raise ValueError("Check example and case IDs")
    # Re-encode strictly as JSON, escaping '<' for safe use as a script.
    inline = json.dumps(cases, separators=(",", ":"), allow_nan=False).replace(
        "<", r"\u003c"
    )
    generated = {
        "hint.json": _json(example["hint"]),
        "quote.json": _json(example["quote"]),
        "fixtures.js": f"window.OfferWatchCases = {inline};\n".encode(),
    }
    files.update(generated)
    generated["manifest.json"] = _json(
        IDENTITY
        | {
            "case_count": len(cases),
            "resources": {
                key: _resource(name, files[name]) for key, name in RESOURCES.items()
            },
        }
    )
    kit = _bundle(files | generated)
    entry = f"{DIRECTORY}/index.html"
    discovery = _json(
        IDENTITY
        | {
            "manifest": f"{DIRECTORY}/manifest.json",
            "merchant": entry + "#merchant",
            "agent": entry + "#agent",
            "check": entry + "#check",
            "package": _resource(ARCHIVE, kit),
        }
    )
    return {
        **{f"{DIRECTORY}/{name}": data for name, data in generated.items()},
        ARCHIVE: kit,
        DISCOVERY: discovery,
    }


def verify(root=DOCS):
    for name, expected in build(root).items():
        if _path(root, name).read_bytes() != expected:
            raise ValueError(
                f"Profile drift in {name}. Review inputs and rerun with --write."
            )


def write(root=DOCS):
    data = build(root)
    targets = {_path(root, name): content for name, content in data.items()}
    for path, content in targets.items():
        if path.is_file() and path.read_bytes() == content:
            continue
        path.parent.mkdir(parents=True, exist_ok=True)
        # Replace a complete file. The discovery record is written last.
        with NamedTemporaryFile(dir=path.parent, delete=False) as stream:
            staged = Path(stream.name)
            try:
                stream.write(content)
                stream.close()
                staged.chmod(0o644)
                staged.replace(path)
            finally:
                staged.unlink(missing_ok=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--write", action="store_true", help="refresh generated files")
    args = parser.parse_args()
    try:
        if args.write:
            write()
        verify()
    except (OSError, ValueError, IndexError, KeyError, TypeError) as exc:
        parser.exit(1, f"OfferWatch profile check failed: {exc}\n")
    print(f"Verified {NAME} with {len(MEMBERS)} files and {DISCOVERY}")


if __name__ == "__main__":
    main()
