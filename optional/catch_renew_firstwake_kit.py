"""Build a local seller and agent scheduling exercise from an explicit allowlist."""

import json
import sys
from hashlib import sha256

from tools import offerwatch_renew_firstplan as client

from . import catch_renew_firstwake as study
from . import catch_renew_firstwake_field as field
from . import catch_renew_firstwake_field_resident as resident
from . import catch_renew_firstwake_field_wake as wake
from . import catch_renew_firstwake_price as price
from .catch_renew_delivery_kit import _zip
from .catch_renew_inbox_kit import ROOT, source

OUT = ROOT / "artifacts/OfferWatch-FirstWake.zip"
need = study.need


def encode(obj):
    return (json.dumps(obj, indent=2, ensure_ascii=False) + "\n").encode()


def files():
    main = study.check()
    platform = field.check()
    summary = {
        "scope": "Independent isolated tests. OpenClaw quotes were synthetic. No human recipients.",
        "browser": main["total"],
        "openclaw": platform["measured"],
        "burst": platform["burst"],
        "resident": resident.check()["resident"],
        "product": price.check()["total"],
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
    examples = wake.demo()
    return {
        "README.ko.md": source("pilot/renew-firstwake.ko.md").replace(b"../docs/", b""),
        "renew-firstplan.ko.html": source("docs/renew-firstplan.ko.html"),
        "renew-firstinbox.ko.html": source("docs/renew-firstinbox.ko.html"),
        "Plan.py": source("tools/offerwatch_renew_firstplan.py"),
        "Terms.py": source("tools/offerwatch_renew_firstinbox_terms.py"),
        "renew-firstwake.ko.html": source("docs/renew-firstwake.ko.html"),
        "Pulse.py": source("tools/offerwatch_renew_firstwake.py"),
        "Guard.py": source("tools/offerwatch_renew_firstwake_guard.py"),
        "Wake.py": source("optional/catch_renew_firstwake_field_wake.py"),
        "Group.py": source("optional/catch_renew_firstwake_field_group.py"),
        "plan.json": encode(plan),
        "agent.html": client.render(plan, "html").encode(),
        "private-next.json": encode(examples[0]["input"]),
        "private-review.json": encode(examples[2]["input"]),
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
