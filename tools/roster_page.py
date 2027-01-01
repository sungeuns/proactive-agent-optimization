"""Build the standalone Korean Roster exercise from a measured local trial."""

import argparse
import base64
import json
import re
from pathlib import Path

from . import lantern_plugin

ROOT = Path(__file__).resolve().parents[1]
PAGE = ROOT / "docs/roster.ko.html"
DATA = ROOT / "results/measured/roster.json"
LANTERN = ROOT / "results/measured/lantern.json"
SETTINGS = [
    "both",
    "all",
    "last",
    "deny",
    "mixed",
    "overlap",
    "plus",
    "unlisted",
    "email",
    "cap",
    "spent",
    "person",
    "draft",
    "expired",
    "unset",
    "withdrawn",
    "restored",
]
CONTROLS = ["anonymous", "used", "race", "reopen", "remove", "revoke"]
MODES = ("plain", "json", "table", "roster", "direct")


def check(condition):
    if not condition:
        raise ValueError("Invalid Roster preview input")


def number(value):
    return type(value) is int and 0 <= value < 10**12


def sample(row):
    # Reject unexpected fields, free text, external domains or real identifiers.
    check(
        set(row)
        == {
            "profile",
            "origin",
            "label",
            "seq",
            "check",
            "read",
            "until",
            "amount",
            "rows",
            "eligible",
        }
    )
    check(
        row["profile"] == "KR-gla-single-1"
        and row["origin"] == "https://offerwatch.invalid"
    )
    check(row["label"] == "LAB-LIGHTS")
    check(re.fullmatch("[a-f0-9]{32}", row["check"]) and row["amount"] == 10000)
    check(all(number(row[k]) for k in ("seq", "read", "until")))
    check(row["read"] < row["until"] <= row["read"] + 60)
    ids = set()
    check(len(row["rows"]) == 12)
    for n, (pid, sku, path, unit, shipping) in enumerate(row["rows"], 1):
        check(number(pid) and pid > 0 and pid not in ids and sku == f"L-BULK{n:03d}")
        check(
            path == f"/product/light-{n:03d}/"
            and unit == 99400 + 800 * n
            and shipping == 0
        )
        ids.add(pid)
    check(len(row["eligible"]) == 1 and row["eligible"][0] in ids)
    return row


def pair(value):
    check(
        value is None
        or (
            type(value) is list
            and len(value) == 2
            and all(number(v) for v in value)
            and 1 <= value[0] <= 12
        )
    )
    return value


def retry_trials():
    names = [
        "stable",
        "reopen",
        "remove",
        "oneOnly",
        "spent",
        "twice",
        "before",
        "after",
    ]
    raw = json.loads((ROOT / "results/measured/lantern-retry.json").read_text())
    clean = {}
    for t in raw["trials"]:
        name = t["name"]
        check(name in names and name not in clean and number(t["delay"]))
        modes = {}
        for k in ("fresh", "late"):
            m = t["modes"][k]
            fields = ("reads", "carts", "visible")
            check(all(number(m[f]) for f in fields))
            modes[k] = {f: m[f] for f in fields}
            modes[k]["shown"] = pair(m["shown"])
        clean[name] = {
            "name": name,
            "delay": t["delay"],
            "truth": pair(t["truth"]),
            "modes": modes,
        }
    check(set(clean) == set(names))
    return [clean[n] for n in names]


def lantern_trials():
    """Forward only measured public summaries, never user or store inputs."""

    clean = {}
    for row in json.loads(LANTERN.read_text())["trials"]:
        name = row["name"]
        check(name in SETTINGS + CONTROLS and name not in clean)
        check(row["cart"] in ("ready", "coupon_rejected", None))
        check(row["proof"] is None or type(row["proof"]) is bool)
        check(number(row["visible"]) and number(row["reads"]))
        view = {k: row[k] for k in ("name", "cart", "proof", "visible", "reads")}
        view.update({k: pair(row[k]) for k in ("first", "final", "shown", "truth")})
        for status in ("firstStatus", "finalStatus"):
            check(row.get(status) in (None, 200, 404))
            view[status] = row.get(status)
        if name in SETTINGS:
            view["prior"] = pair(row["prior"])
        clean[name] = view
    check(set(clean) == set(SETTINGS + CONTROLS))
    return [clean[n] for n in SETTINGS + CONTROLS]


def model():
    raw = json.loads(DATA.read_text())
    check(len(raw["trials"]) == 12)
    trials = []
    for n, t in enumerate(raw["trials"], 1):
        truth = [n, 89400 + 800 * n]
        check(t["winner"] == n and t["truth"] == truth)
        modes = {}
        for key in MODES:
            m = t["modes"][key]
            shown = m["shown"]
            check(
                shown is None
                or (
                    type(shown) is list
                    and len(shown) == 2
                    and all(number(x) for x in shown)
                )
            )
            check(number(m["visible"]))
            for field in ("bytes", "gzip"):
                check(m[field] is None if key == "direct" else number(m[field]))
            modes[key] = {f: m[f] for f in ("shown", "visible", "bytes", "gzip")}
        trials.append({"winner": n, "truth": truth, "modes": modes})
    return {
        "trials": trials,
        "sample": sample(raw["sample"]),
        "lantern": lantern_trials(),
        "retry": retry_trials(),
    }


def render():
    def read(suffix):
        return (ROOT / f"tools/roster_ui.{suffix}").read_text()

    data = json.dumps(model(), ensure_ascii=False, separators=(",", ":")).replace(
        "<", "\\u003c"
    )
    text = read("html")
    plugin = base64.b64encode(lantern_plugin.package()).decode("ascii")
    for key, value in (
        ("CSS", read("css")),
        ("JS", read("js")),
        ("DATA", data),
        ("LANTERN_ZIP", plugin),
    ):
        token = "{{" + key + "}}"
        check(text.count(token) == 1)
        text = text.replace(token, value)
    return text.encode()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    data = render()
    if (
        PAGE.resolve() != PAGE
        or args.check
        and (not PAGE.is_file() or PAGE.read_bytes() != data)
    ):
        parser.exit(1, "Rebuild with python3 -B -m tools.roster_page\n")
    if not args.check:
        PAGE.write_bytes(data)
    print(PAGE.name, len(data), "bytes")


if __name__ == "__main__":
    main()
