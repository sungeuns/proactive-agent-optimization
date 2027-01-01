"""Build the offline Korean re-entry lab with its measured controls and CLI."""

import argparse
import hashlib
import json

from tools import lantern_latch_pulse_gap_cli as cli
from tools import lantern_latch_pulse_gap_events as events
from tools import lantern_latch_pulse_local as local
from tools.sale_times import require

from . import lantern_latch_feed as feed
from . import lantern_latch_pulse_gap_allowance as allowance
from . import lantern_latch_pulse_gap_coalesce as coalesce
from . import lantern_latch_pulse_gap_density as density
from . import lantern_latch_pulse_gap_early as early
from . import lantern_latch_pulse_gap_events as study
from . import lantern_latch_pulse_gap_field as field
from . import lantern_latch_pulse_gap_kit as kit
from . import lantern_latch_pulse_gap_market as market
from . import lantern_latch_pulse_gap_market_limit as limits
from . import lantern_latch_pulse_gap_meter_http as http
from . import lantern_latch_pulse_gap_packet as pk
from . import lantern_latch_pulse_gap_poll as poll
from . import lantern_latch_pulse_gap_rhythm as rhythm
from . import lantern_latch_pulse_gap_screen as screen
from . import lantern_latch_pulse_gap_transfer as transfer
from . import lantern_latch_pulse_gap_trigger as trigger

ROOT = kit.ROOT
PAGE = ROOT / "docs/lantern-latch-pulse-gap.ko.html"
TEMPLATE = ROOT / "tools/lantern_latch_pulse_gap_template.html"


def example():
    """Use the same ordered totals as the bundled seller exports."""
    rows = []
    previous = 0
    for raw in cli.examples():
        at, prices, _, identity = local._read(raw)
        if not rows:
            keys, first = sorted(prices), identity
        require(at > previous and sorted(prices) == keys and identity == first)
        rows.append([prices[k] for k in keys])
        previous = at
    require(2 <= len(rows) <= 33)
    return rows


def journal():
    """Use the real publisher to isolate what the independent row count detects."""
    sheets = list(cli.examples())
    raw = cli.example_changes()
    header, *edits = raw.splitlines()
    require(len(sheets) == 5 and len(edits) == 6)
    # In both loss cases prices still connect, including at the close. Renumber
    # the remaining records so only the independent count reveals this omission.
    rest = [line.split(b",", 1)[1] for line in edits if b",BOOK," not in line]
    require(len(rest) == 4)
    shortened = (
        b"\n".join(
            [header, *(str(i).encode() + b"," + line for i, line in enumerate(rest, 1))]
        )
        + b"\n"
    )

    def publish(n, rows):
        return events.build("shop", 1, n, sheets[0], rows, sheets[-1])

    complete = publish(len(edits), raw)
    require(complete == cli.gap.build("shop", 1, sheets))
    try:
        publish(len(edits), shortened)
    except ValueError:
        pass
    else:
        raise ValueError("The original journal count must reject missing entries")
    blind = publish(len(rest), shortened)

    def summary(blob):
        doc = json.loads(blob)["doc"]
        return {"through": doc["last"][0], "book": doc["high"]["BOOK"]}

    return {
        "csv": raw.decode("ascii"),
        "complete": summary(complete),
        "blind": summary(blind),
    }


def timing():
    """The weekly timing replay is separate from both the CLI and two-year panel."""
    source = early.read()
    data = {}
    for mode in early.MODES:
        data[mode] = {}
        for budget in early.BUDGETS:
            d = early.totals(source, budget=budget, mode=mode)
            data[mode][budget] = {
                key: d[key]
                for key in (
                    "visits",
                    "episodes",
                    "close",
                    "ended",
                    "sent",
                    "lost",
                    "late",
                )
            }
            data[mode][budget]["arms"] = {
                name: [arm["recovered"], arm["wakes"]]
                for name, arm in d["arms"].items()
                if name != "public_matched"
            }
    return data


def polling():
    """Group requests and item checks use different units. Never sum them."""
    source = poll.read()
    schedules = {}
    for minutes, outage, shifted in poll.CLOCKS:
        d = poll.totals(source, minutes, outage=outage, shifted=shifted)
        guard = d["arms"]["guard"]
        schedules[poll.key(minutes, outage, shifted)] = {
            "requests": d["requests"],
            "failed": d["failed"],
            "updated": d["updated"],
            "unchanged": d["unchanged"],
            "roundtrips": d["roundtrips"],
            "added": guard["push_only"],
            "missed": {
                k: d["arms"][k]["missed"] for k in ("current", "history", "guard")
            },
        }
    base = poll.totals(source)
    return {
        "episodes": base["episodes"],
        "catalogs": base["catalogs"],
        "sent": base["sent"],
        "lost": base["lost"],
        "late": base["late"],
        "wakes": base["arms"]["guard"]["wakes"],
        "schedules": schedules,
    }


def daily_times():
    """Use the same prior observations to choose times for both price views."""
    source = rhythm.read()
    return {
        f"{k}-{'outage' if outage else 'ok'}": rhythm.totals(source, k=k, outage=outage)
        for k in (1, 2, 4)
        for outage in (False, True)
    }


def signals():
    """Keep the earlier years separate and charge all published hints."""
    one, extra, weekly, packed = (
        trigger.read(),
        allowance.read(),
        coalesce.read(),
        pk.read(),
    )
    fields = ("requests", "within3h", "late", "missed")
    result = {}
    for label, years in (("main", trigger.MAIN), ("extra", trigger.EXTRA)):
        a = trigger.totals(one, selected=years)
        b = allowance.totals(extra, selected=years)
        bundles = pk.totals(packed, selected=years)
        require(
            all(
                bundles["hours_1"][k] == a["arms"]["hourly"][k]
                for k in ("requests", "within3h")
            )
        )
        require(all(a[key] == b[key] for key in trigger.COUNTS))
        modes = {}
        for name, (seconds, outage) in trigger.MODES.items():
            first, reserve = a["arms"][name], b["arms"][name]
            require(
                first["sent"] == reserve["sent"] and first["lost"] == reserve["lost"]
            )
            require(first["requests"] + reserve["extra"] == reserve["requests"])
            modes[name] = {
                "sent": first["sent"],
                "lost": first["lost"],
                "sent_bytes": first["sent_bytes"],
                "intersection": reserve["intersection"],
                "rows": {
                    key: [arm[k] for k in fields]
                    for key, arm in (
                        ("fixed", a["arms"]["fixed"]),
                        ("public", a["arms"]["public"]),
                        ("hourly", a["arms"]["hourly"]),
                        ("trigger", first),
                        ("reserve", reserve),
                    )
                },
            }
            if (seconds, outage) in coalesce.CHANNELS:
                w = coalesce.totals(
                    weekly,
                    delay=seconds // 60,
                    hold=0,
                    outage=outage,
                    capped=True,
                    selected=years,
                )
                require(w["episodes"] == a["episodes"])
                require(w["sent"] == first["sent"] and w["lost"] == first["lost"])
                modes[name]["rows"]["weekly"] = [w[k] for k in fields]
                modes[name]["weekly_intersection"] = w["both_within3h"]
                modes[name]["packets"] = {
                    minutes: bundles[pk.name(minutes, seconds // 60, outage)]
                    for minutes in pk.WINDOWS
                }
        result[label] = {
            "episodes": a["episodes"],
            "catalogs": a["catalogs"],
            "modes": modes,
        }
    return result


def scope():
    """Independent of the delay controls. Keep the market years separate."""
    retail, grouped, traffic = market.read(), density.read(), http.read()
    limit_data = limits.read()
    observed = {}
    for year in market.YEARS:
        t = market.totals(retail, year)
        hourly, packet = t["arms"]["hours_1"], t["arms"][market.name(60, 0)]
        require(hourly["requests"] == 169 * t["catalogs"])
        # A group with no observed drop emits nothing and only reads at close.
        observed[year] = {
            "catalogs": t["catalogs"],
            "silent": t["silent"],
            "missing": t["missing"],
            "slots": 168 * t["registered"],
            "censored": t["censored"],
            "episodes": t["episodes"],
            "both": packet["both_within3h"],
            "hourly": hourly["within3h"],
            "actions": packet["operations"],
            "missed": packet["missed"],
            "immediate": {
                ("active" if active else "all"): {
                    key: {
                        k: arm[k]
                        for k in (
                            "both_within3h",
                            "within3h",
                            "requests",
                            "sent",
                            "missed",
                            "cap_missed",
                        )
                    }
                    for key, arm in limits.totals(limit_data, year, active)[
                        "arms"
                    ].items()
                    if key.startswith("w0_") and not key.endswith("_call")
                }
                for active in (True, False)
            },
        }
    sizes = {}
    for size in density.SIZES:
        sizes[size] = {}
        for watch in density.WATCH:
            t = density.totals(grouped, size, watch, selected=density.MAIN)
            hourly, packet = t["arms"]["hourly"], t["arms"]["public"]
            sizes[size][watch] = {
                "catalogs": t["catalogs"],
                "watched": t["watched"],
                "episodes": t["episodes"],
                "both": packet["both_within3h"],
                "hourly": hourly["within3h"],
                "requests": hourly["requests"],
                "actions": packet["actions"],
                "skipped": packet["skipped"],
            }
    t = http.totals(traffic, (*http.MAIN, *http.EXTRA))
    require(t["weeks"] == 160)
    wire = {
        key: {k: t["arms"][key][k] for k in ("total", "requests", "sent", "within3h")}
        for key in ("hours_1", "hours_3", "packet", "packet_html")
    }
    return {"retail": observed, "sizes": sizes, "wire": wire}


def payload():
    replay = field.read()
    history = {}
    for days in field.DAYS:
        item = field.totals(replay, days)
        history[days] = {
            key: item[key]
            for key in (
                "episodes",
                "reachable",
                "unreachable",
                "same",
                "same_true",
                "visits",
                "stale",
                "same_no_update",
            )
        }
        history[days]["arms"] = {
            name: [arm[k] for k in ("found", "missed", "reentries", "same_true")]
            for name, arm in item["arms"].items()
            if name != "private"
        }
    outcomes = screen.grade(screen.read())
    require(outcomes["max_gap_ms"] <= 100)
    cases = {}
    for name, rows in {"all": outcomes["arms"], **outcomes["cases"]}.items():
        cases[name] = {}
        for arm, result in rows.items():
            require(
                all(result[k] == 0 for k in ("wrong", "unknown", "late", "duplicates"))
            )
            cases[name][arm] = [
                result[k]
                for k in (
                    "single",
                    "eligible",
                    "unwanted",
                    "controls",
                    "middle_carts",
                    "body",
                )
            ]
    daily = transfer.totals(transfer.read())
    tracked = study.totals(study.read())
    return {
        "rows": example(),
        "journal": journal(),
        "early": timing(),
        "poll": polling(),
        "rhythm": daily_times(),
        "signals": signals(),
        "scope": scope(),
        "tracked": {
            key: tracked[key]
            for key in (
                "daily",
                "found",
                "reachable",
                "missed_intraday",
                "full_rows",
                "event_rows",
            )
        },
        "history": history,
        "cases": cases,
        "daily": {
            key: daily[key]
            for key in (
                "catalogs",
                "direct",
                "recovered",
                "found",
                "reachable",
                "missed_intraday",
            )
        },
    }


def render():
    blob = kit.build()
    kit.verify(blob)
    require(kit.NAME == "OfferWatch-Gap.pyz")
    names = (
        "twin",
        "launch",
        "lantern_latch_feed",
        "lantern_latch_pulse_pool",
        "lantern_latch_pulse_tail",
    )
    js = "\n".join((ROOT / "tools" / (name + ".js")).read_text() for name in names)
    data = json.dumps(payload(), separators=(",", ":"))
    require("</script" not in js.lower() and "<" not in data)
    html = (
        TEMPLATE.read_text()
        .replace("@@DATA@@", data)
        .replace("@@KIT@@", feed.b64(blob))
        .replace("@@SHA@@", hashlib.sha256(blob).hexdigest())
        .replace("@@SIZE@@", f"{len(blob):,}")
        .replace("@@JS@@", js)
    )
    for tag in ("style", "script"):
        body = html.split("<" + tag + ">")[1].split("</" + tag + ">")[0]
        html = html.replace("@@" + tag.upper() + "@@", feed.digest(body))
    require("@@" not in html)
    return html.encode()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--write", action="store_true")
    body = render()
    if parser.parse_args().write:
        require(PAGE.resolve() == PAGE)
        PAGE.write_bytes(body)
    require(PAGE.read_bytes() == body)
    print(PAGE.name, len(body))
