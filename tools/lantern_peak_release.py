"""Package the sales-history experiment without changing earlier Tag builds."""

import argparse
import io
import zipfile
from pathlib import Path

from . import lantern_peak_plugin as previous
from .bookmark_kit import archive, read

FILES = (*previous.FILES, "offerwatch-tag/peak-card.php")
ZIP = previous.ZIP.with_name("offerwatch-tag-0.3.1.zip")


def package():
    with zipfile.ZipFile(io.BytesIO(previous.package())) as z:
        files = {Path(name).name: z.read(name) for name in previous.FILES}
    files["peak-card.php"] = read("woocommerce/offerwatch-tag/peak-card.php")
    files["offerwatch-tag.php"] = (
        previous.edit(files["offerwatch-tag.php"], b"Version: 0.3.0", b"Version: 0.3.1")
        + b"\nrequire_once __DIR__ . '/peak-card.php';\n"
    )
    files["readme.txt"] = (
        previous.edit(files["readme.txt"], b"Stable tag: 0.3.0", b"Stable tag: 0.3.1")
        + b"""
Suppress WooCommerce's link preview metadata only on the eligible compact
guest view, to preserve its exact machine-readable HTML. Keep normal product
pages unchanged. Verify the complete guest response after every deployment.
"""
    )
    return archive(files, "offerwatch-tag")


def install(dest):
    folder = dest / "wordpress/wp-content/plugins"
    target = folder / "offerwatch-tag"
    raw = ZIP.read_bytes()
    if not (
        dest.parent == Path("/tmp")
        and dest.name.startswith("ow-wc-")
        and target.resolve() == target
        and not target.exists()
        and (folder / "woocommerce/woocommerce.php").is_file()
        and raw == package()
    ):
        raise ValueError("Expected a private, fresh WooCommerce lab")
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        for name in FILES:
            z.extract(name, folder)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--check", action="store_true")
    args = p.parse_args()
    raw = package()
    if ZIP.resolve() != ZIP:
        p.error("Unexpected destination")
    if not args.check:
        ZIP.parent.mkdir(exist_ok=True)
        ZIP.write_bytes(raw)
    elif ZIP.exists() and ZIP.read_bytes() != raw:
        p.error("Build again")
    print(ZIP.name, len(raw))
