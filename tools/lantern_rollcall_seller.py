"""Offline, deliberately narrow seller CSV. Never infer a negative from a missing row."""

import argparse
import json
import re
import sys
from pathlib import Path

if __package__:
    from . import lantern_rollcall as feed
else:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import lantern_rollcall as feed

HEADER = "shop,slot,branch,complete,valid_rows,approved"
SAMPLE = Path(__file__).resolve().parents[1] / "examples/lantern/rollcall-seller.csv"


def compile_batch(raw):
    feed.check(type(raw) is bytes and 0 < len(raw) <= 32768)
    rows = raw.decode("utf-8-sig").replace("\r\n", "\n").removesuffix("\n").split("\n")
    feed.check(rows[0] == HEADER and 2 <= len(rows) <= 257)
    scope = None
    groups = {k: [] for k in ("published", "empty", "incomplete", "private")}
    seen = set()
    for line in rows[1:]:
        shop, slot, code, complete, count, approved = line.split(",")
        feed.codes([shop])
        feed.codes([code])
        feed.check(re.fullmatch("[1-9][0-9]{0,15}", slot) and int(slot) < 2**53)
        feed.check(
            approved in ("0", "1") and complete in ("0", "1") and code not in seen
        )
        seen.add(code)
        feed.check(scope is None or scope == (shop, int(slot)))
        scope = (shop, int(slot))
        if complete == "0":
            feed.check(count == "?")
            state = "incomplete"
        else:
            feed.check(re.fullmatch("0|[1-9][0-9]{0,8}", count))
            state = "empty" if count == "0" else "published"
        groups[state if approved == "1" else "private"].append(code)
    return scope, {k: sorted(v) for k, v in groups.items()}


def publish(raw, kind="json"):
    (shop, slot), groups = compile_batch(raw)
    feed.check(any(groups[k] for k in ("published", "empty", "incomplete")))
    return feed.encode(shop, slot, groups["published"], approved=True, kind=kind)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("csv", type=Path, nargs="?", default=SAMPLE)
    p.add_argument("--format", choices=("json", "html", "counts"), default="json")
    args = p.parse_args()
    try:
        with args.csv.open("rb") as stream:
            raw = stream.read(32769)
        if args.format == "counts":
            print(json.dumps({k: len(v) for k, v in compile_batch(raw)[1].items()}))
        else:
            sys.stdout.buffer.write(publish(raw, args.format))
    except (OSError, ValueError):
        p.error("Invalid report, approval or input file")
