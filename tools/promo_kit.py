"""Build an offline ZIP runnable with just Python. Also opens as a normal archive."""

import argparse
import io
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ZIP = ROOT / "artifacts/OfferWatch-Promotions.zip"
MODULES = (
    "promo_import",
    "resend",
    "perks",
    "variants",
    "digest",
    "shipping_update",
    "offer_line",
    "sale_times",
    "basket_choice",
)
SAMPLES = ("permit", "before", "after", "local", "seller")


def package():
    files = {f"tools/{module}.py" for module in MODULES}
    files |= {f"examples/promotions/{name}.json" for name in SAMPLES}
    files |= {"pilot/promotions.ko.md", "docs/promotions.ko.html"}
    names = {f: f for f in files} | {
        "__main__.py": "tools/promo_replay.py",
        "tools/__init__.py": None,
    }
    return build_zip(names)


def build_zip(names):
    output = io.BytesIO()
    with zipfile.ZipFile(output, "w") as z:
        for name, src in sorted(names.items()):
            data = b""
            if src:
                path = ROOT / src
                if not path.is_file() or path.resolve() != path:
                    raise ValueError("Expected a local sample")
                data = path.read_bytes()
            info = zipfile.ZipInfo(name)
            info.create_system = 3
            info.external_attr = 0o100644 << 16
            info.compress_type = zipfile.ZIP_DEFLATED
            z.writestr(info, data)
    return output.getvalue()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    check = parser.parse_args().check
    content = package()
    if ZIP.resolve() != ZIP:
        raise SystemExit("Expected a local archive")
    if check:
        if ZIP.read_bytes() != content:
            raise SystemExit("Missing or stale archive")
    else:
        ZIP.parent.mkdir(exist_ok=True)
        ZIP.write_bytes(content)
    print(ZIP)
