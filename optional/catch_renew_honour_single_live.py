"""Single delayed display comparison via existing isolated host."""

from unittest.mock import patch

from . import catch_renew_honour_notice_live as watch

CASES = watch.CASES | {
    "lateFee": "fee",
    "lateBlind": "stock",
    "lateSilent": "stock",
    "lateOutage": "stable",
}
run = watch.run

if __name__ == "__main__":
    with (
        patch.object(watch, "CASES", CASES),
        patch.object(run, "measure", watch.measure),
        patch.object(run, "JS", run.HERE / "catch_renew_honour_single.cjs"),
    ):
        run.main()
