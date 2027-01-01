"""재시작 뒤와 표시 직전에 한 번씩, 보류 중인 기기 후보만 재확인합니다.

python3 -I -B -S recheck.py PRIVATE_DB PUBLIC_CSV

신뢰한 로컬 번들과 단독 기기 호스트를 가정합니다. 실습은 표시·주문을 하지
않습니다. 확인 직후에도 가격은 바뀔 수 있습니다. 실제 표시 중인 화면은
호스트가 계속 감시하고 필요하면 직접 닫아야 합니다.
"""

import json
import runpy
import sys
from contextlib import suppress
from pathlib import Path

ROOT = Path(__file__).resolve().parent
SENTRY = ROOT / "OfferWatch-Sentry.pyz"
REOPEN = ROOT / "OfferWatch-ReopenPlus.pyz"


def recheck(app, source_type, db, public):
    """Only preserve a live decision for an identical current publication."""
    with suppress(Exception):
        saved = app.due(db)
        status = saved["status"]
        if status not in ("ask", "ready"):
            return (
                status
                if status in ("revoked", "empty", "closed", "wait", "due")
                else "hold"
            )

        # A new subscription cannot report changes made while the host slept.
        # Send only the operator-selected public CSV path to the seller process.
        app.need(not Path(db).samefile(public))
        with source_type(SENTRY, public) as source:
            packet = source.read()
            app.need(type(packet) is dict and set(packet) == {"scope", "price"})
            scope, row = packet["scope"], packet["price"]
            docs = app.page(scope, [row], "html")
            # The receiver rechecks the scope, complete row, freshness, consent
            # and remaining deadline in its transaction. Never replace a ticket.
            app.need(app.refresh(db, docs) == saved)
            app.need(not source.changed())
        app.need(app.due(db) == saved)
        return status
    # Do not send private diagnostics to stdout. If the ledger itself is
    # unavailable, even a cancellation attempt cannot guarantee cleanup.
    with suppress(Exception):
        app.refresh(db, [])
    return "hold"


def run(args):
    if len(args) != 2:
        return "hold"
    # Load the private receiver first so the public process can fail closed
    # even when the Sentry bundle itself is missing.
    sys.path.insert(0, str(REOPEN))
    import tools
    from tools import offerwatch_renew_reopen as app

    tools.__path__.append(str(SENTRY / "tools"))

    def open_public(bundle, csv):
        host = runpy.run_path(str(ROOT / "offerwatch_renew_reopen_watch.py"))
        return host["Source"](bundle, csv)

    return recheck(app, open_public, *map(Path, args))


def main():
    result = "hold"
    with suppress(Exception):
        result = run(sys.argv[1:])
    print(json.dumps({"status": result}, separators=(",", ":")))
    return 2 if result == "hold" else 0


if __name__ == "__main__":
    raise SystemExit(main())
