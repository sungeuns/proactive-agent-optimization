"""Build the offline, two-postcode seller preview and browser replay."""

import argparse
import json
from pathlib import Path

from optional import zone, zone_pair, zone_refresh, zone_sparse
from tools.sale_times import require, unique

HERE = Path(__file__).resolve().parent
OUT = HERE.parent / "docs/zone.ko.html"


def data(module):
    require(zone.digest(module.OUT) == module.PIN)
    study = json.loads(module.OUT.read_bytes(), object_pairs_hook=unique)
    require(study["plan"] == zone.digest(module.PLAN))
    require([s["reverse"] for s in study["stores"]] == [False, True])
    for s in study["stores"]:
        require(set(s["cases"]) == set(module.CASES) and s["orders"] == 0)
        yield s["cases"]


def row(t):
    screen = t["screen"]
    require(screen["late"] == screen["remaining"] == 0 and t["replayed"] is True)
    runs = screen["runs"]
    require(len(runs) == int(bool(t["display"])))
    if runs:
        sku, value, a, b, n = runs[0]
        require(
            sku == t["display"]["item"]
            and f"{int(t['display']['total']):,}원" == value
            and n > 0
            and 0 <= a <= b < 3500
        )
    return {
        "checks": t["check"]["items"] if t["check"] else [],
        "seen": [sku, int(t["display"]["total"]), a, b] if runs else None,
    }


def project():
    source = list(data(zone))
    example = source[0]["high"]
    primary = []
    for store in source:
        cases = {}
        for key, c in store.items():
            pairs = {}
            for code in zone.z.POSTCODES:
                screens = {
                    t["id"]: row(t) for t in c["screens"] if t["postcode"] == code
                }
                require(len(screens) == 6)
                pairs[code] = {
                    "rows": [screens[k] for k in zone.METHODS],
                    "quotes": c["truth"][code],
                }
            cases[key] = {
                "zones": c["live"]["zones"],
                "actual": c["current"],
                "areas": pairs,
                "sizes": c["sizes"],
            }
        primary.append(cases)
    extra = []
    for shop in data(zone_refresh):
        cases = {}
        for key, c in shop.items():
            rows = {(t["when"], t["id"]): row(t) for t in c["screens"]}
            require(len(rows) == 4)
            cases[key] = {
                "fees": [
                    v["63122"]["fee"]
                    for v in [c["initial"]["zones"], c["changed"], c["current"]]
                ],
                "quotes": c["truth"],
                "cost": [v["finish"] - v["start"] for v in c["publications"].values()],
                "rows": [
                    rows[(k, m)] for k in ["first", "checked"] for m in ["html", "json"]
                ],
            }
        extra.append(cases)
    dual = []
    for shop in data(zone_pair):
        scenes = {}
        for k, c in shop.items():
            rows = []
            for m in zone_pair.METHODS:
                (t,) = [t for t in c["screens"] if t["id"] == m]
                runs = t["screen"]["runs"]
                require(
                    len(runs) <= 1
                    and t["screen"]["late"] == t["screen"]["remaining"] == 0
                )
                shown = None
                if runs:
                    sku, v, a, b, n = runs[0]
                    (total,) = [r[2] for r in c["truth"] if r[0] == sku]
                    require(v == f"{int(total):,}원")
                    require(0 <= a <= b < 1500 and n >= 2 and b - a >= 200)
                    shown = [sku, a, b]
                rows.append(
                    {"seen": shown, "checks": [q["items"] for q in t["checks"]]}
                )
            scenes[k] = {"fees": zone_pair.CASES[k], "quotes": c["truth"], "rows": rows}
        dual.append(scenes)
    return {
        "primary": primary,
        "dual": dual,
        "sparse": zone_sparse.summary(),
        "extra": extra,
        "example": [example["initial"], example["live"]],
        "order": zone.PRIORITY,
    }


def build():
    payload = json.dumps(project(), ensure_ascii=False, separators=(",", ":")).replace(
        "<", "\\u003c"
    )
    # Embed the same fixed publisher/parser as the CLI. No dynamic code loading.
    common = "\n".join(
        (HERE / f).read_text() for f in ["launch.js", "frontier.js", "bounds.js"]
    )
    lib = (HERE / "zone.cjs").read_text()
    bridge = (
        """const Zone = (() => {
    const module = {exports:{}};
    const require = key => {
      if(key==="./frontier.js")return Frontier;
      if(key==="./bounds.js")return Bounds;
      throw Error("Unsupported module");
    };
    """
        + lib
        + "\nreturn module.exports;})();"
    )
    code = common + "\n" + bridge + "\n" + (HERE / "zone_ui.js").read_text()
    require("</script" not in code.lower())
    return (
        (HERE / "zone.html")
        .read_text()
        .replace("{{DATA}}", payload)
        .replace("{{CODE}}", code)
        .encode()
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    body = build()
    if args.check:
        require(OUT.read_bytes() == body)
    else:
        OUT.write_bytes(body)
    print("Zone · 312 screens", len(body))


if __name__ == "__main__":
    main()
