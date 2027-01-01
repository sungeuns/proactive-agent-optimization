"""Package tested seller exports with a separate, local persistent ledger."""

import base64
import re
import sys

from tools import offerwatch_renew_resume as feed

from . import catch_renew_resume_woo as woo
from .catch_renew_delivery_kit import _zip
from .catch_renew_dispatch import need, sha
from .catch_renew_inbox_kit import ROOT, source

KIT = ROOT / "artifacts/OfferWatch-ResumeCheck.zip"
PAGE = "docs/renew-resume.ko.html"


def sample():
    rows = [feed.u.HEADER]
    for i, amount in enumerate([95000, 101000, 101000, 95000, 96000, 95000], 1):
        rows.append(f"demo,04524,r{i},OW-A,{amount},4000,0,1,{int(i == 3)}")
    raw = ("\n".join(rows) + "\n").encode()
    need(
        feed.compare(raw, 1, 100000)
        == {
            "now": True,
            "previous": False,
            "skip": True,
            "continuous": False,
            "witness": None,
        }
    )
    return raw


def engine():
    records = woo.load()
    woo.compute(records)
    frames = records[0]["frames"]
    exports = {
        f"r{i}.csv": frame["batch"]["csv"].encode() for i, frame in enumerate(frames, 1)
    }
    quote = frames[2]["cart"]["OW-A"]
    need(quote["status"] == 201 and quote["total"] == 100000)
    stock = feed.u.catalog(exports["r3.csv"])[3]["OW-A"][-2:]
    terms = [quote[k] for k in ("unit", "shipping", "fee")] + stock
    return {
        "사용법.ko.md": source("pilot/renew-resume.ko.md"),
        "MCP.ko.md": source("pilot/renew-resume-mcp.ko.md"),
        "WooCommerce.ko.md": source("pilot/renew-resume-woo.ko.md"),
        "woo.php": source("tools/offerwatch_renew_resume_woo.php"),
        "mcp.py": source("tools/offerwatch_renew_resume_mcp.py"),
        "resume.py": source("tools/offerwatch_renew_resume.py"),
        "device.py": source("tools/offerwatch_renew_resume_device.py"),
        "batch.py": source("tools/offerwatch_renew_resume_batch.py"),
        "requested.json": feed.u.pack(["OW-A", "OW-C"]),
        "quotes3.csv": feed.u.render(
            (
                "demo",
                "04524",
                3,
                {
                    k: [
                        *(frames[2]["cart"][k][j] for j in ("unit", "shipping", "fee")),
                        *feed.u.catalog(exports["r3.csv"])[3][k][-2:],
                    ]
                    for k in ("OW-A", "OW-C")
                },
            )
        ),
        "updates.py": source("tools/offerwatch_renew_gather_updates.py"),
        "demo.py": source("examples/renew-resume/demo.py"),
        "example.csv": sample(),
        "quote3.csv": feed.u.render(("demo", "04524", 3, {"OW-A": terms})),
        **{
            f"{mode}.json": feed.u.pack(
                [{"sku": f"OW-{k}", "cap": 100000, "mode": mode} for k in "ACG"]
            )
            for mode in feed.MODES
        },
        **exports,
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
