"""Rebuild the offline comparison directly from the three checked studies."""

import argparse
import json

from tools.sale_times import require

from . import lantern_latch_feed as feed
from . import lantern_latch_pulse_gap_window_exchange_kit as exchange
from . import lantern_latch_pulse_gap_window_recheck_retail as retail
from . import lantern_latch_pulse_gap_window_recheck_shop as shop
from . import lantern_latch_pulse_gap_window_recheck_trace as trace
from . import lantern_latch_pulse_gap_window_resume_kit as kit

SOURCE = (
    kit.ROOT
    / "tools"
    / (retail.STEM.removesuffix("-retail").replace("-", "_") + ".html")
)
PAGE = kit.ROOT / "docs" / (retail.STEM.removesuffix("-retail") + ".ko.html")


def render():
    lab = shop.grade(shop.read())
    records = retail.read()["panels"]
    replay = trace.totals(trace.read())
    require(len(lab["cases"]) == 11 and len(lab["methods"]) == 4)
    require(
        all(
            replay["policies"][mode]["strict"] <= replay["target"]
            for mode in ("all", "group", "item", "none")
        )
    )
    data = {"lab": lab, "retail": records, "trace": replay}
    result = SOURCE.read_text()
    for marker, body in (
        ("__DATA__", json.dumps(data, separators=(",", ":"), ensure_ascii=True)),
        ("__KIT__", feed.b64(kit.build())),
        ("__GUIDE__", feed.b64(kit.GUIDE.read_bytes())),
        ("__EXCHANGE__", feed.b64(exchange.build())),
    ):
        require(result.count(marker) == 1 and "</script" not in body.lower())
        result = result.replace(marker, body)
    for section in ("script", "style"):
        code = result.split("<" + section + ">", 1)[1].split("</" + section + ">", 1)[0]
        result = result.replace("__" + section.upper() + "__", feed.digest(code))
    return result.encode()


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--write", action="store_true")
    args = cli.parse_args()
    raw = render()
    require(PAGE.resolve() == PAGE)
    if args.write:
        PAGE.write_bytes(raw)
    require(PAGE.read_bytes() == raw)
    print(PAGE.name, len(raw))
