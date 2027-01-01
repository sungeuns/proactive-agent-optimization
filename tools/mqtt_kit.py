"""Small offline outbox rehearsal with two disabled Node-RED examples."""

import argparse

from .promo_kit import ROOT, build_zip

ZIP = ROOT / "artifacts/OfferWatch-MQTT.zip"
FILES = (
    "tools/mqtt_watch.py",
    "tools/quote_scope.py",
    "tools/mqtt_outbox.py",
    "pilot/mqtt.ko.md",
    "examples/mqtt-node/flow.json",
    "examples/mqtt-node/checkpoint.json",
)


def package():
    return build_zip(
        {f: f for f in FILES}
        | {"tools/__init__.py": None, "__main__.py": "tools/mqtt_demo.py"}
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    if ZIP.resolve() != ZIP:
        raise SystemExit("Expected regular local archive")
    block = package()
    if args.check:
        if ZIP.read_bytes() != block:
            raise SystemExit("Outdated MQTT archive")
    else:
        ZIP.parent.mkdir(exist_ok=True)
        ZIP.write_bytes(block)
    print(ZIP)
