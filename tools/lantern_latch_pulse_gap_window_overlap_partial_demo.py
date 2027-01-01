"""Replay one missing SKU in an offline portfolio, including withdrawal and retries."""

import json
import sqlite3
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent


def require(ok):
    if not ok:
        raise ValueError("Unexpected replay result")


def main():
    require(len(sys.argv) == 1)
    sys.path.insert(0, str(ROOT))
    import partial
    import watch

    def exact(actual, expected):
        require(watch.encode(actual) == watch.encode(expected))

    def view(status, **extra):
        return dict(
            status=status, may_display=False, scheduled=False, sent=False, **extra
        )

    watches = watch.private(ROOT / "private/watches.json")
    require(set(watches) == {"book", "pen", "gone"})
    withdrawn = view("withdrawn")
    reviews = []
    missing = resumed = 0
    with tempfile.TemporaryDirectory() as tmp:
        db = Path(tmp).resolve() / "demo.db"
        for i in range(1, 7):
            at = 1700000100 + 100 * i
            with (ROOT / "public" / f"{i}.json").open("rb") as f:
                raw = f.read(watch.merchant.PACKET_LIMIT + 1)
            if i == 1:
                exact(
                    partial.handle(db, "init", at, at, raw, users=watches),
                    dict.fromkeys(watches, view("started", through=at)),
                )
                exact(
                    partial.handle(db, "withdraw", keys=["gone"]), {"gone": withdrawn}
                )
                continue

            first = partial.handle(db, "sync", at, at, raw)
            tickets = partial.handle(db, "take", at, at)
            repeated = partial.handle(db, "sync", at, at, raw)
            retry = partial.handle(db, "take", at, at)
            for response in (first, tickets, repeated, retry):
                require(response.keys() == watches.keys())
                exact(response["gone"], withdrawn)

            for key in ("book", "pen"):
                absent = key == "pen" and i in (2, 3)
                returning = key == "pen" and i == 4
                review = (key, i) in (("book", 2), ("pen", 6))
                status = "missing" if absent else "resumed" if returning else "advanced"
                exact(first[key], view(status, through=at, pending=review))
                exact(
                    repeated[key],
                    view("missing" if absent else "replay", through=at, pending=False),
                )
                quiet = view("missing" if absent else "empty")
                exact(retry[key], quiet)
                if review:
                    exact(
                        tickets[key],
                        view("review", observed=at, over_at=at - 100, total=99000),
                    )
                    reviews.append([key, tickets[key]["observed"]])
                else:
                    exact(tickets[key], quiet)
                missing += first[key]["status"] == "missing"
                resumed += first[key]["status"] == "resumed"
    return {
        "visits": 6,
        "reviews": reviews,
        "missing": missing,
        "resumed": resumed,
        "sent": False,
    }


if __name__ == "__main__":
    try:
        print(json.dumps(main(), separators=(",", ":")))
    except (
        ImportError,
        IndexError,
        KeyError,
        OSError,
        OverflowError,
        RecursionError,
        TypeError,
        ValueError,
        sqlite3.Error,
    ):
        print("Cannot verify the offline replay.", file=sys.stderr)
        raise SystemExit(2) from None
