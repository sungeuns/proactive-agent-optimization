"""Read a real agent's pre-verified queue locally. Never open a user's display."""

import sys
from pathlib import Path

APP = Path(__file__).resolve().with_name("OfferWatch-Sentry.pyz")
sys.path.insert(0, str(APP))


def check_pending(db, public_csv):
    from tools import offerwatch_renew_sentry_client as host

    with host.Source(APP, public_csv) as source:
        grant = host.show.claim(db, 4500)
        if grant["status"] != "claimed":
            return grant["status"]
        try:
            guard = host.Guard(db, grant, source)
            if not guard.check(refresh=True):
                return "cancel"
            # In a display host, monitor during rendering and close on False or error.
            # A preflight never shows or acknowledges anything.
            return "requires_display_host" if guard.check(wait_ms=250) else "cancel"
        finally:
            host.show.release(db, grant)


if __name__ == "__main__":
    if len(sys.argv) != 3:
        raise SystemExit("Usage: python3 -I -S -B host.py PRIVATE_DB PUBLIC_CSV")
    print(check_pending(Path(sys.argv[1]), Path(sys.argv[2])))
