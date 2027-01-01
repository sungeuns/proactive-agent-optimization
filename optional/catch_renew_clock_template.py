"""Read the native WooCommerce product component and its JSON-LD, not a hosted page."""

import json
import subprocess
import sys
from hashlib import sha256
from pathlib import Path
from unittest.mock import patch

from tools import offerwatch_renew_clock as parts
from tools import offerwatch_renew_clock_page as client

from . import catch_renew_clock_capture as capture
from . import catch_renew_clock_cases as settings

ROOT = capture.ROOT
OUT = ROOT / "results/measured/catch-renew-clock-template.json"


def study(root, mode):
    from .catch_renew_clock_live import lab

    with lab.service(root) as ctx:
        ask, meta, *_ = ctx
        data = ask("shelf", op="clock", **next(settings.stages("246")))
        rows = []
        for sku in settings.SKUS:
            for timed in (False, True):
                page = ask("shelf", op="template", sku=sku, time=timed)
                raw = page["body"] + page["structured"]
                expected = settings.document(data["catalog"][sku], "html", timed)
                blocks = client.Page(raw)
                if blocks.related != 4:
                    raise ValueError("expected four secondary cards")
                result = client.inspect_page(raw, sku)
                if result != parts.compare(
                    expected, settings.document(data["catalog"][sku], "json", True)
                ):
                    raise ValueError("template mismatch")
                rows.append(
                    [
                        sku,
                        timed,
                        blocks.related,
                        len(raw.encode()),
                        sha256(raw.encode()).hexdigest(),
                        result,
                    ]
                )
    return {"versions": meta["versions"], "end": meta["end"], "rows": rows}


def inside():
    from . import catch_renew_clock_live as live

    anchor = "if ($input['op']==='close')"
    extra = Path(__file__).with_suffix(".php").read_text().removeprefix("<?php")
    shelf = live.lab.SHELF.read_text().replace(anchor, extra + anchor)
    import tempfile

    with tempfile.TemporaryDirectory() as d:
        p = Path(d) / "shelf.php"
        p.write_text(shelf)
        with patch.object(live.lab, "SHELF", p), patch.object(live, "study", study):
            live.main("first")


def sources():
    return capture.sources() | {
        k: sha256((ROOT / k).read_bytes()).hexdigest()
        for k in (
            "tools/offerwatch_renew_clock_page.py",
            "optional/catch_renew_clock_template.php",
            "optional/catch_renew_clock_template.py",
        )
    }


def main():
    if sys.argv[1:] == ["--inside"]:
        inside()
        return
    if sys.argv[1:] == ["--capture"]:
        script = (
            (ROOT / capture.SCRIPT)
            .read_text()
            .replace(
                "optional.catch_renew_mirror_live",
                "optional.catch_renew_clock_template",
            )
        )
        before = sources()
        data = json.loads(
            subprocess.check_output(
                ["sh", "-c", script, capture.SCRIPT, "--inside"],
                cwd=ROOT,
                env={"PATH": "/usr/bin:/bin"},
                timeout=150,
            )
        )
        if sources() != before:
            raise ValueError("files changed")
        with OUT.open("x") as handle:
            json.dump(
                {"sources": before, "doc": data}, handle, ensure_ascii=False, indent=2
            )
    doc = json.loads(OUT.read_bytes())
    rows = doc["doc"]["rows"]
    if doc["sources"] != sources() or doc["doc"]["end"] != [0, 0, 0] or len(rows) != 16:
        raise ValueError("invalid audit")
    for i, (k, t, related, n, h, x) in enumerate(rows):
        if not (
            k == settings.SKUS[i // 2]
            and t is bool(i % 2)
            and related == 4
            and n > 2000
            and len(h) == 64
            and ("마감 일치" if t else "Offer에만") in x
        ):
            raise ValueError("time check failed")
    print(
        "Verified",
        len(rows),
        "native product components",
        sha256(OUT.read_bytes()).hexdigest(),
    )


if __name__ == "__main__":
    main()
