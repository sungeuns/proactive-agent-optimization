"""Build the opt-in local Tag companion as an independent WordPress ZIP."""

import argparse

from . import pack_woo as pack

FILES = (
    "offerwatch-tag/offerwatch-tag.php",
    "offerwatch-tag/card.php",
    "offerwatch-tag/readme.txt",
)
ZIP = pack.PRICE_ZIP.with_name("offerwatch-tag-0.1.0.zip")


def package():
    return pack._package(FILES)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--check", action="store_true")
    data = package()
    if ZIP.resolve() != ZIP:
        p.error("Use a regular file")
    if p.parse_args().check:
        if ZIP.exists() and ZIP.read_bytes() != data:
            p.error("Rebuild with python3 -B -m tools.lantern_tag_plugin")
    else:
        ZIP.parent.mkdir(exist_ok=True)
        ZIP.write_bytes(data)
    print(ZIP.name, len(data))
