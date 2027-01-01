"""Offline executable that includes only runtime modules."""

import sys

from .catch_renew_delivery_kit import _zip
from .catch_renew_inbox_kit import ROOT, source
from .catch_renew_roster_app import FILES as BASE

APP = ROOT / "artifacts/OfferWatch-Intraday.pyz"
FILES = BASE + tuple(
    "tools/offerwatch_renew_" + name + ".py"
    for name in (
        "reprice",
        "reprice_duration",
        "usual",
        "arrival",
        "arrival_agent",
        "daybook",
        "daybook_agent",
        "intraday",
        "intraday_agent",
    )
)


def package():
    return _zip(
        {
            "__main__.py": b"from tools.offerwatch_renew_intraday_agent import main\nraise SystemExit(main())\n",
            "tools/__init__.py": b"",
            **{name: source(name) for name in FILES},
        }
    )


if __name__ == "__main__":
    if sys.argv[1:] == ["--write"]:
        APP.parent.mkdir(exist_ok=True)
        APP.write_bytes(package())
    existing = APP if APP.exists() else ROOT / APP.name
    if existing.read_bytes() != package():
        raise ValueError("Rebuild the local research app")
    print(APP.name, existing.stat().st_size)
