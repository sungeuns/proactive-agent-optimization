"""Embed local CSV replay, paired measurements and the reproducible CLI."""

import argparse
import json

from tools import lantern_latch_pulse_spare_cli as cli
from tools.sale_times import require

from . import lantern_latch_feed as feed
from . import lantern_latch_pulse_spare_ab as ab
from . import lantern_latch_pulse_spare_ab_screen as encoding
from . import lantern_latch_pulse_spare_field as field
from . import lantern_latch_pulse_spare_kit as kit
from . import lantern_latch_pulse_spare_screen as paired
from . import lantern_latch_pulse_spare_union_screen as followup

ROOT = kit.ROOT
PAGE = ROOT / "docs/lantern-latch-pulse-spare.ko.html"
TEMPLATE = ROOT / "tools/lantern_latch_pulse_spare_template.html"


def compact(group):
    return {k: group[k] for k in ("groups", "episodes", "oracle_found")} | {
        "arms": {
            a: {
                k: row[k]
                for k in (
                    "found",
                    "missed",
                    "early",
                    "attempts",
                    "failures",
                    "bytes",
                    "with64",
                )
            }
            for a, row in group["arms"].items()
        }
    }


def summary(module, keys):
    scores = module.grade(module.read())
    require(scores.get("unknown", 0) == 0 and scores["max_gap"] <= 100)
    require(all(not x.get("unknown", 0) for x in scores["arms"].values()))
    result = {}
    for name, data in scores["arms"].items():
        require(
            data["controls"] == data["silent"] and data["wrong"] == data["late"] == 0
        )
        result[name] = [data[k] for k in keys]
    return result


def payload():
    data, repeat = field.read(), ab.read()
    archive = {}
    for lab, keys in (
        ("sum", tuple(field.PANELS)),
        ("jun", ("jun25",)),
        ("sep", ("sep25",)),
    ):
        for name in field.MASKS:
            for budget in field.BUDGETS:
                group = field.totals(data, name, budget, keys)
                row = compact(group)
                row["matches"] = {
                    metric: field.matched(
                        data, group["arms"]["learned"][metric], metric, name, keys
                    )
                    for metric in ("bytes", "with64")
                }
                archive[f"{lab}_{name}_{budget}"] = row
    test = {}
    for lab, keys in (
        ("sum", tuple(ab.PANELS)),
        ("nov", ("nov25",)),
        ("dec", ("dec25",)),
    ):
        group = ab.totals(repeat, keys)
        test[lab] = compact(group) | {
            "matches": {k: ab.matched(group, k) for k in ("bytes", "with64")}
        }
    columns = ("original_deadline", "eligible", "correct_start", "body")
    return {
        "rows": cli.catalogs(cli.examples())[0],
        "model": data["model"],
        "masks": field.MASKS,
        "market": archive,
        "test": test,
        "encoding": summary(encoding, columns),
        "union": summary(followup, columns),
        "paired": summary(paired, ("single", "eligible", "zero", "duplicates")),
    }


def render():
    blob = kit.build()
    kit.verify(blob)
    data = json.dumps(payload(), separators=(",", ":"))
    names = (
        "twin",
        "launch",
        "lantern_latch_feed",
        "lantern_latch_pulse_pool",
        "lantern_latch_pulse_tail",
        "lantern_latch_pulse_spare",
    )
    js = "\n".join((ROOT / "tools" / (name + ".js")).read_text() for name in names)
    require("</script" not in js.lower() and "<" not in data)
    html = (
        TEMPLATE.read_text()
        .replace("@@DATA@@", data)
        .replace("@@KIT@@", feed.b64(blob))
        .replace("@@SHA@@", field.q.digest(blob))
        .replace("@@SIZE@@", f"{len(blob):,}")
        .replace("@@JS@@", js)
    )
    for key in ("style", "script"):
        body = html.split("<" + key + ">")[1].split("</" + key + ">")[0]
        html = html.replace("@@" + key.upper() + "@@", feed.digest(body))
    require("@@" not in html)
    return html.encode()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--write", action="store_true")
    body = render()
    if parser.parse_args().write:
        require(PAGE.resolve() == PAGE)
        PAGE.write_bytes(body)
    require(PAGE.read_bytes() == body)
    print(PAGE.name, len(body))
