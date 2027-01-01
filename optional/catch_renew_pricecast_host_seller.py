"""The test seller only sees a fixed market and two consecutive public prices."""

import base64
import json
import runpy
import sys
from pathlib import Path
from types import SimpleNamespace

if __package__:
    from tools import offerwatch_renew_pricecast as api
else:
    api = SimpleNamespace(**runpy.run_path(str(Path(__file__).with_name("cast.py"))))

CODES = ("OW-A", "OW-B", *(f"OW-{i:02}" for i in range(3, 65)))


def quote(market, revision, at, a, b):
    others = tuple(65000 + (i * 31967) % 224000 for i in range(3, 65))
    return api.fg.Quote(market, revision, at, (a, b, *others))


def issue(until, previous, current, zone="north"):
    market = api.fg.Market("shop", zone, "single-taxed", CODES, until)
    item = quote(market, *current)
    prior = quote(market, *previous) if previous else None
    return api.event(item), api.event(item, prior)


if __name__ == "__main__":
    frames = issue(*json.loads(sys.argv[1]))
    print(json.dumps([base64.b64encode(frame).decode("ascii") for frame in frames]))
