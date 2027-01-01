"""Build the local WooCommerce discovery companion as a separate plugin archive."""

import argparse

from . import pack_woo as pack

FILES = (
    "offerwatch-signpost/offerwatch-signpost.php",
    "offerwatch-signpost/readme.txt",
)
ZIP = pack.PRICE_ZIP.with_name("offerwatch-signpost-0.1.0.zip")


def package():
    return pack._package(FILES)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--check", action="store_true")
    data = package()
    if p.parse_args().check:
        if ZIP.exists() and ZIP.read_bytes() != data:
            p.error("Rebuild with python3 -B -m tools.signpost_plugin")
    else:
        if ZIP.resolve() != ZIP:
            p.error("Use a regular file")
        ZIP.parent.mkdir(exist_ok=True)
        ZIP.write_bytes(data)
    print(ZIP.name, len(data))
