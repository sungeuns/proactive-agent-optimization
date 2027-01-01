"""Build one installable local Tag ZIP with opt-in support for a shared list."""

import argparse
import io
import zipfile
from pathlib import Path

from . import lantern_tag_plugin as old
from .bookmark_kit import archive, read

ZIP = old.ZIP.with_name("offerwatch-tag-0.2.0.zip")
ROOT = old.pack.ROOT
FILES = (*old.FILES, "offerwatch-tag/list.php")


def package():
    files = {Path(name).name: read("woocommerce/" + name) for name in FILES}
    key = "offerwatch-tag.php"
    if files[key].count(b"Version: 0.1.0") != 1:
        raise ValueError("Check the Tag baseline version")
    files[key] = (
        files[key].replace(b"Version: 0.1.0", b"Version: 0.2.0")
        + b"\nrequire_once __DIR__ . '/list.php';\n"
    )
    # The existing 0.1 package is a sealed experiment. In 0.2, share one tariff
    # across a single list request. No cross-request memoization or persistent cache.
    for before, after in (
        (
            b"function estimate( $p ): array {",
            b"function estimate( $p, ?array $current = null ): array {",
        ),
        (b"$tariff = tariff();", b"$tariff = $current ?? tariff();"),
    ):
        if files[key].count(before) != 1:
            raise ValueError("Unexpected Tag source")
        files[key] = files[key].replace(before, after)
    files["readme.txt"] = (
        files["readme.txt"].replace(b"Stable tag: 0.1.0", b"Stable tag: 0.2.0")
        + b"""
List trial, local stores only. Enabling 'list' => true in OFFERWATCH_TAG
allows GET /offerwatch/v1/tag-list on the WordPress REST API for all
approved public SKUs (maximum 100). Do not include private products.
Only re-use a verified copy with the matching ETag after revalidation.
A missing SKU has unknown terms. Recheck an active cart before display.
"""
    )
    return archive(files, "offerwatch-tag")


def install(dest):
    plugins = dest / "wordpress/wp-content/plugins"
    target = plugins / "offerwatch-tag"
    raw = ZIP.read_bytes()
    if not (
        dest.parent == Path("/tmp")
        and dest.name.startswith("ow-wc-")
        and target.resolve() == target
        and not target.exists()
        and (plugins / "woocommerce/woocommerce.php").is_file()
        and raw == package()
    ):
        raise ValueError("Expected a private WooCommerce fixture and current Tag ZIP")
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        for name in FILES:
            z.extract(name, plugins)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--check", action="store_true")
    opts = p.parse_args()
    data = package()
    if ZIP.resolve() != ZIP:
        p.error("Expected a regular local destination")
    if opts.check:
        if ZIP.exists() and ZIP.read_bytes() != data:
            p.error("Regenerate with python3 -B -m tools.lantern_bell_plugin")
    else:
        ZIP.parent.mkdir(exist_ok=True, parents=True)
        ZIP.write_bytes(data)
    print(ZIP.name, len(data))
