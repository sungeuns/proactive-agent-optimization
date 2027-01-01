"""Embed the immutable, public agent lab in the offline interactive exercise."""

import base64
import re
import sys

from tools import offerwatch_renew_wave as wave
from tools import offerwatch_renew_wave_timing as timing
from tools import offerwatch_renew_wave_woo as woo

from . import catch_renew_wave as study
from . import catch_renew_wave_scale as scale
from .catch_renew_delivery_kit import _zip
from .catch_renew_dispatch import need, sha
from .catch_renew_inbox_kit import ROOT, source

KIT = ROOT / "artifacts/OfferWatch-WaveCheck.zip"
PAGE = "docs/renew-wave.ko.html"


def comparison(mode):
    costs = study.load("first")["bench"]["risk"]["costs"]
    rows = costs[mode][0]["result"]["rows"]
    out = [wave.HEADER]
    for q in costs["cart"]:
        actual = q["result"]
        sku = actual["sku"]
        parts = [
            sku,
            *map(str, rows[sku]),
            str(int(actual["status"] == 201)),
            str(actual.get("total", "")),
        ]
        out.append(",".join(parts))
    raw = ("\n".join(out) + "\n").encode()
    score = wave.audit(raw)
    need(score["count"] == 64 and score["blocked"] == (mode == "blind"))
    return raw


def table():
    runs = scale.compute()["runs"]
    rows = [timing.HEADER]
    for i, run in enumerate(runs.values(), 1):
        for size, values in run.items():
            one = values["one"]
            times = [one["elapsedNs"], one["firstNs"], values["all"]["elapsedNs"]]
            rows.append(
                ",".join([size, str(i), *(str((n + 999) // 1000) for n in times)])
            )
    raw = ("\n".join(rows) + "\n").encode()
    need(
        [x["count"] for x in timing.project(raw) if x["targetInEveryTrial"]] == [32, 64]
    )
    return raw


def engine():
    public = "shop,zone,revision,sku,unit,shipping,fee,stock,held\n" + "".join(
        f"demo,04524,r1,OW-{k},96000,4000,0,1,0\n" for k in "ABCD"
    )
    return {
        "사용법.ko.md": source("pilot/renew-wave.ko.md"),
        "WooCommerce.ko.md": source("pilot/renew-wave-woo.ko.md"),
        "wave.py": source("tools/offerwatch_renew_wave.py"),
        "timing.py": source("tools/offerwatch_renew_wave_timing.py"),
        "woo.py": source("tools/offerwatch_renew_wave_woo.py"),
        "example.csv": wave.EXAMPLE.encode(),
        "missed.csv": comparison("blind"),
        "checked.csv": comparison("all"),
        "public.csv": public.encode(),
        "times.csv": table(),
        **woo.examples(),
    }


def bundle(write=False):
    files = engine()
    html = source(PAGE)
    blob = base64.b64encode(_zip(files))
    page, n = re.subn(
        rb'const kit =\s*"(?:OW_KIT|[a-zA-Z0-9+/=]+)";',
        b'const kit =\n          "' + blob + b'";',
        html,
    )
    need(n == 1)
    if write and html != page:
        (ROOT / PAGE).write_bytes(page)
    need(source(PAGE) == page)
    return _zip({**files, "실습.html": page})


def main():
    write = sys.argv[1:] == ["--write"]
    raw = bundle(write)
    if write:
        KIT.parent.mkdir(exist_ok=True)
        need(KIT.resolve() == KIT)
        if not KIT.exists():
            with KIT.open("xb") as f:
                f.write(raw)
        else:
            need(KIT.read_bytes() == raw)
    paths = [p for p in (KIT, ROOT / KIT.name) if p.exists()]
    need(all(p.read_bytes() == raw for p in paths))
    print(KIT.name, len(raw), sha(raw))


if __name__ == "__main__":
    main()
