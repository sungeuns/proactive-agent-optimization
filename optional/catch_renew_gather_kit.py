"""Reproducible offline lab with synthetic, single-zone storefront quotes."""

import base64
import itertools
import json
import re
import sys
from collections import Counter

from tools import offerwatch_renew_gather as timing
from tools import offerwatch_renew_gather_updates as updates

from . import catch_renew_gather as study
from . import catch_renew_gather_lag as lag
from .catch_renew_delivery_kit import _zip
from .catch_renew_dispatch import need, sha
from .catch_renew_inbox_kit import ROOT, source

KIT = ROOT / "artifacts/OfferWatch-Gather.zip"
PAGE = "docs/renew-gather.ko.html"


def snapshots():
    trials = study.load("first")["trials"]
    (row,) = (
        r
        for r in trials
        if (r["scene"], r["format"], r["method"]) == ("add", "html", "early")
    )
    plain, risk = (q["result"]["rows"] for q in row["calls"])
    initial = {k: [97000, 4000, 0, 1, 0] for k in plain}
    need(
        len(plain) == 64
        and [k for k in plain if risk[k] != plain[k]] == list(study.design.CHANGES)
    )
    outputs = [
        updates.render(("demo", "04524", i, rows))
        for i, rows in enumerate((initial, risk, plain), 1)
    ]
    for i, (a, b) in enumerate(itertools.pairwise(outputs), 2):
        need(updates.merge(a, updates.changes(a, b), updates.head(b, i, i + 1), i) == b)
    return {f"r{i}.csv": data for i, data in enumerate(outputs, 1)}


def engine():
    return {
        "사용법.ko.md": source("pilot/renew-gather.ko.md"),
        "gather.py": source("tools/offerwatch_renew_gather.py"),
        "updates.py": source("tools/offerwatch_renew_gather_updates.py"),
        "watch.py": source("tools/offerwatch_renew_choice.py"),
        "demo.py": source("examples/renew-gather/demo.py"),
        "example.csv": timing.EXAMPLE.encode(),
        **snapshots(),
    }


def measurements():
    result = {}
    for key, study_file in (("base", study.OUT), ("lag", lag.OUT)):
        runs = json.loads(study_file.read_bytes())["runs"]
        result[key] = {}
        for fmt in ("all", "html", "json"):
            groups = {}
            for run in runs:
                for k, case in run["cases"].items():
                    scene, kind, m = k.split("-")
                    if scene != "spread" and fmt in ("all", kind):
                        groups.setdefault(m, Counter()).update(case["counts"])
            result[key][fmt] = {
                m: [
                    c[k]
                    for k in (
                        "second",
                        "secondTargets",
                        "secondShown",
                        "secondFaces",
                        "falseDisplay",
                    )
                ]
                for m, c in groups.items()
            }
    return result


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
    evidence = base64.b64encode(
        json.dumps(measurements(), sort_keys=True, separators=(",", ":")).encode()
    )
    page, n = re.subn(
        rb'const records =\s*"(?:OW_RESULTS|[a-zA-Z0-9+/=]+)";',
        b'const records =\n        "' + evidence + b'";',
        page,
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
