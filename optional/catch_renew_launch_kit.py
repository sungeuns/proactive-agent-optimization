"""Standalone private pilot kit and WordPress upload."""

import sys
from hashlib import sha256

from . import catch_renew_compact_kit as prior
from .catch_renew_delivery_kit import _zip
from .catch_renew_inbox_kit import ROOT, source
from .catch_renew_launch_source import SHOP, seller

OUT = ROOT / "artifacts/OfferWatch-Launchpad.zip"
MODULES = [
    *prior.MODULES,
    "tools/offerwatch_renew_launch.py",
    "tools/offerwatch_renew_launch_rank.py",
    "tools/offerwatch_renew_launch_plan.py",
]


def bundle():
    return _zip(
        {
            "__main__.py": b"from tools.offerwatch_renew_launch import main\nraise SystemExit(main())\n",
            "tools/__init__.py": b"",
            "README.ko.md": source("pilot/renew-launch.ko.md"),
            SHOP: seller(),
            prior.SHOP: prior.seller(),
            **{name: source(name) for name in MODULES},
        }
    )


def check():
    data = bundle()
    for path, raw in [(OUT, data), (OUT.with_name(SHOP), seller())]:
        for p in (path, ROOT / path.name):
            if p.exists() and p.read_bytes() != raw:
                raise ValueError("stale archive")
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
