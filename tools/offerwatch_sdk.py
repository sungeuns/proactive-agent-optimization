"""Build pinned, dependency-free distributions from a closed list of public files."""

import argparse
import base64
import gzip
import json
import tarfile
from hashlib import sha256
from io import BytesIO
from pathlib import Path
from tempfile import NamedTemporaryFile
from zipfile import ZIP_STORED, ZipFile, ZipInfo

if __package__:
    from . import offerwatch_profile as profile
else:
    import offerwatch_profile as profile

ROOT = Path(__file__).resolve().parents[1]
VERSION = "0.2.0"
WHEEL = f"downloads/offerwatch_sdk-{VERSION}-py3-none-any.whl"
NPM = f"downloads/offerwatch-{VERSION}.tgz"
MANIFEST = "sdk.json"
SAMPLES = "sdk-examples.js"
PAGES = (WHEEL, NPM, MANIFEST, SAMPLES)
SITE = "https://sungeuns.github.io/proactive-agent-optimization/"


def _safe(base, relative):
    path = base / relative
    if path.resolve() != path.absolute():
        raise ValueError(f"Indirect SDK file: {relative}")
    return path


def _read(base, relative):
    data = _safe(base, relative).read_bytes()
    if not data:
        raise ValueError(f"Empty SDK source: {relative}")
    return data


def _wheel(files, license_text, readme):
    info = f"offerwatch_sdk-{VERSION}.dist-info"
    metadata = f"""Metadata-Version: 2.4
Name: offerwatch-sdk
Version: {VERSION}
Summary: OfferWatch 0.2 merchant messages and local agent decisions
Requires-Python: >=3.12
License-Expression: Apache-2.0
License-File: LICENSE
Description-Content-Type: text/markdown
Project-URL: Documentation, {SITE}sdk.html?lang=en

"""
    files = {f"offerwatch_sdk/{name}": data for name, data in files.items()} | {
        f"{info}/licenses/LICENSE": license_text,
        f"{info}/METADATA": metadata.encode() + readme,
        f"{info}/WHEEL": (
            b"Wheel-Version: 1.0\nGenerator: OfferWatch\n"
            b"Root-Is-Purelib: true\nTag: py3-none-any\n"
        ),
    }
    records = []
    for path, data in files.items():
        token = base64.urlsafe_b64encode(sha256(data).digest()).decode().rstrip("=")
        records.append(f"{path},sha256={token},{len(data)}\n")
    records.append(f"{info}/RECORD,,\n")
    files[f"{info}/RECORD"] = "".join(records).encode()
    out = BytesIO()
    with ZipFile(out, "w", compression=ZIP_STORED) as archive:
        for name, data in files.items():
            member = ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0))
            member.create_system = 3
            member.external_attr = 0o100644 << 16
            archive.writestr(member, data)
    return out.getvalue()


def _npm(files):
    package = json.loads(files["package.json"])
    if (package["name"], package["version"]) != ("@sungeuns/offerwatch", VERSION):
        raise ValueError("SDK package name or version mismatch")
    if any(
        key in package for key in ("dependencies", "scripts", "optionalDependencies")
    ):
        raise ValueError("Unexpected install hook or dependency")
    raw = BytesIO()
    with tarfile.open(mode="w", fileobj=raw, format=tarfile.USTAR_FORMAT) as tar:
        for name, data in sorted(files.items()):
            entry = tarfile.TarInfo(f"package/{name}")
            entry.size = len(data)
            entry.mode = 0o644
            entry.mtime = 0
            tar.addfile(entry, BytesIO(data))
    out = BytesIO()
    # Keep the compressed bytes stable across Python and zlib versions.
    with gzip.GzipFile(
        filename="", fileobj=out, mode="wb", compresslevel=0, mtime=0
    ) as gz:
        gz.write(raw.getvalue())
    return out.getvalue()


def build(docs=profile.DOCS, source=ROOT / "sdk"):
    profile.verify(docs)
    spec = docs / profile.DIRECTORY
    license_text = _read(source, "LICENSE")
    if license_text != _read(spec, "LICENSE"):
        raise ValueError("SDK and bundled profile licenses differ")
    readme = _read(source, "README.md")
    example = _read(spec, "example.json")
    wheel = _wheel(
        {
            "__init__.py": _read(source, "python/__init__.py"),
            "py.typed": b"",
            "_core.py": _read(spec, "offerwatch.py"),
            "example.json": example,
        },
        license_text,
        readme,
    )
    node = _npm(
        {
            "LICENSE": license_text,
            "README.md": readme,
            "core.cjs": _read(spec, "offerwatch.js"),
            "example.json": example,
            **{
                name: _read(source, "node/" + name)
                for name in ("index.cjs", "index.mjs", "index.d.ts", "package.json")
            },
        }
    )

    def entry(path, content):
        return {
            "href": path,
            "sha256": sha256(content).hexdigest(),
            "bytes": len(content),
        }

    manifest = {
        "profile": profile.IDENTITY["profile"],
        "version": VERSION,
        "license": "Apache-2.0",
        "guide": "sdk.html",
        "python": entry(WHEEL, wheel),
        "node": entry(NPM, node),
    }
    examples = {
        "python": _read(source, "examples/demo.py").decode(),
        "node": _read(source, "examples/demo.cjs").decode(),
        "packages": manifest,
    }
    inline = json.dumps(examples, separators=(",", ":")).replace("<", r"\u003c")
    return {
        WHEEL: wheel,
        NPM: node,
        MANIFEST: (json.dumps(manifest, indent=2) + "\n").encode(),
        SAMPLES: f"window.OfferWatchExamples = {inline};\n".encode(),
    }


def verify(docs=profile.DOCS):
    for name, content in build(docs).items():
        if _safe(docs, name).read_bytes() != content:
            raise ValueError(f"SDK differs from source: {name}")


def write(docs=profile.DOCS):
    outputs = build(docs)
    paths = {name: _safe(docs, name) for name in outputs}
    for name, path in paths.items():
        if path.exists() and path.read_bytes() == outputs[name]:
            continue
        with NamedTemporaryFile(dir=path.parent, delete=False) as stream:
            staged = Path(stream.name)
            try:
                stream.write(outputs[name])
                stream.close()
                staged.chmod(0o644)
                staged.replace(path)
            finally:
                staged.unlink(missing_ok=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--write", action="store_true", help="build the SDK distributions"
    )
    if parser.parse_args().write:
        write()
    verify()
    print(f"Verified both OfferWatch {VERSION} SDK distributions")
