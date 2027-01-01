"""Build independent WordPress trial ZIPs from explicit source manifests."""

import io
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ZIP = ROOT / "artifacts/offerwatch-woocommerce-0.1.0.zip"
FILES = ("offerwatch/offerwatch.php", "offerwatch/readme.txt")
PRICE_ZIP = ROOT / "artifacts/offerwatch-prices-0.1.0.zip"
DELIVERY_ZIP = ROOT / "artifacts/offerwatch-delivery-0.1.0.zip"
PULSE_ZIP = ROOT / "artifacts/offerwatch-pulse-0.1.0.zip"
PULSE_FILES = ("offerwatch-pulse/offerwatch-pulse.php", "offerwatch-pulse/readme.txt")
DELIVERY_FILES = (
    "offerwatch-delivery/offerwatch-delivery.php",
    "offerwatch-delivery/readme.txt",
)
WINDOW_ZIP = ROOT / "artifacts/offerwatch-window-0.1.0.zip"
WINDOW_FILES = (
    "offerwatch-window/offerwatch-window.php",
    "offerwatch-window/readme.txt",
)
PRICE_FILES = (
    "offerwatch-prices/offerwatch-prices.php",
    "offerwatch-prices/readme.txt",
)


def package():
    return _package(FILES)


def price_package():
    return _package(PRICE_FILES)


def delivery_package():
    return _package(DELIVERY_FILES)


def pulse_package():
    return _package(PULSE_FILES)


def window_package():
    return _package(WINDOW_FILES)


def _package(files):
    stream = io.BytesIO()
    with zipfile.ZipFile(stream, "w") as destination:
        for name in files:
            source = ROOT / "woocommerce" / name
            if source.resolve() != source or not source.is_file():
                raise ValueError("Expected plain plugin file")
            info = zipfile.ZipInfo(name)
            info.create_system = 3
            info.external_attr = 0o100644 << 16
            destination.writestr(info, source.read_bytes())
    return stream.getvalue()


def install_in_lab(dest):
    _install(dest, ZIP, FILES)


def install_prices_in_lab(dest):
    _install(dest, PRICE_ZIP, PRICE_FILES)


def _install(dest, release, files):
    """Only expand a freshly compared release in a private WooCommerce fixture."""
    plugins = dest / "wordpress/wp-content/plugins"
    folder = plugins / Path(files[0]).parent
    if (
        dest.parent != Path("/tmp")
        or not dest.name.startswith("ow-wc-")
        or dest.resolve() != dest
        or folder.resolve() != folder
        or folder.exists()
        or not (plugins / "woocommerce/woocommerce.php").is_file()
    ):
        raise ValueError("Expected a disposable store")
    data = release.read_bytes()
    if data != _package(files):
        raise ValueError("Build the current staging ZIP with python3 -m tools.pack_woo")
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        for name in files:
            archive.extract(name, plugins)


if __name__ == "__main__":
    ZIP.parent.mkdir(exist_ok=True)
    for path, build in (
        (ZIP, package),
        (PRICE_ZIP, price_package),
        (WINDOW_ZIP, window_package),
        (DELIVERY_ZIP, delivery_package),
        (PULSE_ZIP, pulse_package),
    ):
        path.write_bytes(build())
        print(path)
