"""Reconstruct the quote evidence, merchant audit and offline starter kit."""

import base64
import io
import json
import re
import sys
import zipfile

from . import catch_renew_crossing_kit as paired
from . import catch_renew_honour as core
from . import catch_renew_honour_notice as notice
from . import catch_renew_honour_retry as retry
from . import catch_renew_honour_single as single
from . import catch_renew_honour_woo as woo
from .catch_renew_delivery_kit import _zip
from .catch_renew_inbox_kit import ROOT, source

need = core.need
KIT = ROOT / "artifacts/OfferWatch-Honour.zip"
WEB = ROOT / "docs/renew-honour.ko.html"
EX = "examples/renew-honour/"
CSV = "trial,method,offer_sku,offer_zone,unit,shipping,max_support,start_ms,end_ms,sku,zone,qty,checked_ms,available,shelf_unit,actual_shipping,fees,cart_total"


def ledger():
    woo.verified()
    out = [CSV]
    for i, run in enumerate(woo.read(), 1):
        for case in run["cases"]:
            if len(case["rows"]) == 1:
                continue
            key = f"r{i}_{case['name']}"
            terms = run["terms"]
            for m in woo.ARMS:
                row = next(t for t in case["rows"] if t["arm"] == m)
                line = [
                    key,
                    m,
                    "OA",
                    "04524",
                    96000,
                    4000,
                    1000,
                    0,
                    terms["end"] - terms["start"],
                    row["sku"],
                    row["zone"],
                    row["qty"],
                    row["finished"] - terms["start"],
                    int(row["status"] == 201),
                    row["price"],
                    row["shipping"],
                    row["fee"],
                    (row["bill"] or {}).get("total", 0),
                ]
                out.append(",".join(str(v) for v in line))
    need(len(out) == 113)
    return "\n".join(out) + "\n"


def evidence():
    archive = core.verified()
    stats = core.stats(archive)
    return {
        "main": stats,
        "watch": notice.stats(notice.verified()),
        "retry": retry.summary(retry.verified()),
        "single": single.summary(single.verified()),
        "csv": ledger(),
    }


def screen(data, kit=None):
    text = source(EX + "template.html").decode()
    if kit is None:
        text = re.sub(r"<footer>.*?</footer>", "", text, flags=re.DOTALL)
        text = text.replace('id="kit"', 'id="kit" hidden disabled')
        need("href=" not in text)
    raw = json.dumps(data, separators=(",", ":")).replace("<", r"\u003c")
    blob = base64.b64encode(kit or b"").decode()
    for k, s in {
        "DATA": f'const data = {raw};\nconst bundle = "{blob}";',
        "AUDIT": source("tools/offerwatch_renew_honour_compare.js").decode(),
        "CLIENT": source(EX + "ui.js").decode(),
    }.items():
        marker = "/* " + k + " */"
        need(text.count(marker) == 1 and "</script" not in s.lower())
        text = text.replace(marker, s)
    return text.encode()


def bundle(data):
    raw = paired.bundle(paired.evidence())
    with zipfile.ZipFile(io.BytesIO(raw)) as base:
        names = {"시작.ko.md": "가격표.ko.md", "실습.html": "가격표.html"}
        files = {names.get(n, n): base.read(n) for n in base.namelist()}
    for name in ("honour", "honour_window", "honour_compare"):
        filename = "offerwatch_renew_" + name + ".js"
        files[filename] = source("tools/" + filename)
    files["carts.csv"] = data["csv"].encode()
    files["시작.ko.md"] = source("pilot/renew-honour.ko.md")
    files["실습.html"] = screen(data)
    files["offer.cjs"] = source(EX + "offer.cjs")
    files["renew-honour-agent.cjs"] = source("tests/renew-honour-agent.cjs")
    return _zip(files)


def main():
    data = evidence()
    kit = bundle(data)
    html = screen(data, kit)
    if sys.argv[1:] == ["--write"]:
        KIT.parent.mkdir(exist_ok=True)
        KIT.write_bytes(kit)
        WEB.write_bytes(html)
    need(WEB.read_bytes() == html)
    for path in (KIT, ROOT / KIT.name):
        if path.exists():
            need(path.read_bytes() == kit)
    print(KIT.name, len(kit), core.sha(kit))


if __name__ == "__main__":
    main()
