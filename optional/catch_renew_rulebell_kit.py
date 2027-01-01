"""Build a network-free merchant and agent trial from the same measured stream."""

import base64
import json
import re
import sys

from .catch_renew_delivery_kit import _zip
from .catch_renew_dispatch import need, sha
from .catch_renew_inbox_kit import ROOT, source
from .catch_renew_rulebell import load
from .catch_renew_twinbell import public
from .catch_renew_unitbell_kit import engine as previous

KIT = ROOT / "artifacts/OfferWatch-RuleBell.zip"
PAGE = "docs/renew-rulebell.ko.html"


def observed(doc):
    # Independent measured states, ordered for comparison, not an event sequence.
    scenes = (
        ("합계 3개까지", "sum3", "separate", 4, [0, 0]),
        ("각 2개까지", "two", "separate", 5, [0, 0]),
        ("Q는 1개까지", "q1", "separate", 4, [0, 0]),
        ("S는 1개까지", "s1", "separate", 4, [0, 0]),
        ("공유 재고 3개 남음", "two", "shared", 5, [1, 1]),
        ("한쪽 모두 선점", "two", "mixed", 5, [5, 0]),
        ("추가 규칙 미상", "unknown", "separate", 4, [0, 0]),
    )
    out = []
    for label, rule, pool, n, hold in scenes:
        (r,) = [
            row["store"]
            for row in doc["rows"]
            if row["request"]["pool"] == pool
            and row["request"]["rule"] == rule
            and row["request"]["stock"] == n
            and row["request"]["hold"] == hold
        ]
        caps = public(r, doc["setup"]["ids"], 96000)
        values = [cart["cart"] for cart in r["carts"]]
        out.append(
            {
                "label": label,
                "rule": rule,
                "seller": r["seller"],
                **caps,
                "cart": values,
            }
        )
    return out


def history(doc):
    # Five direct measurements from the same low-price event, local playback clocks.
    rows = [r for r in doc["rows"] if r["step"][0] == "sumOnly"]
    need(len(rows) == 5)
    start = rows[0]["store"]["after"]
    lines = [
        json.dumps(
            {
                "seq": i,
                "ms": (r["store"]["after"] - start) // 1000,
                "seller": json.loads(r["store"]["seller"]),
            },
            separators=(",", ":"),
        )
        for i, r in enumerate(rows, 1)
    ]
    return ("\n".join(lines) + "\n").encode()


def engine():
    files = previous()
    for k in ("sample.csv", "stream.csv", "bands.py", "local.tsv", "local.py"):
        del files[k]
    for name in ("pipe_demo.py", "watch.cjs"):
        files[name] = source("examples/renew-rulebell/" + name)
    files["compare.py"] = source("tools/offerwatch_renew_twinbell.py")
    files["choices.py"] = source("tools/offerwatch_renew_twinbell_choices.py")
    files["twinbell.php"] = source("tools/offerwatch_renew_twinbell_woo.php")
    files["사용법.ko.md"] = source("pilot/renew-rulebell.ko.md")
    data = observed(load("grid"))
    files["observations.json"] = json.dumps(
        data, ensure_ascii=False, separators=(",", ":")
    ).encode()
    for name in (
        "offerwatch_renew_rulebell_policy.php",
        "offerwatch_renew_rulebell_woo.php",
    ):
        files[name] = source("tools/" + name)
    files["menu.json"] = data[0]["seller"].encode()
    files["check.py"] = source("tools/offerwatch_renew_rulebell.py")
    files["history.jsonl"] = history(load("first"))
    return files


def bundle(write=False):
    files = engine()
    html = source(PAGE)
    literal = (
        files["observations.json"]
        .replace(b"<", rb"\u003c")
        .replace(b">", rb"\u003e")
        .replace(b"&", rb"\u0026")
    )
    data = b"// prettier-ignore\n      const observed = " + literal + b";"
    page, n = re.subn(
        rb"(?:\/\/ prettier-ignore\n      )?const observed = \[.*\];\n",
        lambda _: data + b"\n",
        html,
    )
    need(n == 1)
    blob = base64.b64encode(_zip(files))
    page, n = re.subn(
        rb'const kit =\s*"[a-zA-Z0-9+/=]*";',
        b'const kit =\n        "' + blob + b'";',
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
