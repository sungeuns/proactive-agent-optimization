"""Self-contained scheduled sale watch for isolated merchant trials."""

import argparse
import io
import zipfile
from pathlib import Path

from tools import agenda_kit

ROOT = Path(__file__).resolve().parents[1]
ZIP = ROOT / "artifacts/OfferWatch-Launch.zip"


PLUGIN = "offerwatch-agenda/offerwatch-agenda.php"


def cart_only():
    """Local plugin with the same live cart proof and no public scheduling hooks."""
    src = (ROOT / "woocommerce" / PLUGIN).read_text()
    start = src.index("/** Only a check time.")
    cart = src.index("/** Only the live cart")
    end = src.index("add_filter( 'woocommerce_get_price_html'")
    register = src.index("add_action( 'woocommerce_blocks_loaded'")
    body = src[:start] + src[cart:end] + src[register:]
    body = body.replace(
        "OfferWatch Agenda – Local trial", "OfferWatch Launch – Local cart trial"
    )
    body = body.replace(
        "Read the existing WooCommerce schedule", "Confirm an active cart price"
    )
    body = body.replace(
        "[ ProductSchema::IDENTIFIER, CartItemSchema::IDENTIFIER ]",
        "[ CartItemSchema::IDENTIFIER ]",
    )
    if (
        "function hint(" in body
        or "get_price_html" in body
        or "[ CartItemSchema::IDENTIFIER ]" not in body
    ):
        raise ValueError("Unexpected plugin source")
    return body.encode()


def package():
    body = io.BytesIO()
    with (
        zipfile.ZipFile(io.BytesIO(agenda_kit.package())) as base,
        zipfile.ZipFile(body, "w") as archive,
    ):
        assets = {
            name: base.read(name)
            for name in base.namelist()
            if name.startswith("tools/")
        }
        assets["__main__.py"] = b"from tools.launch_agent import main\nmain()\n"
        assets["tools/launch_agent.py"] = (ROOT / "tools/launch_agent.py").read_bytes()
        assets["tools/launch.js"] = (ROOT / "tools/launch.js").read_bytes()
        assets[PLUGIN] = cart_only()
        assets["README.ko.md"] = (ROOT / "pilot/launch.ko.md").read_bytes()
        for key, value in sorted(assets.items()):
            entry = zipfile.ZipInfo(key)
            entry.create_system = 3
            entry.external_attr = 0o100644 << 16
            entry.compress_type = zipfile.ZIP_DEFLATED
            archive.writestr(entry, value)
    return body.getvalue()


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--check", action="store_true")
    dest = ZIP
    if cli.parse_args().check:
        if not dest.exists() and (ROOT / dest.name).is_file():
            dest = ROOT / dest.name
        if dest.read_bytes() != package():
            cli.exit(1, "Rebuild the agenda kit\n")
    else:
        ZIP.parent.mkdir(exist_ok=True)
        if ZIP.resolve() != ZIP:
            cli.exit(1, "Expected local ZIP\n")
        ZIP.write_bytes(package())
    print(dest)
