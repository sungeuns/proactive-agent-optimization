"""Build the self-contained price window lab from measured local evidence."""

import argparse
import json

from tools.sale_times import require

from . import lantern_latch_feed as feed
from . import lantern_latch_pulse_gap_window_cost as grid
from . import lantern_latch_pulse_gap_window_device as device
from . import lantern_latch_pulse_gap_window_kit as kit
from . import lantern_latch_pulse_gap_window_limit as limit
from . import lantern_latch_pulse_gap_window_notice as notice
from . import lantern_latch_pulse_gap_window_packet as packet
from . import lantern_latch_pulse_gap_window_retail as retail
from . import lantern_latch_pulse_gap_window_wait as waiting

TEMPLATE = kit.ROOT / "tools/lantern_latch_pulse_gap_window.html"
PAGE = kit.ROOT / "docs/lantern-latch-pulse-gap-window.ko.html"


def samples():
    fixed, advance, ceilings = grid.read(), notice.read(), limit.read()
    result = {}
    for label, years in (("main", notice.MAIN), ("extra", notice.EXTRA)):
        for size in (100, 500):
            top = limit.totals(ceilings, size, years)
            a = grid.totals(fixed, size, years)
            b = notice.totals(advance, size, years)
            require(
                a["edits"] == b["edits"]
                and a["arms"]["band_150"]["timely"] == b["arms"]["band_150"]
            )
            p = result[f"{label}_{size}"] = {
                "edits": a["edits"],
                "timely": b["arms"]["band_150"],
                "hourly": a["arms"]["hourly"],
                "episodes": a["episodes"],
                "cap": top["hourly_100x"],
                "floor": top["floor95"],
                "grid": {},
                "notice": {},
            }
            for key in p["grid"], p["notice"]:
                common = key is p["grid"]
                for t, g in (a["grids"] if common else b["leads"]).items():
                    row = key[t] = {
                        f: g["arms"]["band_150"][f]
                        for f in ("short", "long", "short_500", "long_500")
                    }
                    row["delay"] = g["delay"] if common else int(t) * a["edits"]
                    if common:
                        row["erased"] = g["erased"] + g["merged"]
                    else:
                        row.update(
                            {
                                k: g[k]
                                for k in (
                                    "strict_long_500",
                                    "sent",
                                    "requests",
                                    "deferred_entries",
                                )
                            }
                        )
    return result


def transport():
    raw = packet.read()
    panels = {}
    for label, years in (("main", packet.MAIN), ("extra", packet.EXTRA)):
        for size in (100, 500):
            result = packet.totals(raw, size, years)
            panels[f"{label}_{size}"] = {
                "sent": result["sent"],
                "target": result["target"],
                "base": result["hourly_reads"],
                "annual": {
                    year: {
                        "target": annual["target"],
                        "base": annual["hourly_reads"],
                        "delays": {
                            d: {
                                k: both["packet"][k]
                                for k in ("strict", "operations", "with_origin")
                            }
                            for d, both in annual["delays"].items()
                        },
                    }
                    for year in years
                    for annual in (raw["panels"][year][str(size)],)
                },
                "delays": {
                    lag: {
                        method: {
                            k: row[k]
                            for k in ("strict", "operations", "with_origin", "requests")
                        }
                        for method, row in arms.items()
                    }
                    for lag, arms in result["delays"].items()
                },
            }
    return panels


def intervals():
    panels = waiting.read()["panels"]
    return {
        size: {
            year: {
                "base": row["hourly_reads"],
                "target": row["target"],
                "waits": {
                    w: {k: res[k] for k in ("strict", "operations", "with_origin")}
                    for w, res in row["waits"].items()
                },
            }
            for year, entry in panels.items()
            for row in (entry[size],)
        }
        for size in ("100", "500")
    }


def render():
    d = device.totals(device.read())
    retail_totals = retail.totals(retail.read())
    retail_five = retail_totals["cuts"]["5"]
    blob = kit.build()
    fields = {
        "examples": kit.examples(),
        "requests": kit.REQUESTS,
        "shop": kit.shop.grade(kit.shop.read())["cases"],
        "panels": samples(),
        "transport": transport(),
        "intervals": intervals(),
        "device": {
            key: [
                sum(r[field] == state for r in d if r["case"] == key)
                for field, state in (
                    ("nominal", "clear"),
                    ("nominal", "over"),
                    ("ahead200", "over"),
                )
            ]
            for key in ("normal", "owned", "queue", "override", "stall")
        },
        "retail": [
            retail_totals["anchors"],
            retail_five["pairs"],
            retail_five["changed"],
        ],
    }
    html = TEMPLATE.read_text()
    for key, value in (
        ("__DATA__", json.dumps(fields, ensure_ascii=True, separators=(",", ":"))),
        ("__KIT__", feed.b64(blob)),
        ("__GUIDE__", feed.b64(kit.GUIDE.read_bytes())),
        ("__DISPLAY__", kit.display.ENGINE.read_text()),
        ("__ENGINE__", kit.ENGINE.read_text()),
    ):
        require(html.count(key) == 1 and "</script" not in value.lower())
        html = html.replace(key, value)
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
