"""Package the sales-history experiment without changing earlier Tag builds."""

import argparse
import io
import zipfile
from pathlib import Path

from . import lantern_bell_plugin as previous
from .bookmark_kit import archive, read

FILES = (*previous.FILES, "offerwatch-tag/peak.php")
ZIP = previous.ZIP.with_name("offerwatch-tag-0.3.0.zip")


def edit(raw, key, value):
    if raw.count(key) != 1:
        raise ValueError("Recheck prior plugin")
    return raw.replace(key, value)


def package():
    with zipfile.ZipFile(io.BytesIO(previous.package())) as z:
        files = {Path(name).name: z.read(name) for name in previous.FILES}
    files["peak.php"] = read("woocommerce/offerwatch-tag/peak.php")
    header = edit(files["offerwatch-tag.php"], b"Version: 0.2.0", b"Version: 0.3.0")
    # Non-HTTP WP CLI provides no request method by default. Only the anonymous
    # estimate inside the explicitly invoked publisher needs this case.
    header = edit(
        header,
        b"if ( ! allowed()\n        || 'GET' !== ( $_SERVER['REQUEST_METHOD'] ?? '' ) || get_current_user_id()",
        b"if ( ! allowed()\n        || 'GET' !== ( $_SERVER['REQUEST_METHOD'] ?? ( 'cli' === PHP_SAPI ? 'GET' : '' ) ) || get_current_user_id()",
    )
    files["offerwatch-tag.php"] = header + b"\nrequire_once __DIR__ . '/peak.php';\n"
    files["card.php"] = edit(
        files["card.php"],
        b"</body></html>",
        b"<?php echo history_block( $offerwatch_quote ); ?></body></html>",
    )
    files["readme.txt"] = (
        edit(files["readme.txt"], b"Stable tag: 0.2.0", b"Stable tag: 0.3.0")
        + b"""
Local, opt-in public price history on short guest cards. Set a fresh
public 'series' alias and 'history' => 'peaks' in OFFERWATCH_TAG only if
previous totals may be published. A single logged-out PHP CLI producer
must call OfferWatch\\Tag\\publish_history(product_id, previous_revision)
after each committed change, including shipping. Start at revision 0.
0 returned means stop. Use a fresh series after gaps. Disabling hides
history but does not delete the stored option offerwatch_local_history_ID.
Only for a disposable WooCommerce lab. No polling or notification service.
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
