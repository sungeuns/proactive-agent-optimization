"""Rebuild the offline signal comparison from the pinned runs and CLI."""

import argparse
import json

from tools import lantern_latch_pulse_pace_cli as cli
from tools.sale_times import require

from . import lantern_latch_feed as feed
from . import lantern_latch_pulse_pace_calendar as cal
from . import lantern_latch_pulse_pace_cost as cost
from . import lantern_latch_pulse_pace_direct as direct
from . import lantern_latch_pulse_pace_field as field
from . import lantern_latch_pulse_pace_kit as kit
from . import lantern_latch_pulse_pace_screen as screen
from . import lantern_latch_pulse_pace_single as single

ROOT = kit.ROOT
PAGE = ROOT / "docs/lantern-latch-pulse-pace.ko.html"
TEMPLATE = ROOT / "tools/lantern_latch_pulse_pace_template.html"
CAPS = (98000, 99000, 100000, 103000, 110000, 114000, 120000)


def examples():
    base = list(cli.examples())
    other = list(base)
    for i, v in enumerate([120000, 99000, 120000, 99000, 120000, 99000]):
        rows = other[i].decode().splitlines()
        parts = rows[1].split(",")
        parts[1] = str(v - 4000) + " KRW"
        rows[1] = ",".join(parts)
        other[i] = ("\n".join(rows) + "\n").encode()
    result = {}
    for key, records in (("short", base), ("repeat", other)):
        amounts = [cli.local._read(raw)[1] for raw in records]
        table = result[key] = {"prices": amounts, "caps": {}}
        for cap in CAPS:
            readings = table["caps"][str(cap)] = []
            for reads in range(1, 6):
                data = cli.compare(records, {"BOOK": cap}, reads)
                require(data["may_display"] is False and data["sent"] is False)
                readings.append(
                    {
                        "episodes": data["episodes"],
                        "policies": {
                            m: [v["reads"], v["caught"], v["hint_bytes"], v["on_start"]]
                            for m, v in data["policies"].items()
                        },
                    }
                )
    return result


def prices():
    data = field.read()
    later = cal.read()
    output = {}

    def row(result, methods):
        return {
            "episodes": result["episodes"],
            "arms": {
                k: [
                    result["arms"][k][x]
                    for x in (
                        "found",
                        "missed",
                        "reads",
                        "signals",
                        "bytes",
                        "hint_bytes",
                        "worse",
                    )
                ]
                for k in methods
            },
        }

    for cohort, keys in (
        ("new", tuple(field.NEW)),
        ("mar", ("mar",)),
        ("may", ("may",)),
    ):
        for sample in field.SAMPLES:
            stats = field.totals(data, keys, sample)
            output[cohort + "_" + sample] = row(stats, field.ARMS) | {
                "oracle": stats["oracle"],
                "pooled": stats["pooled_oracle"],
            }
    for cohort, keys in (
        ("next", tuple(cal.NEW)),
        ("apr25", ("apr25",)),
        ("apr26", ("apr26",)),
        ("before", tuple(field.NEW)),
    ):
        output[cohort] = row(cal.totals(later, keys), cal.ARMS)
    followup = single.read()
    for name, keys in (
        ("rotate", tuple(single.PANELS)),
        ("may25", ("may25",)),
        ("mar26", ("mar26",)),
    ):
        for sample, methods in single.SETS.items():
            stats = single.totals(followup, sample, keys)
            output[name + "_" + sample] = row(stats, methods)
    return output


def displays():
    results = {}
    for mode, src in (("once", screen), ("direct", direct)):
        study = src.grade(src.read())
        table = results[mode] = {"arms": {}, "detail": {}}
        for name, values in study["arms"].items():
            require(
                not sum(
                    values[k]
                    for k in (
                        "unwanted",
                        "unrequested",
                        "late",
                        "short",
                        "duplicates",
                        "wrong",
                        "unknown",
                    )
                )
            )
            require(values["silent"] == values["controls"])
            item = table["arms"][name] = [values["single"], values["eligible"]]
            if mode == "once":
                item.extend((values["gzip"] + values["hint_bytes"], values["signals"]))
            else:
                item.extend((values["body"], values["messages"]))
        for name, case in study["cases"].items():
            arms = case["arms"] if mode == "once" else case
            table["detail"][name] = {
                k: [v["single"], v["eligible"]] for k, v in arms.items()
            }
    return results


def render():
    blob = kit.build()
    kit.verify(blob)
    data = json.dumps(
        {
            "demo": examples(),
            "market": prices(),
            "lab": displays(),
            "cost": cost.totals(cost.read()),
        },
        separators=(",", ":"),
    )
    require("<" not in data)
    page = (
        TEMPLATE.read_text()
        .replace("@@DATA@@", data)
        .replace("@@KIT@@", feed.b64(blob))
        .replace("@@SHA@@", kit.q.digest(blob))
        .replace("@@SIZE@@", f"{len(blob):,}")
    )
    for key in ("style", "script"):
        body = page.split("<" + key + ">")[1].split("</" + key + ">")[0]
        page = page.replace("@@" + key.upper() + "@@", feed.digest(body))
    require("@@" not in page)
    return page.encode()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--write", action="store_true")
    html = render()
    if parser.parse_args().write:
        require(PAGE.resolve() == PAGE)
        PAGE.write_bytes(html)
    require(PAGE.read_bytes() == html)
    print(PAGE.name, len(html))
