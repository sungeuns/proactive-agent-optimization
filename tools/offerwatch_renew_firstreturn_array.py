"""Adapt consecutive public KRW prices to a local FirstReturn agent, with no network."""

import json
import runpy
import sys
from pathlib import Path
from types import SimpleNamespace

if __package__:
    from . import offerwatch_renew_firstreturn as app
else:
    app = SimpleNamespace(**runpy.run_path(str(Path(__file__).with_name("Return.py"))))


def compact(page):
    app.need(type(page) is dict)
    if "prices" not in page:
        app.validate(page)
        return page
    app.need(set(page) == {"store", "sku", "currency", "first", "last", "prices"})
    app.need(page["currency"] == "KRW")
    result = app.publish(page["store"], page["sku"], page["first"], page["prices"])
    app.need(result["last"] == app.integer(page["last"]))
    return result


def size(record):
    return len(json.dumps(record, separators=(",", ":"), ensure_ascii=True).encode())


def choose(page):
    short = compact(page)
    return page if size(page) <= size(short) else short


def main():
    if len(sys.argv) != 2 or sys.argv[1] not in ("choose", "compact"):
        raise SystemExit("Use Prices.py choose or Prices.py compact with JSON on stdin")
    raw = sys.stdin.buffer.read(2000001)
    app.need(len(raw) <= 2000000)
    page = app.read_json(raw.decode("utf8"))
    answer = (choose if sys.argv[1] == "choose" else compact)(page)
    print(json.dumps(answer, separators=(",", ":"), ensure_ascii=True))


if __name__ == "__main__":
    main()
