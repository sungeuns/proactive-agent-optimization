"""Build a self-contained Korean comparison and an offline wake-policy exercise."""

import argparse
import base64
import hashlib
import json

from tools.bookmark_kit import ROOT, archive, read

from . import lantern_flare as study
from . import lantern_flare_history as old
from . import lantern_flare_scale as batch
from .lantern_porch_page import once

NAME = "OfferWatch-Flare"
HTML = ROOT / "artifacts" / (NAME + ".ko.html")
KIT = ROOT / "artifacts" / (NAME + ".zip")


def projection(records):
    history = {}
    doc = old.load()
    for group, omit in (("all", ()), ("without", ("nov",))):
        totals = old.combine(doc, omit)
        data = {
            name: {k: row[k] for k in ("first", "under60", "under900")}
            | {"cost": old.cost(totals, name)}
            for name, row in totals.items()
            if name in old.ARMS
        }
        data["coverage"] = {
            k: totals["coverage"][k] for k in ("watches", "opportunity")
        }
        history[group] = data
    return {
        "study": {
            name: {
                mode: {k: v[k] for k in ("display", "pages", "ms")}
                for mode, v in row.items()
            }
            for name, row in records.items()
        },
        "totals": study.summary(records),
        "history": history,
        "batch": batch.load(),
    }


def render(data):
    def src(suffix):
        base = "optional" if suffix.startswith("-results") else "docs"
        return read(base + "/lantern-flare" + suffix).decode()

    html = once(src(".ko.html"), '<script defer src="lantern-flare.js"></script>', "")
    head, sep, body = src("-results.fragment.html").partition("</style>")
    if not sep:
        raise ValueError("Incomplete study")
    html = once(html, "</head>", head + sep + "\n</head>")
    html = once(
        html,
        "</header>",
        '<a href="#observations">매장 실측 ↓</a><a href="#history">기록 재생 ↓</a><a href="#scale">10배 경계 ↓</a></header>',
    )
    html = once(html, '<section class="context">', body + '<section class="context">')
    js = (
        src(".js")
        + "\n"
        + once(
            src("-results.js"),
            "__FLARE_DATA__",
            json.dumps(data, separators=(",", ":")),
        )
    )
    if "</script" in js.lower():
        raise ValueError("Unexpected end of script")
    digest = base64.b64encode(hashlib.sha256(js.encode()).digest()).decode("ascii")
    html = once(html, "script-src 'self'", f"script-src 'sha256-{digest}'")
    return once(html, "</body>", "<script>" + js + "</script>\n</body>").encode()


def shop_state(doc):
    # Coupon changes, independent of the agent or its notification results.
    store = {}
    for row in doc["rows"]:
        cap = row["before"]["limit"]
        values = []
        for entry in row["rounds"]:
            if entry["edit"] is not None:
                cap = entry["edit"]["limit"]
            values.append(cap)
        store[row["kind"]] = values
    return store


def build():
    _, records = study.compare()
    web = render(projection(records))
    doc = study.repeat()
    signals = {row["kind"]: [r["tick"] for r in row["rounds"]] for row in doc["rows"]}
    reference = {
        case: {
            path: {
                "checks": record["json_" + path]["wake"],
                "display": record["json_" + path]["display"],
            }
            for path in study.PATHS
        }
        for case, record in records.items()
    }
    for record in records.values():
        for path in study.PATHS:
            for field in ("display", "wake"):
                study.exact(
                    record["html_" + path][field], record["json_" + path][field]
                )
    files = {
        f: read(f) for f in ("tools/lantern_flare.py", "examples/lantern/flare.py")
    }
    files["START.ko.md"] = read("pilot/lantern-flare.ko.md").replace(b"](../", b"](")
    files["docs/lantern-flare.ko.html"] = web
    for name, values in (
        ("events", signals),
        ("store", shop_state(doc)),
        ("expected", reference),
    ):
        files[name + ".json"] = (json.dumps(values, indent=2) + "\n").encode()
    return web, archive(files, NAME)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    args = parser.add_mutually_exclusive_group()
    args.add_argument("--write", action="store_true")
    args.add_argument("--check", action="store_true")
    options = parser.parse_args()
    for target, data in zip((HTML, KIT), build(), strict=True):
        if options.write:
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)
        if options.check and target.read_bytes() != data:
            raise SystemExit("Regenerate " + target.name)
        print(target.name, len(data), "bytes")
