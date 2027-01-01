"""Build the local 0.2.0 test plugin alongside the pinned 0.1.0 experiment."""

import argparse
import io
import zipfile

from . import lantern_plugin as base

NAME = base.NAME
ZIP = base.ROOT / "artifacts" / (NAME + "-0.2.0.zip")


def package():
    files = base.contents()
    plugin = NAME + "/" + NAME + ".php"
    if files[plugin].count(b"Version: 0.1.0") != 1:
        raise ValueError("Check base version")
    files[plugin] = files[plugin].replace(b"Version: 0.1.0", b"Version: 0.2.0") + (
        b"\nrequire_once __DIR__ . '/timing.php';\n"
    )
    files[NAME + "/timing.php"] = base.read(NAME + "/timing.php")
    key = NAME + "/readme.txt"
    files[key] = files[key].replace(b"Stable tag: 0.1.0", b"Stable tag: 0.2.0")
    files[key] += b"""
Optional timing data (local synthetic coupons only)
----------------------------------------------------
Approval to disclose a coupon end and its one-use indicator is separate.
Leave this constant unset by default. Sample with both disclosures OFF:
define( 'OFFERWATCH_TIMING', [
    'coupon_id' => 16, 'label' => 'LAB-LIGHTS', 'seconds' => 10,
    'expires' => false, 'last' => false,
] );
Match the approved Lantern coupon ID and label. Set only the flags that
may be public to true. Observation life is 1-10 seconds. Treat the optional
X-OfferWatch-Timing JSON response header as a trigger for a fresh check only.
Do not display scarcity, infer stock or reserve anything. This does not
implement authentication, automatic polling, purchasing or notification.
"""
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        for k, v in files.items():
            z.writestr(zipfile.ZipInfo(k), v, compress_type=zipfile.ZIP_DEFLATED)
    return out.getvalue()


def install(dest):
    path = dest / "wordpress/wp-content/plugins"
    if (
        dest.resolve() != dest
        or dest.parent.as_posix() != "/tmp"
        or not dest.name.startswith("ow-wc-")
        or path.resolve() != path
        or not (path / "woocommerce/woocommerce.php").is_file()
        or (path / NAME).exists()
        or (path / NAME).is_symlink()
        or ZIP.resolve() != ZIP
        or ZIP.read_bytes() != package()
    ):
        raise ValueError("Expected disposable local store and known plugin")
    with zipfile.ZipFile(io.BytesIO(package())) as z:
        z.extractall(path)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    data = package()
    if ZIP.resolve() != ZIP:
        parser.error("Unexpected destination")
    if args.check:
        for f in (ZIP, base.ROOT / ZIP.name):
            if f.resolve() != f or f.exists() and f.read_bytes() != data:
                parser.error("Rebuild test plugin")
    else:
        ZIP.parent.mkdir(exist_ok=True)
        ZIP.write_bytes(data)
    print(ZIP.name, len(data), "bytes")
