"""Render an offline replay with pinned public and private-display aggregates."""

import argparse
import json

from optional import lantern_check as check
from optional import lantern_cue as cue
from optional import lantern_queue as queue
from optional import lantern_reason as reason
from optional import lantern_refresh as r

ROOT = r.d.ROOT
PAGE = ROOT / "docs/refresh.ko.html"


def render():
    log = r.load()
    cards, _ = r.inputs()
    pending = queue.load()
    data = {
        "check": check.viewer(),
        "focus": [
            {k: x[k] for k in ("event", "reference", "reads", "shown")}
            | {"eligible": check.eligible(x)}
            for x in cue.load(True)["trials"]
        ],
        "reasons": reason.check(reason.load()),
        "queue": pending["trials"],
        "queueScores": queue.check(pending),
        "scores": r.check(log),
        "texts": [{k: r.plain(v) for k, v in c.items()} for c in cards],
        "trials": [row | {"permitted": r.allowed(row)} for row in log["trials"]],
    }

    def read(ext):
        return (ROOT / "tools" / ("lantern_refresh_ui." + ext)).read_text()

    page = read("html")
    for token, value in (
        ("CSS", read("css")),
        ("JS", read("js")),
        ("DATA", json.dumps(data, separators=(",", ":")).replace("<", "\\u003c")),
    ):
        slot = "{{" + token + "}}"
        if page.count(slot) != 1:
            raise ValueError("Expected a unique template slot")
        page = page.replace(slot, value)
    return page.encode()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    content = render()
    if PAGE.resolve() != PAGE or args.check and PAGE.read_bytes() != content:
        parser.error("Build docs/refresh.ko.html")
    if not args.check:
        PAGE.write_bytes(content)
    print(PAGE.name, len(content), "bytes")
