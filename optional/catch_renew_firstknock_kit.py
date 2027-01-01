"""Make a portable local trial for one store or an agent combining private watches."""

import json
import sys
from hashlib import sha256

from tools import offerwatch_renew_firstknock_group as group

from . import catch_renew_firstknock as study
from . import catch_renew_firstknock_stream as stream
from .catch_renew_delivery_kit import _zip
from .catch_renew_inbox_kit import ROOT, source

OUT = ROOT / "artifacts/OfferWatch-FirstKnock.zip"
need = study.need


def encode(obj):
    return (json.dumps(obj, indent=2, ensure_ascii=False) + "\n").encode()


def files():
    data = study.check()
    second = stream.check()
    plugin = "offerwatch-firstknock/offerwatch-firstknock.php"
    calls = study.listener.client.demo()
    need(calls == ["baseline", "wait", "retry", "quiet", "check_cart"])
    summary = {
        "scope": "Separate simulated shops and local browser displays only",
        "markers": data["sales"]["arms"],
        "stream": second["summary"],
        "conditions": {
            "markers": {"opportunities": 10, "controls": 8},
            "stream": {"opportunities": 10, "controls": 6},
        },
        "offlineDemo": calls,
        "groupDemo": group.demo(),
        "orders": 0,
        "externalMessages": 0,
    }
    return {
        "README.ko.md": source("pilot/renew-firstknock.ko.md").replace(
            b"../docs/renew-firstknock.ko.html", b"renew-firstknock.ko.html"
        ),
        "renew-firstknock.ko.html": source("docs/renew-firstknock.ko.html"),
        "watch.json": source("examples/firstknock.json"),
        "wake.json": encode(
            {
                "op": "wake",
                "marker": "k1 " + "a" * 24 + "\n",
                "product_id": 10,
                "previous": None,
                "enabled": True,
            }
        ),
        "Knock.py": source("tools/offerwatch_renew_firstknock.py"),
        "Group.py": source("tools/offerwatch_renew_firstknock_group.py"),
        "Listen.py": source("tools/offerwatch_renew_firstknock_listen.py"),
        "offerwatch-firstknock.zip": _zip({plugin: source("woocommerce/" + plugin)}),
        "observed.json": encode(summary),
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
