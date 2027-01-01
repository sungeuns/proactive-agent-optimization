"""Generate a single offline comparison from the recorded Chrome frames."""

import argparse
import json
from pathlib import Path

from optional import switch, switch_inline
from tools.sale_times import require

HERE = Path(__file__).resolve().parent
OUT = HERE.parent / "docs/switch.ko.html"


def case(c, inline):
    at, end = c["at"], c["end"]
    require(end - at == (4000 if inline else 6000) and c["after"] == 11000)
    target = c["final"][2] if inline else c["fresh"]["final"]
    begin = c["before"][2] if inline else c["before"]
    require(begin and target and target[0] == "X38" and target[1] == "9738")
    rows = {}
    for s in c["screens"]:
        screen = s["screen"]
        require(screen["remaining"] == screen["late"] == 0 and len(screen["runs"]) <= 1)
        seen = None
        if screen["runs"]:
            [(sku, amount, first, last, n)] = screen["runs"]
            require(
                sku == target[0]
                and amount == f"{int(target[2]):,}원"
                and 0 <= first <= last < end - at
                and n > 0
            )
            seen = [first, last]
        rows[s["key"]] = {
            "seen": seen,
            "asked": s["check"]["asked"] - at if s["check"] else None,
            "received": [[i, t - at] for i, t in s["received"]],
        }
    r = c["fresh"]
    pub = c["publications"][1]
    return {
        "old": int(begin[2]),
        "total": int(target[2]),
        "saved": (r["savedAt"] if inline else r["changed"]) - at,
        "read": (r["returned"] if inline else r["acquired"]) - at,
        "cost": r["readMs"] if inline else r["acquired"] - r["readAt"],
        "sent": pub["sent"] - at if pub["docs"] else None,
        "rows": rows,
    }


def study():
    regular = [
        {k: case(v, False) for k, v in shop["cases"].items()}
        for shop in switch.load()["stores"]
    ]
    extra = [
        {c["name"] + "_" + c["mode"]: case(c, True) for c in shop["cases"]}
        for shop in switch_inline.load()["stores"]
    ]
    return {"regular": regular, "extra": extra}


def build():
    data = json.dumps(study(), ensure_ascii=False, separators=(",", ":")).replace(
        "<", "\\u003c"
    )
    common = "\n".join(
        (HERE / name).read_text() for name in ("launch.js", "frontier.js")
    )
    adapter = (
        """const Switch=(()=>{
    const module={exports:{}};
    const require=key=>{
        if(key==="./frontier.js")return Frontier;
        if(key==="./launch.js")return Launch;
        throw Error("Unsupported module");
    };"""
        + (HERE / "switch.cjs").read_text()
        + "\nreturn module.exports;})();"
    )
    js = "\n".join(
        [
            common,
            adapter,
            (HERE / "switch_ui.js").read_text(),
            (HERE / "switch_desk.js").read_text(),
        ]
    )
    require("</script" not in js.lower())
    return (
        (HERE / "switch.html")
        .read_text()
        .replace("{{CSS}}", (HERE / "switch_desk.css").read_text())
        .replace("{{DESK}}", (HERE / "switch_desk.html").read_text())
        .replace("{{DATA}}", data)
        .replace("{{CODE}}", js)
        .encode()
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    raw = build()
    if args.check:
        require(OUT.read_bytes() == raw)
    else:
        OUT.write_bytes(raw)
    print("Switch · 40 offer windows", len(raw))


if __name__ == "__main__":
    main()
