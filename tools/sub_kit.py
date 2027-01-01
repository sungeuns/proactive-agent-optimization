"""Prepare the standalone loopback demonstration, seller sample and CLI."""

from . import promo_kit

ZIP = promo_kit.ROOT / "artifacts/OfferWatch-Subscribe.zip"


def package():
    modules = (
        "sub_loop",
        "sub_page",
        *(m for m in promo_kit.MODULES if m != "promo_import"),
    )
    files = {f"tools/{m}.py" for m in modules}
    files |= {"examples/subscription/seller.json", "pilot/subscribe.ko.md"}
    return promo_kit.build_zip(
        {f: f for f in files}
        | {"__main__.py": "tools/sub_demo.py", "tools/__init__.py": None}
    )


if __name__ == "__main__":
    if ZIP.resolve() != ZIP:
        raise SystemExit("Use a regular local path")
    ZIP.parent.mkdir(exist_ok=True)
    ZIP.write_bytes(package())
    print(ZIP)
