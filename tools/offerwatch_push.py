"""Build and verify the OfferWatch Push Node and WooCommerce downloads."""

import argparse
import json
from hashlib import sha256
from io import BytesIO
from pathlib import Path
from tempfile import NamedTemporaryFile
from zipfile import ZIP_STORED, ZipFile, ZipInfo

ROOT = Path(__file__).resolve().parents[1]
DOCS = ROOT / "docs"
VERSION = "0.1.0"
NODE = f"downloads/OfferWatch-Push-{VERSION}.zip"
WOO = f"downloads/offerwatch-push-woo-{VERSION}.zip"
MANIFEST = "push.json"
PAGES = (NODE, WOO, MANIFEST)

# Only these public sources belong in the archives. Never walk the working
# directory, which may also contain local credentials, state or node_modules.
NODE_FILES = (
    "LICENSE",
    "OPENCLAW.md",
    "README.md",
    "agent.cjs",
    "binding.cjs",
    "config.example",
    "demo.cjs",
    "lab-server.cjs",
    "openclaw.cjs",
    "package-lock.json",
    "package.json",
    "resource.cjs",
    "resource/README.md",
    "server.cjs",
    "shopify.cjs",
    "shopify/README.md",
    "shopify/shopify.app.toml.example",
    "shopify/shopify.test.cjs",
    "state.cjs",
    "test/openclaw.test.cjs",
    "test/policy.test.cjs",
    "test/resource.test.cjs",
    "test/state.test.cjs",
    "watch.cjs",
    "woocommerce.cjs",
)
WOO_FILES = ("offerwatch-push.php", "readme.txt")


def _safe(base, relative):
    path = Path(base) / relative
    if path.resolve() != path.absolute():
        raise ValueError(f"Indirect Push file: {relative}")
    return path


def _read(base, relative):
    data = _safe(base, relative).read_bytes()
    if not data:
        raise ValueError(f"Empty Push source: {relative}")
    return data


def _archive(files):
    stream = BytesIO()
    with ZipFile(stream, "w", compression=ZIP_STORED) as archive:
        for name, data in sorted(files.items()):
            member = ZipInfo(f"offerwatch-push/{name}", date_time=(1980, 1, 1, 0, 0, 0))
            member.create_system = 3
            member.external_attr = 0o100644 << 16
            archive.writestr(member, data)
    return stream.getvalue()


def _entry(path, content):
    return {
        "href": path,
        "sha256": sha256(content).hexdigest(),
        "bytes": len(content),
    }


def build(docs=DOCS):
    # A staged Pages directory need not contain a second copy of the sources.
    for name in PAGES:
        _safe(docs, name)
    node = {name: _read(ROOT / "integrations/push", name) for name in NODE_FILES}
    woo = {
        name: _read(ROOT / "woocommerce/offerwatch-push", name) for name in WOO_FILES
    }
    package = json.loads(node["package.json"])
    lock = json.loads(node["package-lock.json"])
    locked = lock["packages"][""]
    for metadata in (package, lock, locked):
        if (metadata["name"], metadata["version"]) != ("offerwatch-push", VERSION):
            raise ValueError("Push package name or version mismatch")
    if locked["dependencies"] != package["dependencies"]:
        raise ValueError("Push dependency lock differs from package.json")
    if (
        f" * Version: {VERSION}".encode() not in woo["offerwatch-push.php"].splitlines()
        or f"Stable tag: {VERSION}".encode() not in woo["readme.txt"].splitlines()
    ):
        raise ValueError("Push WooCommerce version mismatch")
    trials = json.loads(_read(ROOT, "results/offerwatch-push.json"))
    if not isinstance(trials, list):
        raise TypeError("Expected a list of Push trials")

    outputs = {NODE: _archive(node), WOO: _archive(woo)}
    manifest = {
        "version": VERSION,
        "node": _entry(NODE, outputs[NODE]),
        "woocommerce": _entry(WOO, outputs[WOO]),
        "trials": trials,
    }
    outputs[MANIFEST] = (
        json.dumps(manifest, indent=2, allow_nan=False) + "\n"
    ).encode()
    return outputs


def verify(docs=DOCS):
    for name, expected in build(docs).items():
        if _safe(docs, name).read_bytes() != expected:
            raise ValueError(f"Push download differs from source: {name}")


def write(docs=DOCS):
    for name, content in build(docs).items():
        path = _safe(docs, name)
        if path.exists() and path.read_bytes() == content:
            continue
        path.parent.mkdir(parents=True, exist_ok=True)
        with NamedTemporaryFile(dir=path.parent, delete=False) as stream:
            staged = Path(stream.name)
            try:
                stream.write(content)
                stream.close()
                staged.chmod(0o644)
                staged.replace(path)
            finally:
                staged.unlink(missing_ok=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--write", action="store_true", help="build both Push downloads"
    )
    if parser.parse_args().write:
        write()
    verify()
    print(f"Verified both OfferWatch Push {VERSION} distributions")
