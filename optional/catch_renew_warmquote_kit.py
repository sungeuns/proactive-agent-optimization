"""Build and verify a local HTML/JSON and schedule lab with aggregate inputs only."""

import json
import sys

from tools import offerwatch_renew_warmquote as w

from . import catch_renew_warmquote_window as window
from .catch_renew_delivery_kit import _zip
from .catch_renew_dispatch import need, sha
from .catch_renew_inbox_kit import ROOT, source

KIT = ROOT / "artifacts/OfferWatch-WarmQuote.zip"


def app():
    return _zip(
        {
            "__main__.py": b"from tools.offerwatch_renew_warmquote import run\nrun()\n",
            "tools/__init__.py": b"",
            **{
                f"tools/offerwatch_renew_{name}.py": source(
                    f"tools/offerwatch_renew_{name}.py"
                )
                for name in (
                    "dailywatch",
                    "offercheck",
                    "offercheck_quote",
                    "quotepulse",
                    "warmquote",
                )
            },
        }
    )


def aggregates():
    raw = source("results/measured/catch-renew-warmquote-demand-bounds.json")
    report = json.loads(raw)
    output = {}
    for name, total, groups in [("basket", 8250, 8233), ("item", 177009, 99522)]:
        rows = report["weekly_totals"][name]["week"]
        content = (
            w.HEADER
            + "\n"
            + "".join(
                ",".join(str(r[k]) for k in w.HEADER.split(",")) + "\n" for r in rows
            )
        ).encode()
        summary = w.compare(content)
        need(summary["requests"] == total and summary["groups"] == groups)
        output[name + ".csv"] = content
    return output


def examples():
    data = window.frozen()
    window.score(data)
    lines = list(window.stream(data))
    need(len(lines) == 21)
    config = window.screen.CONFIG
    state = w.initialize(config, 30)
    results = [w.step(state, w.encode(s)) for s in lines]
    need([r["rev"] for r in results if r["entered"]] == list(range(2, 22, 2)))
    frame = lines[1]["window"]["frame"]
    html = w.markup(frame)
    need(w.extract(html, "html") == frame)
    buckets = (
        b"period,public_group,count\n1,1,40\n1,1,32\n1,2,40\n1,0,16\n2,1,4\n2,0,6\n"
    )
    need(w.compare(w.groups(buckets))["shared"]["carts"] == 25)
    return {
        "profiles.json": w.encode(config),
        "quote.json": w.encode(frame),
        "quote.html": html,
        "windows.jsonl": b"".join(w.encode(v) + b"\n" for v in lines),
        "buckets.csv": buckets,
        "totals.csv": w.groups(buckets) + b"\n",
        **aggregates(),
    }


def bundle():
    return _zip(
        {
            **examples(),
            "WarmQuote.pyz": app(),
            "실습.html": source("docs/renew-warmquote.ko.html"),
            "사용법.ko.md": source("pilot/renew-warmquote.ko.md").replace(
                b"../docs/renew-warmquote.ko.html", "실습.html".encode()
            ),
        }
    )


if __name__ == "__main__":
    blob = bundle()
    if sys.argv[1:] == ["--write"]:
        with KIT.open("xb") as fd:
            fd.write(blob)
    for file in (KIT, ROOT / KIT.name):
        if file.exists():
            need(file.read_bytes() == blob)
    print(KIT.name, len(blob), sha(blob))
