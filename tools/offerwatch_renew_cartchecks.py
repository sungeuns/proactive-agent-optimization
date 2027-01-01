"""Guard the observed Roster pilot at its two candidate-returning interfaces."""

import sys
from pathlib import Path

from tools import offerwatch_renew_roster as pilot

need = pilot.need


class Session(pilot.Session):
    """A validated snapshot remains reusable only for an unchanged public file."""

    snapshot = None

    def inspect(self):
        # Reading a new revision also writes the observed rows. A changed ledger
        # (including our own commit) requires a clean pass before returning items.
        previous = pilot.w.now()
        for _ in range(3):
            public, private = self.stamps()
            if self.snapshot is None or self.snapshot[0] != public:
                raw, stamp = pilot.stable(self.path)
                need(public == stamp)
                self.snapshot = stamp, pilot.parse(raw)
            with pilot.device(self.db) as d:
                at = pilot.w.now()
                need(at >= previous)
                checks = pilot.project(d, *self.snapshot[1], at)
                need(pilot.signature(self.path) == public)
                verified = pilot.w.now()
                need(verified >= at)
            after, ledger = self.stamps()
            need(public == after)
            previous = pilot.w.now()
            need(previous >= verified)
            if private == ledger:
                self.stamp = after, ledger
                items = [x for x in checks if previous + 1000 < x["until"]]
                return {"status": "check" if items else "empty", "items": items}
        raise ValueError("Unstable personal ledger")

    def read(self):
        try:
            data = self.inspect()
            self.expiry = min((x["until"] - 1000 for x in data["items"]), default=None)
            text = pilot.p.pack(data)
            need(self.stamps() == self.stamp)
            self.update(text)
            return text
        except pilot.ERRORS:
            self.snapshot = self.stamp = self.expiry = None
            self.update(None)
            raise ValueError("unavailable") from None


def main(args=None):
    args = sys.argv[1:] if args is None else args
    if len(args) != 3 or args[0] not in ("inspect", "mcp"):
        return pilot.main(args)
    try:
        session = Session(*[Path(path).absolute() for path in args[1:]])
        if args[0] == "inspect":
            print(session.read())
        else:
            pilot.rpc.serve(session, sys.stdin.buffer, sys.stdout.buffer)
    except pilot.ERRORS:
        print('{"status":"hold"}', file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
