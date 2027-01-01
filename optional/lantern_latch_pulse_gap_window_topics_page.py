"""Rebuild the offline topic picker with measurement records and runnable examples."""

import argparse
import json

from tools.sale_times import require

from . import lantern_latch_feed as feed
from . import lantern_latch_pulse_gap_window_audience as audience
from . import lantern_latch_pulse_gap_window_ceiling as ceiling
from . import lantern_latch_pulse_gap_window_fan as fan
from . import lantern_latch_pulse_gap_window_fuel as fuel
from . import lantern_latch_pulse_gap_window_group as group
from . import lantern_latch_pulse_gap_window_matched as matched
from . import lantern_latch_pulse_gap_window_resume_kit as resume
from . import lantern_latch_pulse_gap_window_resume_shop as live
from . import lantern_latch_pulse_gap_window_return as outages
from . import lantern_latch_pulse_gap_window_return_cursor as cursor
from . import lantern_latch_pulse_gap_window_stagger as stagger
from . import lantern_latch_pulse_gap_window_topics as topics
from . import lantern_latch_pulse_gap_window_topics_kit as kit

PAGE = kit.ROOT / "docs" / (topics.STEM + ".ko.html")
TEMPLATE = kit.ROOT / (kit.SOURCE + ".html")
SCRIPT = kit.ROOT / (kit.SOURCE + ".js")


def datasets():
    output = {}
    results = matched.read()
    for key, source in (("diesel", topics), ("sp95", fuel)):
        doc = source.read()
        output[key] = {"all": topics.totals(doc)}
        for year in sorted(topics.YEARS):
            output[key][year] = topics.totals(doc, (year,))
        for y, row in output[key].items():
            comp = matched.totals(
                results,
                "diesel" if key == "diesel" else "SP95",
                topics.YEARS if y == "all" else (y,),
            )
            require(
                comp["target"] == row["target"]
                and comp["arms"]["B"]["strict"] == row["strict"]
            )
            row["ab"] = comp
    return output


def receipts():
    doc = fan.read()
    result = {}
    for n in fan.SIZES:
        result[n] = {}
        for name in (*fan.KINDS, "late"):
            routes = {}
            for mode in fan.ROUTES:
                r = fan.totals(
                    doc,
                    n,
                    mode,
                    "history_json" if name == "late" else name,
                    name == "late",
                )
                routes[mode] = {
                    k: r[k]
                    for k in (
                        "runs",
                        "targets",
                        "hits",
                        "seller_gets",
                        "seller_pushes",
                        "seller_bytes",
                        "total_bytes",
                        "device_gets",
                        "refresh",
                        "held",
                    )
                }
            result[n][name] = routes
    return result


def overlap():
    data = audience.read()
    selected = tuple(k for k in audience.SOURCES if k != "electronics")
    result = {}
    for name, files in (
        ("all", None),
        ("cosmetics", selected),
        ("electronics", ("electronics",)),
    ):
        result[name] = {}
        for mode in audience.MODES:
            values = {}
            for n in audience.MINUTES:
                r = audience.totals(data, n, mode, False, files)
                values[n] = {
                    k: r[k]
                    for k in (
                        "interests",
                        "groups",
                        "shared",
                        "top_interests",
                        "top_groups",
                        "interests100",
                    )
                }
            result[name][mode] = values
    return result


def agent_counts():
    doc = group.read()
    result = {}
    for key in group.SCOPES:
        full = group.totals(doc, selected=group.YEARS, scope=key)
        result[key] = {
            k: full[k]
            for k in (
                "deliveries",
                "watched_deliveries",
                "useful_deliveries",
                "strict",
                "target",
                "costs",
            )
        }
    return result


def returns():
    """Keep only public counts. Every slice must share the same target."""
    baseline, grouped, spread = outages.read(), cursor.read(), stagger.read()
    upper = ceiling.read()
    result = {}
    for key, fuel_name in (("diesel", "diesel"), ("sp95", "SP95")):
        result[key] = {}
        for year in ("all", *sorted(topics.YEARS)):
            years = topics.YEARS if year == "all" else (year,)
            a = outages.totals(baseline, fuel_name, years)
            b = cursor.totals(grouped, fuel_name, years)
            c = stagger.totals(spread, fuel_name, years)
            best = ceiling.totals(upper, fuel_name, years)
            for field in ("target", "strict", "base", "hourly", "three"):
                require(a[field] == b[field] == c[field])
            rows = {}
            for g, gap in a["gaps"].items():
                q = b["gaps"][g]["strategies"]["recent"]
                require(
                    q["strict"] == gap["arms"]["return"]["strict"]
                    and not q["lost_full"]
                    and not q["new_full"]
                )
                rows[g] = {
                    "checks": gap["checks"],
                    "fresh": q["fresh"],
                    "hold": gap["arms"]["hold"]["strict"],
                    "price": gap["arms"]["price"]["strict"],
                    "hits": q["strict"],
                    "saved": q["recovered"],
                    "lost": q["lost"],
                    "new": q["new"],
                    "full": gap["operations"],
                    "shared": q["shared_work"],
                    "individual": q["device_work"],
                    "pull": q["pull"],
                }
            for g, gap in c["gaps"].items():
                q = gap["arms"]["recent"]
                require(q["strict"] == gap["arms"]["return"]["strict"])
                rows["stagger" + g] = {
                    "checks": gap["checks"],
                    "fresh": gap["fresh"],
                    "hold": gap["arms"]["hold"]["strict"],
                    "price": gap["arms"]["price"]["strict"],
                    "hits": q["strict"],
                    "saved": q["recovered"],
                    "lost": q["lost"],
                    "new": q["new"],
                    "full": gap["costs"]["full"],
                    "individual": gap["costs"]["device_work"],
                    "control": gap["costs"]["control"],
                    "limit": best[g],
                }
            result[key][year] = rows
    return result


def panels():
    results = []
    for measurement in (live.initial(), live.read()):
        report = live.grade(measurement)
        sides = report["arms"]
        results.append(
            {
                "html": sides["current_100"]["timely"],
                "resume": sides["resume_100"]["timely"],
                "target": sides["resume_100"]["eligible"],
                "carts": report["carts"],
                "unknown": sum(s["unknown"] for s in sides.values()),
                "frames": sum(s["frames"] for s in sides.values()),
                "other": sides["current_102"]["accepted"]
                + sides["resume_102"]["accepted"],
            }
        )
    return results


def render():
    demo = kit.cli.example()
    sources = {k: demo[k].decode() for k in ("catalog.csv", "requests.csv")}
    fields = {
        "datasets": datasets(),
        "outages": returns(),
        "panels": panels(),
        "transport": receipts(),
        "audience": overlap(),
        "five": agent_counts(),
        "sample": sources,
    }
    html = TEMPLATE.read_text()
    for key, value in (
        ("__ENGINE__", SCRIPT.read_text()),
        ("__DATA__", json.dumps(fields, separators=(",", ":"), ensure_ascii=True)),
        ("__KIT__", feed.b64(kit.build())),
        ("__MANUAL__", feed.b64(kit.GUIDE.read_bytes())),
        ("__RESUME__", feed.b64(resume.build())),
        ("__RESUMEGUIDE__", feed.b64(resume.GUIDE.read_bytes())),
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
    body = render()
    require(PAGE.resolve() == PAGE)
    if parser.parse_args().write:
        PAGE.write_bytes(body)
    require(PAGE.read_bytes() == body)
    print(PAGE.name, len(body))
