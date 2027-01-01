"""Build a deterministic self-contained research pilot with no trial modules."""

import sys

from .catch_renew_delivery_kit import ROOT, _zip
from .catch_renew_inbox_kit import source

APP = ROOT / "artifacts/OfferWatch-Roster.pyz"
FILES = tuple(
    "tools/offerwatch_" + n + ".py"
    for n in (
        "catch_bridge",
        "catch_origin_mcp",
        "renew_landed",
        "renew_postage",
        "renew_pocket",
        "renew_roster",
    )
)


def package():
    return _zip(
        {
            "__main__.py": b"from tools.offerwatch_renew_roster import main\nraise SystemExit(main())\n",
            "tools/__init__.py": b"",
            **{f: source(f) for f in FILES},
        }
    )


if __name__ == "__main__":
    data = package()
    if sys.argv[1:] == ["--write"]:
        APP.parent.mkdir(exist_ok=True)
        APP.write_bytes(data)
    print(APP.name, len(data))
