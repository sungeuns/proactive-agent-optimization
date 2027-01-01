"""Repackage the Bulletin 0.2 source under its existing plugin path."""

from pathlib import Path

from .catch_renew_bulletin_wide_source import plugin
from .catch_renew_delivery_kit import _zip

ROOT = Path(__file__).resolve().parents[1]
SETUP = "tools/offerwatch_renew_launch_setup.php"
SLUG = "offerwatch-bulletin/offerwatch-bulletin.php"
SHOP = "offerwatch-launchpad-woo.zip"


def source():
    settings = (ROOT / SETUP).read_bytes()
    if not settings.startswith(b"<?php"):
        raise ValueError("missing settings")
    head = (
        plugin()
        .replace(
            b"OfferWatch Bulletin (research pilot)",
            b"OfferWatch Launchpad (research pilot)",
        )
        .replace(b"Version: 0.2.0", b"Version: 0.3.0")
    )
    return head + b"\n" + settings.removeprefix(b"<?php")


def seller():
    return _zip({SLUG: source()})
