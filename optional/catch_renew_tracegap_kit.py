"""Offline repair using four synthetic SKUs with captured guest cart quotes."""

import base64
import re
import sys

from tools import offerwatch_renew_resume as feed
from tools import offerwatch_renew_tracegap as gaps

from . import catch_renew_resume as experiment
from . import catch_renew_tracegap_cases as design
from .catch_renew_delivery_kit import _zip
from .catch_renew_dispatch import need, sha
from .catch_renew_inbox_kit import ROOT, source

KIT = ROOT / "artifacts/OfferWatch-GapCheck.zip"
PAGE = "docs/renew-tracegap.ko.html"


def engine():
    bench = experiment.load("first")["bench"]
    records = [r["board"]["result"]["rows"] for r in bench]
    modes, archive = design.mask("partial", records)
    keys = ["OW-" + k for k in "ACFG"]
    journal = {k: modes[k] for k in keys}
    complete = {
        k: [h[0], *(archive[k, r] for r in range(2, 6)), h[-1]]
        for k, h in journal.items()
    }
    before = gaps.audit(journal, 100000)
    after, asked = gaps.recover(journal, complete)
    need([i["status"] for i in before] == ["hold", "hold", "hold", "yes"])
    need(after == complete and asked == [[("OW-A", 2), ("OW-C", 3), ("OW-F", 5)]])
    cart = {x["result"]["sku"]: x["result"] for x in bench[-1]["cart"]}
    quote = {
        k: [*(cart[k][f] for f in ("unit", "shipping", "fee")), *records[-1][k][-2:]]
        for k in keys
    }
    need(
        all(
            cart[k]["status"] == 201 and cart[k]["total"] == sum(quote[k][:3]) == 100000
            for k in keys
        )
    )

    def frame(n):
        return feed.u.render(("demo", "04524", n, {k: records[n - 1][k] for k in keys}))

    # Frozen capture includes a terminating LF even for a full-size input.
    # The distributable tolerates a 64 KiB source with no space for the LF.
    original = source("tools/offerwatch_renew_tracegap.py")
    line = b'raw = ("\\n".join(lines) + "\\n").encode()'
    need(original.count(line) == 1)
    portable = original.replace(line, b'raw = "\\n".join(lines).encode()').replace(
        b"    return raw\n\n\ndef bounds",
        b'    return raw if len(raw) == LIMIT else raw + b"\\n"\n\n\ndef bounds',
    )
    return {
        "사용법.ko.md": source("pilot/renew-tracegap.ko.md"),
        "MCP.ko.md": source("pilot/renew-resume-mcp.ko.md"),
        "Hooks.ko.md": source("pilot/renew-tracegap-woo.ko.md"),
        "hooks.php": source("tools/offerwatch_renew_tracegap_woo.php"),
        "gaps.py": portable,
        "order.py": source("tools/offerwatch_renew_tracegap_order.py"),
        "board.py": source("tools/offerwatch_renew_tracegap_board.py"),
        "mcp.py": source("tools/offerwatch_renew_resume_mcp.py"),
        "resume.py": source("tools/offerwatch_renew_resume.py"),
        "device.py": source("tools/offerwatch_renew_resume_device.py"),
        "batch.py": source("tools/offerwatch_renew_resume_batch.py"),
        "updates.py": source("tools/offerwatch_renew_gather_updates.py"),
        "demo.py": source("examples/renew-tracegap/demo.py"),
        "example.csv": source("examples/renew-tracegap/example.csv"),
        "journal.csv": gaps.render(journal),
        "archive.csv": gaps.render(complete),
        "first.csv": frame(1),
        "current.csv": frame(6),
        "quote.csv": feed.u.render(("demo", "04524", 6, quote)),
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
