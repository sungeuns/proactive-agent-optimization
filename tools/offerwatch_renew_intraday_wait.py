"""Wait locally for one candidate, with no delivery and no state consumption."""

import argparse
import json
import sys
import time
from pathlib import Path

if __package__:
    from tools import offerwatch_renew_intraday_agent as agent
    from tools.shift_watch import Watch
else:
    from importlib.util import module_from_spec, spec_from_file_location

    root = Path(__file__).resolve().parent
    app = root / "OfferWatch-Intraday.pyz"
    if not app.is_file():
        raise SystemExit("Extract wait.py beside the application")
    sys.path.insert(0, str(app))
    from tools import offerwatch_renew_intraday_agent as agent

    spec = spec_from_file_location("shift_watch", root / "shift_watch.py")
    module = module_from_spec(spec)
    spec.loader.exec_module(module)
    Watch = module.Watch


def check(db, path):
    try:
        return agent.resolve(db, path)
    except (ValueError, OSError):
        # A simultaneous replacement must never allow a partial result.
        return agent.resolve(db, path)


def wait(db, path, seconds):
    path = Path(path).absolute()
    agent.need(type(seconds) is int and 1 <= seconds <= 3600)
    agent.need(path.name == "1.json" and path == path.resolve(strict=True))
    end = time.monotonic() + seconds
    with Watch(path.parent) as watch:
        checks = 0
        while True:
            r = check(db, path)
            checks += 1
            if (
                r["status"] in ("check", "revoked", "consumed")
                or time.monotonic() >= end
            ):
                return {
                    **r,
                    "checks": checks,
                    "native": watch.native,
                    "sent": 0,
                    "orders": 0,
                }
            # Reconcile on timeout too (new private weekly history or consent).
            until = min(end, time.monotonic() + 2)
            while time.monotonic() < until:
                ids = watch.wait(max(0, until - time.monotonic()))
                if ids is None or 1 in ids:
                    break


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("db", type=Path)
    p.add_argument("file", type=Path)
    p.add_argument("--seconds", type=int, default=30)
    args = p.parse_args()
    try:
        print(json.dumps(wait(args.db, args.file, args.seconds)))
        return 0
    except agent.ERRORS:
        print('{"status":"hold"}', file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
