"""The one-line correction to the archived receiver, with a checked source location."""

from . import catch_renew_reopen_app as base
from .catch_renew_delivery_kit import _zip
from .catch_renew_inbox_kit import source

APP = base.APP.with_name("OfferWatch-ReopenPlus.pyz")
CORE = "tools/offerwatch_renew_reopen.py"
ENTRY = '        if last[0] == job["base"]:\n'
KEEP = '            d["rows"] = rows\n'


def corrected():
    src = source(CORE).decode()
    if src.count(ENTRY) != 1 or ENTRY + KEEP in src:
        raise ValueError("Review the same-revision path before applying the correction")
    return src.replace(ENTRY, ENTRY + KEEP).encode()


def package():
    return _zip(
        {
            "__main__.py": b"from tools.offerwatch_renew_reopen import main\nraise SystemExit(main())\n",
            "tools/__init__.py": b"",
            **{
                name: corrected() if name == CORE else source(name)
                for name in base.FILES
            },
        }
    )


if __name__ == "__main__":
    print(len(package()))
