"""Offline screen trace review. Excludes browser hosts and personal files."""

import argparse

from .promo_kit import ROOT, build_zip

ZIP = ROOT / "artifacts/OfferWatch-Companion.zip"


def package():
    names = {
        "__main__.py": "tools/companion.py",
        "optional/__init__.py": None,
        "examples/__init__.py": None,
        "examples/companion/__init__.py": None,
    }
    included = [
        "examples/companion/notice.py",
        "docs/closed.ko.html",
        "pilot/closed.ko.md",
    ]
    included.extend(
        f"optional/closed_{name}.py" for name in ("evidence", "proof", "budget")
    )
    included.extend(
        "results/closed" + key + suffix + ".json"
        for key in ("", "-signal", "-recovery")
        for suffix in ("", "-repeat")
    )
    return build_zip(names | {k: k for k in included})


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    opts = parser.parse_args()
    data = package()
    if ZIP.resolve() != ZIP:
        raise SystemExit("Local regular archive required")
    if opts.check:
        if not ZIP.is_file() or ZIP.read_bytes() != data:
            raise SystemExit("Stale companion archive")
    else:
        ZIP.parent.mkdir(exist_ok=True)
        ZIP.write_bytes(data)
    print(ZIP)
