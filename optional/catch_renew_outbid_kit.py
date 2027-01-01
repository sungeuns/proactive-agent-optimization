"""Build the local comparison of overlapping store prices."""

import base64
import json
import sys

from . import catch_renew_outbid as outbid
from . import catch_renew_outbid_mapper as mapper
from .catch_renew_delivery_kit import _zip
from .catch_renew_dispatch import compact, need, sha
from .catch_renew_inbox_kit import ROOT, source

KIT = ROOT / "artifacts/OfferWatch-OneCart.zip"
PAGE = ROOT / "docs/renew-outbid.ko.html"
PREFIX = "examples/renew-outbid/"
SCRIPTS = [
    "offerwatch_renew_outbid" + suffix + ".js" for suffix in ("", "_choice", "_check")
]


def payload():
    obj = outbid.payload()
    need(json.loads(outbid.OUT.read_bytes()) == obj)
    data = {k: obj[k] for k in ("main", "choice")}
    data["mapper"] = [
        {
            "scope": k,
            "settings": r["configured"],
            "carts": [c["shipping"] for c in r["carts"]],
            "micros": r["flatRateMicros"],
        }
        for k, v in mapper.read()["shops"].items()
        for r in v["rows"]
    ]
    return data


def page(data, kit=None):
    text = source(PREFIX + "template.html").decode()
    scripts = [source("tools/" + n).decode() for n in SCRIPTS]
    scripts.append(f"const data = {compact(data)};")
    if kit:
        scripts.append(f'const bundle = "{base64.b64encode(kit).decode()}";')
    scripts.append(source(PREFIX + "ui.js").decode())
    need(all("</script" not in s.lower() for s in scripts))
    need(text.count("@@SCRIPTS@@") == 1)
    return text.replace(
        "@@SCRIPTS@@", "<script>\n" + "\n".join(scripts) + "\n</script>"
    ).encode()


def bundle(data):
    return _zip(
        {
            "시작.ko.md": source("pilot/renew-outbid.ko.md"),
            "실습.html": page(data),
            "비서 연결.ko.md": source("pilot/renew-outbid-mcp.ko.md"),
            "offerwatch_renew_outbid_mcp.cjs": source(
                "tools/offerwatch_renew_outbid_mcp.cjs"
            ),
            "mcp-test.cjs": source("tests/renew-outbid-mcp.cjs"),
            "측정.json": compact(data).encode(),
            "check.cjs": source("tests/renew-outbid-agent.cjs"),
            **{n: source("tools/" + n) for n in SCRIPTS},
        }
    )


def main():
    data = payload()
    archive = bundle(data)
    html = page(data, archive)
    if sys.argv[1:] == ["--write"]:
        KIT.parent.mkdir(exist_ok=True)
        KIT.write_bytes(archive)
        PAGE.write_bytes(html)
    need(PAGE.read_bytes() == html)
    for p in (KIT, ROOT / KIT.name):
        if p.exists():
            need(p.read_bytes() == archive)
    print(KIT.name, len(archive), sha(html))


if __name__ == "__main__":
    main()
