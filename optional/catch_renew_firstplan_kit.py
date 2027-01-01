"""Build the local seller calendar and agent trial from an explicit allowlist."""

import json
import sys
from hashlib import sha256

from tools import offerwatch_renew_firstplan as client
from tools import offerwatch_renew_firstplan_queue as queue

from . import catch_renew_firstplan as study
from . import catch_renew_firstplan_field as field
from . import catch_renew_firstplan_floor as floor
from . import catch_renew_firstplan_store as store
from .catch_renew_delivery_kit import _zip
from .catch_renew_inbox_kit import ROOT, source

OUT = ROOT / "artifacts/OfferWatch-FirstPlan.zip"
need = study.need


def encode(obj):
    return (json.dumps(obj, indent=2, ensure_ascii=False) + "\n").encode()


def files():
    main = study.check()
    platform = field.check()
    measured = store.frozen()
    summary = {
        "scope": "Separate isolated stores and historical replays. No human recipients.",
        "browser": main["total"],
        "field": platform["measured"],
        "adapter": platform["adapter"],
        "cart": measured["followup"]["sum"],
        "archive": floor.check()["panels"],
    }
    t = 1900000000
    row = {
        "from": t,
        "freeFrom": 100000,
        "delivery": 5000,
        "coupon": 3000,
        "through": t + 59,
    }
    plan = {
        "store": "trial",
        "asof": t,
        "until": t + 180,
        "steps": [row, row | {"from": t + 120, "freeFrom": 110000}],
    }
    sample = {
        "plan": plan,
        "store": "trial",
        "now": t,
        "watches": [
            {"price": 100000, "prior": 102000, "limit": 100000, "coupon": True}
        ],
    }
    later = {
        "store": "trial",
        "asof": t,
        "until": t + 180,
        "steps": [row | {"freeFrom": 99000, "coupon": 0, "through": 0}],
    }
    example = {
        "plan": later,
        "store": "trial",
        "now": t,
        "watches": [
            {"price": p, "limit": p + extra, "prior": p + 5000, "coupon": False}
            for p, extra in ((104000, 0), (101000, 0), (90000, 3500))
        ],
        "replies": [{"index": 0, "discount": 0, "shipping": 3000}],
    }
    need(queue.choose(**example) == 2 and client.checks(**sample) == client.demo()[0])
    return {
        "README.ko.md": source("pilot/renew-firstplan.ko.md").replace(b"../docs/", b""),
        "renew-firstplan.ko.html": source("docs/renew-firstplan.ko.html"),
        "renew-firstinbox.ko.html": source("docs/renew-firstinbox.ko.html"),
        "Plan.py": source("tools/offerwatch_renew_firstplan.py"),
        "Terms.py": source("tools/offerwatch_renew_firstinbox_terms.py"),
        "Queue.py": source("tools/offerwatch_renew_firstplan_queue.py"),
        "Reader.py": source("optional/catch_renew_firstplan_field_reader.py"),
        "plan.json": encode(plan),
        "agent.html": client.render(plan, "html").encode(),
        "private-example.json": encode(sample),
        "private-queue.json": encode(example),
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
