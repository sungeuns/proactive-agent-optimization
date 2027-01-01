"""Bundle optional shipping-zone hints without changing previous releases."""

import argparse
import io
import zipfile
from pathlib import Path

from . import lantern_tap_plugin as previous
from .bookmark_kit import archive, read
from .lantern_peak_plugin import edit

NEW = ("route.php",)
FILES = (*previous.FILES, *("offerwatch-tag/" + f for f in NEW))
ZIP = previous.ZIP.with_name("offerwatch-tag-0.5.0.zip")


def package():
    with zipfile.ZipFile(io.BytesIO(previous.package())) as z:
        files = {Path(name).name: z.read(name) for name in previous.FILES}
    entry = edit(files["offerwatch-tag.php"], b"Version: 0.4.0", b"Version: 0.5.0")
    for name in NEW:
        files[name] = read("woocommerce/offerwatch-tag/" + name)
        entry += f"require_once __DIR__ . '/{name}';\n".encode()
    files["offerwatch-tag.php"] = entry
    files["readme.txt"] = (
        edit(files["readme.txt"], b"Stable tag: 0.4.0", b"Stable tag: 0.5.0")
        + b"""
Route experiment. Opt in with 'route' => true in addition to 'tap' => true.
The zone editor also signals the local publishing process. A zone change
may change the audience without any change to the rate. Use separate
directories for this test. Only the Route tools understand regional rates.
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
