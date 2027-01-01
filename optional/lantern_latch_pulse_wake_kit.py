"""Publish an offline comparison with the executable kit and aggregate figures."""

import argparse
import base64
import json

from . import lantern_latch_pulse_continuous_trial as history
from . import lantern_latch_pulse_kit as kit
from . import lantern_latch_pulse_relay_budget as budget
from . import lantern_latch_pulse_relay_field as routing
from . import lantern_latch_pulse_relay_trial as repeat
from . import lantern_latch_pulse_routing as catalogs
from . import lantern_latch_pulse_wake_field as field
from . import lantern_latch_pulse_wake_trial as trial

PAGE = kit.ROOT / "docs/lantern-latch-pulse-wake.ko.html"
TEMPLATE = kit.ROOT / "tools/lantern_latch_pulse_wake_template.html"


def relay_evidence():
    """Only export public aggregates and synthetic screen outcomes."""
    observations = repeat.grade(repeat.read())
    screens = {}
    for name, row in observations["views"].items():
        kit.p.need(
            not any(
                row[k]
                for k in (
                    "unknown_frames",
                    "wrong",
                    "expired_carts",
                    "duplicates",
                    "late",
                )
            )
            and row["single_origin"] == row["single"] == len(row["visible_lag_ms"])
        )
        screens[name] = [min(row["visible_lag_ms"].values()), row["single"]]
    costs = {
        delay: {
            loss: {
                policy: [
                    entry["relay"]["attempts"],
                    entry["relay"]["visits"],
                    entry["relay"]["ended"],
                    entry["uniform"]["ended"],
                ]
                for policy, entry in items.items()
            }
            for loss, items in modes.items()
        }
        for delay, modes in routing.read()["minutes"].items()
    }
    retail = catalogs.read()["pooled"]
    return {
        "screens": screens,
        "budget": {
            delay: {
                loss: {
                    k: [
                        result["best"][field]
                        for field in ("visits", "ended", "relay_fewer", "relay_more")
                    ]
                    for k, result in item["costs"].items()
                }
                for loss, item in variants.items()
            }
            for delay, variants in budget.read()["minutes"].items()
        },
        "retry": observations["retry_ms"],
        "costs": costs,
        "sizes": {
            n: [
                obj[k]
                for k in (
                    "watches",
                    "with_catalog_drop",
                    "with_watched_drop",
                    "with_entry",
                )
            ]
            for n, obj in retail["widths"].items()
        },
    }


def build_data():
    sample = trial.read()
    result = trial.grade(sample)
    store = sample["rows"][-1]["edit"][1]
    keys = trial.SKUS
    ends = [store["until"][key] - store["at"] for key in keys]
    kit.p.need(0 < ends[0] < 12000 < ends[1])
    live = {}
    for name, row in result["arms"].items():
        kit.p.need(row["single_origin"] == row["single"] == len(row["visible_lag_ms"]))
        kit.p.need(
            not any(
                row[key]
                for key in (
                    "expired_carts",
                    "unknown_frames",
                    "wrong",
                    "late",
                    "duplicates",
                )
            )
        )
        lag = min(row["visible_lag_ms"].values())
        kit.p.need(lag < 12000 and set(row["visible_lag_ms"].values()) == {lag})
        live[name] = {
            "lag": lag,
            "hit": row["single"],
            "checks": row["checks"],
            "carts": row["carts"],
            "wake": row["wake_lag_ms"],
            "shown": [key in row["visible_lag_ms"] for key in keys],
        }
    archive = field.read()
    costs = {
        k: archive[k]
        for k in ("episodes", "fixed", "daily_plus", "drops", "silent_stations")
    }
    restored = history.grade(history.read())
    replay = {
        k: [v["single"], v["eligible"], v["single_origin"]]
        for k, v in restored["arms"].items()
    }
    return {
        "live": live,
        "ends": ends,
        "field": costs,
        "replay": replay,
        "relay": relay_evidence(),
    }


def render():
    payload = json.dumps(build_data(), separators=(",", ":"))
    kit.p.need("<" not in payload and len(payload) < 16384)
    html = (
        TEMPLATE.read_text()
        .replace("@@DATA@@", payload)
        .replace("@@KIT@@", base64.b64encode(kit.build()).decode())
    )
    for tag in ("style", "script"):
        body = html.split("<" + tag + ">")[1].split("</" + tag + ">")[0]
        html = html.replace("@@" + tag.upper() + "@@", kit.sha(body))
    kit.p.need("@@" not in html)
    return html.encode()


if __name__ == "__main__":
    app = argparse.ArgumentParser(description=__doc__)
    app.add_argument("--write", action="store_true")
    args = app.parse_args()
    doc = render()
    if args.write:
        kit.p.need(PAGE.resolve() == PAGE)
        PAGE.write_bytes(doc)
    kit.p.need(doc == PAGE.read_bytes())
    print(PAGE.name, len(doc))
