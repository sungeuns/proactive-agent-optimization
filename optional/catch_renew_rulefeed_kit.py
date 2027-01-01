"""Build a self-contained local reader from an audited synthetic export and shared JS."""

import json
import sys
import textwrap

from . import catch_renew_feedbridge_kit as bridge
from . import catch_renew_rulefeed as m
from . import catch_renew_rulefeed_cost as cost
from . import catch_renew_rulefeed_exports as exports
from .catch_renew_delivery_kit import _zip
from .catch_renew_dispatch import need, sha
from .catch_renew_inbox_kit import ROOT, source

KIT = ROOT / "artifacts/OfferWatch-RuleFeed.zip"
SITE = ROOT / "docs/renew-rulefeed.ko.html"


def page():
    data = exports.frozen()
    sample = json.dumps(
        {k: data[k] for k in ("before", "after", "large", "product")},
        ensure_ascii=False,
        separators=(",", ":"),
    ).replace("<", r"\u003c")
    engine = m.ENGINE.read_text().strip()
    need("</script" not in engine.lower())
    template = source("tools/offerwatch_renew_rulefeed.html").decode()
    need(template.count("__ENGINE__;") == 1 and template.count("__SAMPLE__") == 1)
    return (
        template.replace("      __ENGINE__;", textwrap.indent(engine, "      "))
        .replace("__SAMPLE__", sample)
        .encode()
    )


def bundle():
    data = exports.frozen()
    html = page()
    need(SITE.read_bytes() == html)
    pair = cost.generate(data, ["before", "after"])[0]
    large = cost.generate(data, ["large"])[0]
    need(cost.follow(pair) == [k * 1800 + v for k in (0, 2, 11, 20) for v in (0, 601)])
    need(cost.follow(large) == cost.source_ticks(data))
    return _zip(
        {
            "RuleFeed.html": html,
            "FeedBridge.pyz": bridge.app(),
            **{s + ".csv": data[s].encode() for s in ("before", "after", "large")},
            "schedule.jsonl": pair,
            "large.jsonl": large,
            "사용법.ko.md": source("pilot/renew-rulefeed.ko.md").replace(
                b"../docs/renew-rulefeed.ko.html", b"RuleFeed.html"
            ),
        }
    )


if __name__ == "__main__":
    blob = bundle()
    if sys.argv[1:] == ["--write"]:
        with KIT.open("xb") as f:
            f.write(blob)
    else:
        need(not sys.argv[1:])
    for f in (KIT, ROOT / KIT.name):
        if f.exists():
            need(f.read_bytes() == blob)
    print(KIT.name, len(blob), sha(blob))
