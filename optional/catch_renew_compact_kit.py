"""The same offline instructions, CLI, and public-only plugin as the interactive page."""

import base64
import json
import sys
from hashlib import sha256

from . import catch_renew_switchboard_kit as prior
from .catch_renew_delivery_kit import _zip
from .catch_renew_inbox_kit import ROOT, source

OUT = ROOT / "artifacts/OfferWatch-Compact.zip"
PAGE = "docs/renew-compact.ko.html"
SHOP = "offerwatch-switchboard-woo.zip"
PHP = "tools/offerwatch_renew_switchboard_woo.php"
MODULES = [
    *prior.MODULES,
    "tools/offerwatch_renew_compact_codec.py",
    "tools/offerwatch_renew_compact_transport.py",
    "tools/offerwatch_renew_compact_server.py",
    "tools/offerwatch_renew_compact.py",
    "tools/offerwatch_renew_compact.cjs",
    "tools/offerwatch_renew_compact_measure.py",
]


def seller():
    return _zip({"offerwatch-switchboard/offerwatch-switchboard.php": source(PHP)})


def bundle():
    return _zip(
        {
            "__main__.py": b"from tools.offerwatch_renew_compact_measure import main\nraise SystemExit(main())\n",
            "tools/__init__.py": b"",
            "README.ko.md": source("pilot/renew-compact.ko.md"),
            SHOP: seller(),
            prior.prior.SHOP: prior.prior.seller(),
            **{name: source(name) for name in MODULES},
        }
    )


def playback():
    from . import catch_renew_compact as m
    from . import catch_renew_compact_history as history

    return {
        "results": m.check(),
        "templates": m.raw("main")["templates"],
        "stress": history.check()["stress"],
    }


def check():
    data = bundle()
    html = source(PAGE)
    if (
        json.loads(html.split(b'id="data">', 1)[1].split(b"</script>", 1)[0])
        != playback()
    ):
        raise ValueError("stale replay")
    for path, raw in [(OUT, data), (OUT.with_name(SHOP), seller())]:
        for p in (path, ROOT / path.name):
            if p.exists() and p.read_bytes() != raw:
                raise ValueError("stale archive")
        if (
            html.count(base64.b64encode(raw)) != 1
            or html.count(sha256(raw).hexdigest().encode()) != 1
        ):
            raise ValueError("stale download")
    return data


def main():
    if sys.argv[1:] not in ([], ["--write"]):
        raise SystemExit("unexpected arguments")
    data = check()
    if sys.argv[1:]:
        OUT.parent.mkdir(exist_ok=True, parents=True)
        for p, content in [(OUT, data), (OUT.with_name(SHOP), seller())]:
            if not p.exists():
                with p.open("xb") as f:
                    f.write(content)
    print(OUT.name, len(data), sha256(data).hexdigest())


if __name__ == "__main__":
    main()
