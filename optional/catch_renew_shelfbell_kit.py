"""Build a network-free merchant and agent trial from the same measured stream."""

import base64
import json
import re
import sys

from .catch_renew_delivery_kit import _zip
from .catch_renew_dispatch import need, sha
from .catch_renew_inbox_kit import ROOT, source
from .catch_renew_shelfbell import load
from .catch_renew_unitbell_kit import engine as previous

KIT = ROOT / "artifacts/OfferWatch-ShelfBell.zip"
PAGE = "docs/renew-shelfbell.ko.html"


def observed(doc):
    # Five selected observations, ordered for the bundled lesson, not a timeline.
    result = []
    rows = doc["rows"]
    for price, free, title in (
        (97000, 3, "할인 전 · 3개 가능"),
        (96000, 0, "할인 중 · 전량 선점"),
        (96000, 1, "할인 중 · 1개 가능"),
        (96000, 2, "할인 중 · 2개 가능"),
        (96000, 0, "다시 전량 선점"),
    ):
        index = -1 if len(result) == 4 else 0
        row = [
            x
            for x in rows
            if x["store"]["free"] == free and x["store"]["unit"] == price
        ][index]
        r = row["store"]
        result.append(
            {
                "label": title,
                "html": r["html"],
                "api": r["api"],
                "seller": json.dumps(r["seller"], separators=(",", ":")),
                "cart": [c["cart"] for c in row["baskets"]],
            }
        )
    return result


def engine():
    files = previous()
    for k in ("sample.csv", "stream.csv", "bands.py", "local.tsv", "local.py"):
        del files[k]
    for name in ("pipe_demo.py", "watch.cjs"):
        files[name] = source("examples/renew-shelfbell/" + name)
    files["compare.py"] = source("tools/offerwatch_renew_shelfbell_compare.py")
    files["shelfbell.php"] = source("tools/offerwatch_renew_shelfbell_woo.php")
    files["사용법.ko.md"] = source("pilot/renew-shelfbell.ko.md")
    data = observed(load("first"))
    files["observations.json"] = json.dumps(
        data, ensure_ascii=False, separators=(",", ":")
    ).encode()
    for file, field in (
        ("sample.html", "html"),
        ("api.json", "api"),
        ("seller.json", "seller"),
    ):
        files[file] = data[1][field].encode()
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
