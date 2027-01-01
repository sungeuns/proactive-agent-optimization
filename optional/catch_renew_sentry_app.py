"""Explicit contents of the isolated pilot executable, shared with the live trial."""

from . import catch_renew_runner_cases as runner
from .catch_renew_delivery_kit import ROOT, _zip
from .catch_renew_inbox_kit import source

APP = ROOT / "artifacts/OfferWatch-Sentry.pyz"
FILES = (
    *runner.FILES,
    *(
        f"tools/offerwatch_{part}.py"
        for part in (
            "catch_bridge",
            "catch_origin_mcp",
            "renew_sentry_mcp",
            "renew_sentry_client",
            "renew_sentry",
            "renew_sentry_app",
            "renew_retract",
            "renew_retract_observer",
        )
    ),
)


def package():
    return _zip(
        {
            "__main__.py": b"from tools.offerwatch_renew_sentry_app import main\nraise SystemExit(main())\n",
            "tools/__init__.py": b"",
            **{k: source(k) for k in FILES},
        }
    )


if __name__ == "__main__":
    print(len(package()))
