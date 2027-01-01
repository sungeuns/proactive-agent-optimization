"""Deterministic, offline batch selection and interrupted change feed exercises."""

import json
import sys
from hashlib import sha256

from tools import offerwatch_renew_firstfleet_replay as replay

from . import catch_renew_firstfleet as study
from . import catch_renew_firstfleet_history as history
from . import catch_renew_firstfleet_stream as stream
from .catch_renew_delivery_kit import _zip
from .catch_renew_inbox_kit import ROOT, source

OUT = ROOT / "artifacts/OfferWatch-FirstFleet.zip"
trial = replay.trial
need = trial.need


def encode(obj):
    return (json.dumps(obj, indent=2, ensure_ascii=False) + "\n").encode()


def files():
    raw = trial.example()
    extended = raw.replace(b"1900000120", b"1900003600")
    h = trial.read(raw)
    pg = trial.public.groups("trial", trial.publish(h), 100)["0"]
    hist = history.frozen()["all"]["long"]["1"]
    observed = stream.check()["total"]
    need(
        hist["deltaPages"] == observed["gets"]
        and hist["deltaRows"] == observed["steadyChanges"] + observed["matched"]
    )
    prefix = "tools/offerwatch_renew_"
    names = [
        "firstagain",
        "firstagain_cart",
        "firstwindow",
        "firstwindow_signal",
        "firstecho_public",
        *(
            "firstfleet" + k
            for k in ("", "_cart", "_http", "_public", "_trial", "_stream", "_replay")
        ),
    ]
    sources = [prefix + k + ".py" for k in names]
    return {
        "__main__.py": b"from tools.offerwatch_renew_firstfleet_replay import main\nraise SystemExit(main())\n",
        "tools/__init__.py": b"",
        **{p: source(p) for p in sources},
        "README.ko.md": source("pilot/renew-firstfleet.ko.md").replace(
            b"../docs/", b""
        ),
        "renew-firstfleet.ko.html": source("docs/renew-firstfleet.ko.html"),
        "prices.csv": raw,
        "long.csv": extended,
        "public.json": trial.public.text(pg, "json").encode(),
        "example.html": trial.public.text(pg, "html").encode(),
        "demo.json": encode(trial.compare(h, 256, "mixed", 300, 100000)),
        "observed.json": encode(
            {
                "scope": "Local lab and historical replay. The comparison baseline is modeled. No human recipients.",
                "cart": study.check()["total"],
                "stream": observed,
                "modeledBatchRequests": hist["batches"],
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
