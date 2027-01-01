"""Reproducible pilot application, shared with the isolated experiment."""

from . import catch_renew_runner_cases as prev
from .catch_renew_delivery_kit import ROOT, _zip
from .catch_renew_inbox_kit import source

APP = ROOT / "artifacts/OfferWatch-Reopen.pyz"
FILES = (
    *prev.FILES,
    *(
        f"tools/offerwatch_renew_{name}.py"
        for name in ("runner_host", "reopen", "reopen_demo")
    ),
)


def package():
    return _zip(
        {
            "__main__.py": b"from tools.offerwatch_renew_reopen import main\nraise SystemExit(main())\n",
            "tools/__init__.py": b"",
            **{name: source(name) for name in FILES},
        }
    )


if __name__ == "__main__":
    print(len(package()))
