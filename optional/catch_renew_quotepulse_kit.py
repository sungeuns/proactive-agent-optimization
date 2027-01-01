"""Small reproducible local kit. No third-party code or credentials."""

import io
import sys

from tools import offerwatch_renew_quotepulse as qp

from . import catch_renew_quotepulse_plugin as plug
from . import catch_renew_quotepulse_screen as screen
from .catch_renew_delivery_kit import _zip
from .catch_renew_dispatch import need, sha
from .catch_renew_inbox_kit import ROOT, source

KIT = ROOT / "artifacts/OfferWatch-QuotePulse.zip"


def app():
    return _zip(
        {
            "__main__.py": b"from tools.offerwatch_renew_quotepulse import run\nrun()\n",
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
                )
            },
        }
    )


def lines(items):
    return b"".join(qp.encode(item) + b"\n" for item in items)


def fixtures():
    rows = plug.frozen()["shops"][0]["rows"]
    frames = []
    stream = []
    state = qp.initialize(screen.CONFIG)
    wanted = []
    for i, row in enumerate(rows, 1):
        at = 1798588800000 + i * 10000
        f = screen.frame(row, row["carts"][0], i, at)
        frames.append(f)
        if row["events"]["rule"]:
            stream.append({"now": at - 1000, "dirty": "rule"})
        stream.append({"now": at + 10, "frame": f})
    stream.extend([{"now": at + 20, "cancel": "local"}, {"now": at + 30}])
    for line in stream:
        answer = qp.step(state, qp.encode(line))
        if answer["entered"]:
            wanted.append(answer["rev"])
    need(wanted == [2, 6, 8, 10, 13, 15] and not answer["inbox"])
    raw = lines(frames)
    need(b"\n".join(qp.main(["check"], io.BytesIO(raw))) + b"\n" == raw)
    return {
        "profiles.json": qp.encode(screen.CONFIG),
        "frames.jsonl": raw,
        "demo.jsonl": lines(stream),
    }


def bundle():
    return _zip(
        {
            **fixtures(),
            "QuotePulse.pyz": app(),
            "observer.php": source("tools/offerwatch_renew_quotepulse_hook.php"),
            "실습.html": source("docs/renew-quotepulse.ko.html"),
            "사용법.ko.md": source("pilot/renew-quotepulse.ko.md").replace(
                b"../docs/renew-quotepulse.ko.html", "실습.html".encode()
            ),
        }
    )


if __name__ == "__main__":
    blob = bundle()
    if sys.argv[1:] == ["--write"]:
        with KIT.open("xb") as handle:
            handle.write(blob)
    for file in (KIT, ROOT / KIT.name):
        if file.exists():
            need(file.read_bytes() == blob)
    print(KIT.name, len(blob), sha(blob))
