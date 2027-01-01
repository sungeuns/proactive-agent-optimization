"""Generate paired seller schedules and run the local OpenClaw tool on loopback only."""

import json
import tempfile
from pathlib import Path
from unittest.mock import patch

from tools import offerwatch_renew_firstplan as application

from . import catch_renew_firstinbox_store as shop
from . import skill_openclaw as package
from .catch_renew_firstbadge_extract_live import sha

ROOT = shop.ROOT
WORK = ROOT / "artifacts/ow-firstplan-field"
PLAN = ROOT / "research/catch-renew-firstplan-field-plan.ko.md"
WORKER = Path(__file__).with_name("catch_renew_firstplan_field.cjs")
FORMATS = ("html", "json")
MODES = ("markdown", "text")
CAPS = (1536, 4096)
PLANS = ("current", "one", "all", "amend")
LANES = ("same", "off", "clock")
LENGTHS = (1, 2, 4, 8, 16, 32)
KEYS = ("freeFrom", "delivery", "coupon", "through")
need = shop.need


def sources():
    paths = (
        PLAN,
        shop.RAW,
        WORKER,
        Path(__file__),
        Path(shop.__file__),
        Path(package.__file__),
    )
    return {str(p.resolve().relative_to(ROOT)): sha(p.read_bytes()) for p in paths}


def stores():
    data = json.loads(shop.RAW.read_bytes())
    for store, zone in zip(data, shop.ZONES, strict=True):
        shop.validate(store, zone)
    return data


def schedule(s, series, at, plan):
    issued = series[at]["at"]
    rules = []
    for i, p in enumerate(series[at:], at):
        terms = dict(zip(KEYS, p["terms"], strict=True))
        if plan == "amend":
            if at < 2 and i == 2:
                terms["freeFrom"] = 96000
            if at < 4 <= i:
                terms["through"] = series[0]["terms"][-1]
            if at < 6 <= i:
                terms["freeFrom"] = 98000
        if rules and all(terms[k] == rules[-1][k] for k in KEYS):
            continue
        rules.append({"from": p["at"], **terms})
        if len(rules) == {"current": 1, "one": 2}.get(plan):
            break
    return {
        "store": f"lab{s}",
        "asof": issued,
        "until": series[-1]["at"] + 60,
        "steps": rules,
    }


def lengthy(n):
    t = 1900000000
    return {
        "store": "lab2",
        "asof": t,
        "until": t + n * 3600,
        "steps": [
            {
                "from": t + i * 3600,
                "freeFrom": 92000 + 1000 * i,
                "delivery": 4000,
                "coupon": 3000,
                "through": t + 200000,
            }
            for i in range(n)
        ],
    }


def prep(path, doc, fmt, mode, cap, lane):
    if lane == "clock":
        path += f"?at={doc['asof']}"
    return {
        "path": path,
        "media": "application/json" if fmt == "json" else "text/html",
        "body": application.render(doc, fmt),
        "mode": mode,
        "cap": cap,
        "live": lane == "off",
    }


def fixtures(data):
    for fmt in FORMATS:
        for mode in MODES:
            for cap in CAPS:
                route = f"/{fmt}/{mode}/{cap}"
                for s, store in enumerate(data):
                    series = [f["public"] for f in store["frames"]]
                    for plan in PLANS:
                        for lane in LANES:
                            address = f"{route}/{s}/{plan}/{lane}"
                            for i in range(len(series)):
                                doc = schedule(s, series, i, plan)
                                yield (
                                    (fmt, mode, cap, s, plan, lane, i),
                                    doc,
                                    prep(address, doc, fmt, mode, cap, lane),
                                )
                for n in LENGTHS:
                    doc = lengthy(n)
                    yield (
                        (fmt, mode, cap, n),
                        doc,
                        prep(f"{route}/length/{n}", doc, fmt, mode, cap, "same"),
                    )


def run():
    WORK.mkdir(parents=True, exist_ok=True)
    pins = sources()
    with tempfile.TemporaryDirectory(dir=WORK) as temp:
        root = Path(temp).resolve()
        inputs = [x[-1] for x in fixtures(stores())]
        (root / "inputs.json").write_text(json.dumps(inputs, ensure_ascii=False))
        with (
            patch.object(package, "SKILL", root),
            patch.object(package, "FILES", ("inputs.json",)),
            patch.object(package, "WORKER", WORKER),
        ):
            measurement = package.measure()
    need(pins == sources())
    data = {"sources": pins, "version": package.VERSION, **measurement}
    raw = (json.dumps(data, separators=(",", ":"), ensure_ascii=False) + "\n").encode()
    where = WORK / (sha(raw) + ".json")
    with where.open("xb") as f:
        f.write(raw)
    print(len(inputs), where.relative_to(ROOT))


if __name__ == "__main__":
    run()
