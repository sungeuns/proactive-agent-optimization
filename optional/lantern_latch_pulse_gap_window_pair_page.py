"""Offline comparison of one host, two routes, and the value of seller history."""

import argparse
import json

from tools import lantern_latch_pulse_gap_window_pair_audit as audit
from tools.sale_times import require

from . import lantern_latch_feed as feed
from . import lantern_latch_pulse_gap_window_pair as trial
from . import lantern_latch_pulse_gap_window_pair_hourly as hourly
from . import lantern_latch_pulse_gap_window_pair_market as market
from . import lantern_latch_pulse_gap_window_pair_pace as pace
from . import lantern_latch_pulse_gap_window_pair_pending as pending
from . import lantern_latch_pulse_gap_window_pair_seeds as sweep
from . import lantern_latch_pulse_gap_window_pair_shop as shop
from . import lantern_latch_pulse_gap_window_resume_kit as kit

PAGE = kit.ROOT / "docs" / (trial.STEM + ".ko.html")
SOURCE = kit.ROOT / "tools" / trial.STEM.replace("-", "_")


def datasets():
    doc = trial.read()
    extra = sweep.read()
    results = {}
    for fuel in trial.FUELS:
        table = results[fuel] = {}
        for y in ("all", *sorted(trial.YEARS)):
            years = trial.YEARS if y == "all" else (y,)
            a = trial.totals(doc, fuel, years)
            b = sweep.totals(extra, fuel, years)
            require(a["target"] == b["target"] and a["target"] > 0)
            row = table[y] = {
                k: a[k]
                for k in ("target", "hourly", "three", "selective", "item_weeks")
            }
            row["checks"] = {
                k: b[k] for k in ("pass95", "price95", "count", "all_years")
            }
            row["checks"]["summary"] = b["summary"]["strict"]
            row["checks"]["hits"] = [v["strict"] for v in b["seeds"]]
            row["gaps"] = {}
            for gap, choices in a["gaps"].items():
                panel = row["gaps"][gap] = {}
                for key, d in choices.items():
                    r = d["arms"]["recent"]
                    require(r["primary"] + r["backup"] == r["strict"])
                    require(
                        r["strict"]
                        == choices["single"]["arms"]["recent"]["strict"]
                        + r["gained"]
                        - r["lost"]
                    )
                    panel[key] = {
                        k: r[k]
                        for k in ("strict", "primary", "backup", "gained", "lost")
                    }
                    panel[key].update(
                        {
                            k: d[k]
                            for k in (
                                "oracle",
                                "overlap_ms",
                                "naive_both",
                                "naive_union",
                                "costs",
                            )
                        }
                    )
                    panel[key]["price"] = d["arms"]["price"]["strict"]
    return results


def lab():
    report = shop.grade(shop.read())
    result = {k: report[k] for k in ("methods", "gap_ms", "carts", "panels")}
    result["cases"] = {}
    for name, record in report["cases"].items():
        visible = {k: v["ms"] for k, v in record["screens"].items()}
        result["cases"][name] = {"screens": visible, "eligible": record["eligible"]}
    return result


def other_market():
    data = market.read()
    out = {}
    for label in ("all", *market.MONTHS):
        row = market.totals(data, market.MONTHS if label == "all" else (label,))
        case = row["gaps"]["360"]["independent"]
        out[label] = {
            "target": row["target"],
            "current": case["arms"]["price"]["strict"],
            "history": case["arms"]["recent"]["strict"],
            "single": row["gaps"]["360"]["single"]["arms"]["recent"]["strict"],
            "hourly": row["hourly"],
            "selective": row["selective"],
            "operations": case["costs"]["coord"],
            "status": case["costs"]["status"],
        }
    return out


def batches():
    data = pace.read()
    output = {}
    for fuel in trial.FUELS:
        groups = output[fuel] = {}
        for key in ("all", *sorted(trial.YEARS)):
            years = trial.YEARS if key == "all" else (key,)
            panel = pace.totals(data, fuel, years)
            groups[key] = {}
            for minutes, out in panel["waits"].items():
                groups[key][minutes] = {
                    "pass95": out["pass95"],
                    "price95": out["price95"],
                    "publishes": out["publications"],
                    "device": out["deliveries"],
                    "all_years": out["all_years"],
                    **{
                        name: out["summary"][name]["median"]
                        for name in ("strict", "price", "coord", "gained", "lost")
                    },
                }
    return output


def refresh():
    sparse, fixed = pending.read(), hourly.read()
    results = {}
    for f, periods in pending.SETS.items():
        values = results[f] = {}
        for period in ("all", *periods):
            chosen = periods if period == "all" else (period,)
            row = pending.totals(sparse, f, chosen)
            mid = {k: v["median"] for k, v in row["summary"].items()}
            result = values[period] = {
                name: mid[name]
                for name in (
                    "strict",
                    "full",
                    "direct",
                    "direct_cost",
                    "full_cost",
                    "cost10",
                    "cost5",
                    "cost1",
                    "status",
                    "scan",
                    "fresh",
                    "checks",
                )
            }
            result["max_lost"] = row["summary"]["lost"]["max"]
            result["max_gained"] = row["summary"]["gained"]["max"]
            result["pass"] = row["pass"]
            if f == "spot":
                continue
            alternatives = hourly.totals(fixed, f, chosen)
            for k in ("hourly", "hourly_return"):
                result[k] = {
                    name: alternatives[k]["summary"][name]["median"]
                    for name in ("strict", "coord", "price")
                }
            require(
                result["full"]
                == alternatives["immediate_return"]["summary"]["strict"]["median"]
            )
            require(
                result["full_cost"]
                == alternatives["immediate_return"]["summary"]["coord"]["median"]
            )
            require(
                result["direct"]
                == alternatives["immediate"]["summary"]["strict"]["median"]
            )
            require(
                result["direct_cost"]
                == alternatives["immediate"]["summary"]["coord"]["median"]
            )
    return results


def render():
    record = {
        "data": datasets(),
        "market": other_market(),
        "waits": batches(),
        "refresh": refresh(),
        "lab": lab(),
        "example": audit.EXAMPLE.decode("ascii"),
    }
    html = SOURCE.with_suffix(".html").read_text()
    for marker, body in (
        ("__ENGINE__", SOURCE.with_suffix(".js").read_text()),
        ("__DATA__", json.dumps(record, separators=(",", ":"), ensure_ascii=True)),
        ("__KIT__", feed.b64(kit.build())),
        ("__GUIDE__", feed.b64(kit.GUIDE.read_bytes())),
    ):
        require(html.count(marker) == 1 and "</script" not in body.lower())
        html = html.replace(marker, body)
    for tag in ("style", "script"):
        body = html.split("<" + tag + ">", 1)[1].split("</" + tag + ">", 1)[0]
        html = html.replace("__" + tag.upper() + "__", feed.digest(body))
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
