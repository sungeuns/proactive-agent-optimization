"""Bundle the local simulator and both sides of the public subscription."""

import json
import sys
from hashlib import sha256

from tools import offerwatch_renew_firstecho_trial as trial

from . import catch_renew_firstecho as study
from . import catch_renew_firstecho_share as shared
from .catch_renew_delivery_kit import _zip
from .catch_renew_inbox_kit import ROOT, source

OUT = ROOT / "artifacts/OfferWatch-FirstEcho.zip"
need = trial.need


def encode(obj):
    return (json.dumps(obj, indent=2, ensure_ascii=False) + "\n").encode()


def files():
    doc = trial.example()
    raw = trial.records.export(doc)
    need(trial.records.read(raw) == doc)
    sample = trial.compare(doc, 1, 100000, 3, [3])
    need(
        [sample["modes"][k]["outcome"] for k in trial.echo.MODES]
        == ["later", "first", "later", "first", "first"]
    )
    prefix = "tools/offerwatch_"
    tools = [
        "catch_origin_mcp",
        "catch_bridge",
        "renew_firstagain",
        "renew_firstagain_cart",
        *("renew_firstwindow" + k for k in ("", "_signal", "_mcp", "_csv")),
        *("renew_firstecho" + k for k in ("", "_public", "_trial", "_http", "_share")),
    ]
    sources = [prefix + tool + ".py" for tool in tools] + [
        prefix + "renew_firstecho_" + key + ".cjs" for key in ("mcp", "host")
    ]
    intro = (
        source("pilot/renew-firstecho.ko.md")
        .replace(b"../docs/", b"")
        .replace(b"../research/catch-renew-firstecho-host.ko.md", b"Host.ko.md")
    )
    host = source("research/catch-renew-firstecho-host.ko.md").splitlines(keepends=True)
    need(b"../tests/" in host[2])
    hint = trial.public.signal.publish(doc)
    return {
        "__main__.py": b"from tools.offerwatch_renew_firstecho_trial import main\nraise SystemExit(main())\n",
        "tools/__init__.py": b"",
        **{p: source(p) for p in sources},
        "README.ko.md": intro,
        "Host.ko.md": b"".join(host[:2] + host[3:]),
        "renew-firstecho.ko.html": source("docs/renew-firstecho.ko.html"),
        "prices.csv": raw,
        "public.json": trial.public.text(hint, "json").encode(),
        "example.html": trial.public.text(hint, "html").encode(),
        "demo.json": encode(sample),
        "observed.json": encode(
            {
                "scope": "Isolated store and HTTP trial with synthetic watches. No human recipients.",
                "cart": study.check()["total"],
                "shared": shared.check()["total"],
            }
        ),
    }


def bundle():
    return _zip(files())


def main():
    if sys.argv[1:] not in ([], ["--write"]):
        raise SystemExit("unexpected arguments")
    data = bundle()
    if sys.argv[1:]:
        OUT.parent.mkdir(exist_ok=True, parents=True)
        with OUT.open("xb") as f:
            f.write(data)
    for path in (OUT, ROOT / OUT.name):
        if path.exists():
            need(path.read_bytes() == data)
    print(OUT.name, len(data), sha256(data).hexdigest())


if __name__ == "__main__":
    main()
