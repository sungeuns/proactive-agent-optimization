"""Single local trial plugin. Reuse the two measured calculators without their public hooks."""

import argparse
import io
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
NAME = "offerwatch-lantern"
ZIP = ROOT / "artifacts" / (NAME + "-0.1.0.zip")


def read(name):
    p = ROOT / "woocommerce" / name
    if p.resolve() != p or not p.is_file():
        raise ValueError("Expected regular plugin sources")
    return p.read_bytes()


def helper(name):
    original = read(f"offerwatch-{name}/offerwatch-{name}.php").decode()
    cut = "function register(): void {"
    if original.count(cut) != 1 or original.count("namespace OfferWatch") != 1:
        raise ValueError("Check WooCommerce calculators")
    body = original[original.index("namespace OfferWatch") : original.index(cut)]
    body = body.replace("OfferWatch\\", "OfferWatch\\Lantern\\")
    body = body.replace("OFFERWATCH_DELIVERY", "OFFERWATCH_LANTERN").replace(
        "OFFERWATCH_ALLOWANCE", "OFFERWATCH_LANTERN_FIXED"
    )
    body = body.replace("KR-single-no-extras-v1", "KR-local-watch-1")
    return (
        "<?php\n// OfferWatch "
        + name
        + " calculator, scoped for Lantern, no public hooks. GPL-2.0-or-later.\n"
        + body
    ).encode()


def contents():
    files = {name: read(NAME + "/" + name) for name in (NAME + ".php", "readme.txt")}
    for name in ("delivery", "allowance"):
        files[name + ".php"] = helper(name)
    return {NAME + "/" + k: v for k, v in files.items()}


def package():
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        for k, v in contents().items():
            z.writestr(zipfile.ZipInfo(k), v, compress_type=zipfile.ZIP_DEFLATED)
    return out.getvalue()


def install(dest):
    plugins = dest / "wordpress/wp-content/plugins"
    folder = plugins / NAME
    if (
        dest.parent != Path("/tmp")
        or not dest.name.startswith("ow-wc-")
        or dest.resolve() != dest
        or folder.resolve() != folder
        or folder.exists()
        or not (plugins / "woocommerce/woocommerce.php").is_file()
    ):
        raise ValueError("Expected a disposable shop")
    if ZIP.resolve() != ZIP or ZIP.read_bytes() != package():
        raise ValueError("Build the local plugin")
    with zipfile.ZipFile(io.BytesIO(package())) as z:
        z.extractall(plugins)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--check", action="store_true")
    args = p.parse_args()
    data = package()
    if ZIP.resolve() != ZIP:
        p.error("Use a regular destination")
    if args.check:
        for path in (ZIP, ROOT / ZIP.name):
            if path.resolve() != path or path.exists() and path.read_bytes() != data:
                p.error("Rebuild Lantern")
    else:
        ZIP.parent.mkdir(exist_ok=True)
        ZIP.write_bytes(data)
    print(ZIP.name, len(data), "bytes")


if __name__ == "__main__":
    main()
