"""Build one browser folder and an installable, default-off seller ZIP."""

import base64
import io
import json
import sys
import zipfile
from hashlib import sha256

from .catch_renew_delivery_kit import _zip
from .catch_renew_inbox_kit import ROOT, source

OUT = ROOT / "artifacts/OfferWatch-CartLink.zip"
PAGE = "docs/renew-cartlink.ko.html"
EXT = "examples/renew-cartlink/extension/"
PHP = "tools/offerwatch_renew_cartlink_woo.php"
NAMES = ("manifest.json", "index.html", "panel.js", "check.js", "style.css", "open.js")
SHOP = "offerwatch-cartlink-woo.zip"


def seller():
    return _zip({"offerwatch-cartlink/offerwatch-cartlink.php": source(PHP)})


def files():
    return {
        "README.ko.md": source("pilot/renew-cartlink.ko.md"),
        SHOP: seller(),
        **{"browser/" + s: source(EXT + s) for s in NAMES},
    }


def bundle():
    return _zip(files())


def playback():
    from . import catch_renew_cartlink as m

    actual = m.check()
    replay = actual["followup"].copy()
    replay["background"] = actual["hidden"]["background"]
    return {"results": replay, "templates": m.original(True)["templates"]}


def check():
    data = bundle()
    for path in (OUT, ROOT / OUT.name):
        if path.exists() and path.read_bytes() != data:
            raise ValueError("stale archive")
    html = source(PAGE)
    if (
        json.loads(html.split(b'id="data">', 1)[1].split(b"</script>", 1)[0])
        != playback()
    ):
        raise ValueError("stale replay")
    shop = OUT.with_name(SHOP)
    if shop.exists() and shop.read_bytes() != seller():
        raise ValueError("stale plugin")
    for raw in [data, seller()]:
        if (
            html.count(base64.b64encode(raw)) != 1
            or html.count(sha256(raw).hexdigest().encode()) != 1
        ):
            raise ValueError("stale download")
    with zipfile.ZipFile(io.BytesIO(data)) as f:
        m = json.loads(f.read("browser/manifest.json"))
        if m["permissions"] != ["activeTab", "scripting", "notifications"] or set(m) & {
            "host_permissions",
            "content_scripts",
            "externally_connectable",
        }:
            raise ValueError("permissions changed")
    return data


def main():
    if sys.argv[1:] not in ([], ["--write"]):
        raise SystemExit("unexpected arguments")
    data = check()
    if sys.argv[1:]:
        OUT.parent.mkdir(exist_ok=True, parents=True)
        with OUT.open("xb") as out:
            out.write(data)
        if not OUT.with_name(SHOP).exists():
            with OUT.with_name(SHOP).open("xb") as f:
                f.write(seller())
    print(OUT.name, len(data), sha256(data).hexdigest())


if __name__ == "__main__":
    main()
