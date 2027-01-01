"""Build the local host exercise and interactive page from the validated evidence."""

import base64
import json
import sys

from . import catch_renew_roster as record
from . import catch_renew_roster_app as build
from .catch_renew_delivery_kit import _zip
from .catch_renew_inbox_kit import source

EX = "examples/renew-roster/"
PAGE = build.ROOT / "docs/renew-roster.ko.html"
KIT = build.APP.with_name("OfferWatch-CartChecks.zip")
APP = KIT.with_suffix(".pyz")


def guarded():
    module = "tools/offerwatch_renew_cartchecks.py"
    return _zip(
        {
            "__main__.py": b"from tools.offerwatch_renew_cartchecks import main\nraise SystemExit(main())\n",
            "tools/__init__.py": b"",
            **{name: source(name) for name in (*build.FILES, module)},
        }
    )


def bundle():
    return _zip(
        {
            APP.name: guarded(),
            "시작.ko.md": source("pilot/renew-roster.ko.md"),
            **{
                name: source(EX + name).replace(
                    build.APP.name.encode(), APP.name.encode()
                )
                for name in ("try.py", "relay.py", "watch.py")
            },
        }
    )


def data():
    stats = record.guarded()
    rows = []
    for arm, keys in [
        ("wake", ["slow", "tick", "signal"]),
        ("retry", ["tight", "loss", "signal"]),
    ]:
        for key in keys:
            s = stats[arm][key]
            rows.append([s["calls"], s["opens"], s["input"], s["left"]])
    return {
        "rows": rows,
        "details": {
            m: [docs["2026-07-28"][key] for key in ("all", "tracked", "checks")]
            for m, docs in stats["sdk"].items()
        },
    }


def screen():
    template = source(EX + "template.html").decode()
    for k, repl in {
        "DATA": json.dumps(data(), separators=(",", ":")),
        "KIT": base64.b64encode(bundle()).decode(),
    }.items():
        token = "__" + k + "__"
        record.need(template.count(token) == 1)
        template = template.replace(token, repl)
    return template.encode()


def main():
    raw, html = bundle(), screen()
    if sys.argv[1:] == ["--write"]:
        KIT.parent.mkdir(exist_ok=True)
        KIT.write_bytes(raw)
        APP.write_bytes(guarded())
        PAGE.write_bytes(html)
    record.need(PAGE.read_bytes() == html)
    print(KIT.name, len(raw), record.sha(raw))


if __name__ == "__main__":
    main()
