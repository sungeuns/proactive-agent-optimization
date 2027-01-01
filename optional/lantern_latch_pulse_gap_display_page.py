"""Package verified paired trials and the same Node grader in a local page."""

import argparse
import json

from tools.sale_times import require

from . import lantern_latch_feed as feed
from . import lantern_latch_pulse_gap_display_adaptive as adaptive
from . import lantern_latch_pulse_gap_display_dwell as dwell
from . import lantern_latch_pulse_gap_display_full as full
from . import lantern_latch_pulse_gap_display_guard as guard
from . import lantern_latch_pulse_gap_display_kit as kit
from . import lantern_latch_pulse_gap_display_margin as margin
from . import lantern_latch_pulse_gap_display_shop as shop
from . import lantern_latch_pulse_gap_display_trace as trace

PAGE = kit.ROOT / "docs/lantern-latch-pulse-gap-display.ko.html"
TEMPLATE = kit.ROOT / "tools/lantern_latch_pulse_gap_display.html"


def timings():
    raw = margin.read()
    out = {}
    for label, years in (("main", margin.MAIN), ("extra", margin.EXTRA)):
        for size in (100, 500):
            arms = margin.totals(raw, size, years)["arms"]
            hourly = arms["hourly"]
            panel = out[f"{label}_{size}"] = {
                "calls": hourly["requests"],
                "timely": hourly["within3h"],
            }
            for wait in (60, 150, 160, 169, 170):
                lags = arms[f"band_{wait}"]["lag"]
                panel[str(wait)] = {
                    key: [
                        {
                            field: lags[delay][prefix + field]
                            for field in ("paired_hourly", "operations")
                        }
                        for delay in ("600", "601")
                    ]
                    for key, prefix in (("yes", "refresh_"), ("no", ""))
                }
    return out


def examples():
    short = shop.read()
    observed = full.read()
    return {
        **{key: full.inputs(observed, key) for key in full.COMPARISONS},
        **{"partial_" + key: trace.inputs(short, key) for key in trace.COMPARISONS},
        "long": dwell.inputs(dwell.read(), "both"),
        "short": dwell.inputs(dwell.read(), "short"),
        "adaptive": adaptive.csvs(adaptive.read()["cases"][1]),
        "surprise": adaptive.csvs(adaptive.read()["cases"][3]),
        "guard": guard.inputs(guard.read(), "guard"),
        "lost": guard.inputs(guard.read(), "lost"),
    }


def render():
    blob = kit.build()
    arms = shop.grade(shop.read())["arms"]
    data = json.dumps(
        {
            "examples": examples(),
            "timing": timings(),
            "shop": {
                name: {
                    key: values[key]
                    for key in (
                        "rows",
                        "body",
                        "single",
                        "eligible",
                        "controls",
                        "silent",
                    )
                }
                for name, values in arms.items()
            },
        },
        ensure_ascii=True,
        separators=(",", ":"),
    )
    html = TEMPLATE.read_text()
    for key, value in (
        ("__DATA__", data),
        ("__KIT__", feed.b64(blob)),
        ("__GUIDE__", feed.b64(kit.GUIDE.read_bytes())),
    ):
        require(html.count(key) == 1 and "<" not in value)
        html = html.replace(key, value)
    js = kit.ENGINE.read_text()
    require(html.count("__ENGINE__") == 1 and "</script" not in js.lower())
    html = html.replace("__ENGINE__", js)
    for tag in ("style", "script"):
        raw = html.split("<" + tag + ">", 1)[1].split("</" + tag + ">", 1)[0]
        html = html.replace("__" + tag.upper() + "__", feed.digest(raw))
    return html.encode()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--write", action="store_true")
    data = render()
    require(PAGE.resolve() == PAGE)
    if parser.parse_args().write:
        PAGE.write_bytes(data)
    require(PAGE.read_bytes() == data)
    print(PAGE.name, len(data))
