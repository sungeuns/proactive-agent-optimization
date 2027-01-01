"""Replay seller-published retail dates. Retain only non-identifying aggregates."""

import argparse
import hashlib
import json
import subprocess
import tempfile
from collections import Counter, defaultdict
from pathlib import Path

from . import lantern_terms_groups as groups
from . import nativehistory

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "results/measured/catch-clock-retail.json"
INPUTS = (
    "optional/catch_clock_retail.py",
    "optional/catch_clock_retail.cjs",
    "research/catch-clock-plan.ko.md",
    "tools/catch-clock.js",
    "optional/nativehistory.py",
    "optional/return_history.py",
    "optional/activation_history.py",
    "optional/shift_history.py",
    "optional/shift_history_detail.py",
    "optional/lantern_terms_groups.py",
)


def check(ok):
    if not ok:
        raise ValueError("Invalid store panel")


def files():
    return groups.sources(ROOT / "artifacts")


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def snapshot(path, meta):
    units = nativehistory.Capture()
    when, valid, audit = nativehistory.h.read(path, units)
    check(audit["sha256"] == meta["sha256"] and str(when) == meta["day"])
    stores = {k[:2] for k in valid}
    products = defaultdict(set)
    for key, offer in valid.items():
        if not offer.start <= when <= offer.end:
            continue
        for sku, cost in units[key].items():
            check(cost * 10000 == int(cost * 10000) and 0 < cost * 10000 < 2**53)
            products[(*key[:2], sku)].add(
                (int(cost * 10000), key[-1], str(offer.start), str(offer.end))
            )
    return stores, products


def prepare(name, sources, tmp):
    histories = [defaultdict(list), defaultdict(list)]
    selections = [set(), set()]
    stats = [Counter(), Counter()]
    inputs = []
    for i, (v, path, meta) in enumerate(sources):
        day = meta["day"]
        stores, products = snapshot(path, meta)
        inputs.append([v, day, meta["sha256"], meta["bytes"]])
        for include, history in enumerate(histories):
            counters = stats[include]
            chosen = selections[include]
            now = defaultdict(list)
            for key, records in products.items():
                if i and key not in chosen:
                    continue
                rows = [r for r in records if include or day < r[3]]
                if len(rows) > 1:
                    counters["ambiguous"] += 1
                    continue
                if not rows:
                    continue
                if not i:
                    chosen.add(key)
                now[key[:2]].append([key[2], *rows[0]])
            if not i:
                counters["watch"] = len(chosen)
            for shop in sorted(history if i else now):
                if shop in stores:
                    history[shop].append([day, sorted(now[shop])])
                    counters["rows"] += len(now[shop])
                else:
                    counters["missing"] += 1
    for include, h in enumerate(histories):
        result = tmp / f"{name}-{include}.json"
        result.write_text(
            json.dumps(
                {"days": inputs, "counts": stats[include], "shops": list(h.values())},
                separators=(",", ":"),
            )
        )
    print(name, [dict(d) for d in stats], flush=True)


def period(source, folder):
    import re
    from datetime import date

    result = {}
    filename = re.compile(
        rb",PromoFull\d+-(?:\d+-)?\d+-(20\d{6})-?\d{4,6}(?:\.gz)?\.xml,"
    )
    for path in sorted(folder.glob(source + "-*.csv")):
        size = path.stat().st_size
        check(0 < size < 180_000_000)
        raw = path.read_bytes()
        day = str(date.fromisoformat(max(filename.findall(raw)).decode()))
        v = int(path.stem.split("-")[1])
        result[day] = (
            v,
            path,
            {"day": day, "sha256": hashlib.sha256(raw).hexdigest(), "bytes": size},
        )
    return [result[day] for day in sorted(result)]


def validate_member(row, conditions):
    check(row["events"] >= row["best"] >= 0 and row["events"] >= row["same"] >= 0)
    check(0 <= row["reused"] <= row["events"] and 0 <= row["late"] <= row["events"])
    d = row["details"]
    check(set(d) == {"price", "return", "id", "start", "end", "lowerFirst"})
    for k, r in d.items():
        check(0 <= r["same"] <= r["hits"] <= row["best"] and min(r.values()) >= 0)
        if k in ("start", "end", "lowerFirst"):
            check(r["old"] == r["duplicates"] == 0)
            if conditions == "all":
                check(r["hits"] == row["events"])
    check(
        0 <= row["gained"] <= d["end"]["hits"]
        and 0 <= row["lost"] <= d["start"]["hits"]
    )
    check(d["start"]["hits"] + row["gained"] == d["end"]["hits"] + row["lost"])


def roll(rows):
    out = {}
    for row in rows:
        for key, x in row.items():
            if isinstance(x, dict):
                out[key] = roll([out.get(key, {}), x])
            else:
                check(type(x) is int and x >= 0)
                out[key] = out.get(key, 0) + x
    return out


def reduce_set(series):
    return {
        "n": sum(len(x["0"]["days"]) for x in series.values()),
        "size": sum(sum(day[3] for day in x["0"]["days"]) for x in series.values()),
        "daily": roll([x["0"]["counts"] for x in series.values()]),
        "stores": sum(x["0"]["stores"] for x in series.values()),
        "arms": roll(
            [
                side["arms"]
                for x in series.values()
                for side in x.values()
                if "arms" in side
            ]
        ),
        "support": roll([x["audit"]["groups"] for x in series.values()]),
    }


def assemble(tmp, names):
    from .catch_clock_audit import audit

    series = {}
    for name in names:
        data = json.loads((tmp / f"{name}.full").read_bytes())
        data["audit"] = audit(
            json.loads((tmp / f"{name}-0.json").read_bytes())["shops"],
            data["0"]["arms"]["five"],
        )
        series[name] = data
    return {"series": series, "total": reduce_set(series)}


LABELS = {"netivhased": "netivhased", "good_new": "goodpharm"}


def sources():
    return {
        p: digest(ROOT / p)
        for p in (
            *INPUTS,
            "optional/catch_clock_audit.py",
            "research/catch-clock-choice-plan.ko.md",
            "research/catch-clock-repeat-plan.ko.md",
        )
    }


def validate(obj):
    check(obj["sources"] == sources())
    original = files()
    check(set(original) == set(obj["base"]["series"]))
    check(set(obj["repeat"]["series"]) == set(LABELS))
    calendars = set()
    for tag in ["base", "repeat"]:
        batch = obj[tag]
        check(batch["total"] == reduce_set(batch["series"]))
        for key, s in batch["series"].items():
            d = s["0"]["days"]
            check(d == s["1"]["days"])
            if tag == "base":
                check(
                    d
                    == [
                        [v, r["day"], r["sha256"], r["bytes"]]
                        for v, p, r in original[key]
                    ]
                )
                calendars.update(day[1] for day in d)
            else:
                check(not calendars.intersection(day[1] for day in d))
                check(len(d) == (14 if key == "netivhased" else 12))
            check(sorted({t[1] for t in d}) == [t[1] for t in d])
            for side in ["0", "1"]:
                cell = s[side]
                check(
                    set(cell["arms"])
                    == (
                        {"inclusive"}
                        if side == "1"
                        else {"one", "five", "twenty", "all", "reverse", "lower"}
                        | {f"{n}x{k}" for n in (5, 20, 50, 100) for k in (1, 5)}
                    )
                )
                for name, row in cell["arms"].items():
                    check(row["registered"] == cell["counts"]["watch"])
                    if "x" not in name:
                        check(row["win"] + row["loss"] + row["tie"] == cell["stores"])
                    if name not in {"inclusive", "lower"}:
                        check(row["events"] == cell["arms"]["five"]["events"])
                    validate_member(row, name)
            total = roll(s["audit"]["groups"].values())
            five = s["0"]["arms"]["five"]
            for k in ("events", "gained", "lost"):
                check(total[k] == five[k])
            for k in ("price", "return", "id", "start", "end"):
                check(total[k] == five["details"][k]["hits"])
    check(obj["base"]["total"]["n"] == 76)
    return obj


def score(tmp, names):
    for name in names:
        with (tmp / f"{name}.full").open("wb") as dest:
            subprocess.run(
                ["node", str(ROOT / "optional/catch_clock_retail.cjs"), str(tmp), name],
                check=True,
                stdout=dest,
            )
    return assemble(tmp, names)


def replay():
    with tempfile.TemporaryDirectory() as folder:
        tmp = Path(folder)
        original = files()
        other = {
            n: period(src, ROOT / "artifacts/clock-sample") for n, src in LABELS.items()
        }
        for k, v in {**original, **other}.items():
            prepare(k, v, tmp)
        return validate(
            {
                "sources": sources(),
                "base": score(tmp, original),
                "repeat": score(tmp, other),
            }
        )


def main():
    cli = argparse.ArgumentParser()
    options = cli.add_mutually_exclusive_group()
    options.add_argument("--replay", action="store_true")
    options.add_argument("--measure", action="store_true")
    args = cli.parse_args()
    if args.measure:
        obj = replay()
        OUT.write_text(json.dumps(obj, separators=(",", ":")) + "\n")
    else:
        obj = validate(json.loads(OUT.read_bytes()))
        if args.replay:
            check(obj == replay())
    for key in ("base", "repeat"):
        data = obj[key]["total"]
        v = data["arms"]["five"]
        print(
            key,
            data["n"],
            v["registered"],
            v["events"],
            v["best"],
            [(k, d["hits"], d["same"]) for k, d in v["details"].items()],
        )


if __name__ == "__main__":
    main()
