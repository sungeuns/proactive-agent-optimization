"""Additional isolated captures on the installed opt-in plugin, with and without edits."""

import json
from pathlib import Path
from unittest.mock import patch

from . import catch_renew_firstbadge_extract_live as lab

PLAN = lab.ROOT / "research/catch-renew-firstbadge-extract-auto-plan.ko.md"
PLUGIN = lab.ROOT / "woocommerce/offerwatch-firstbadge/offerwatch-firstbadge.php"
CASES = ("body", "summary", "rolled", "before", "override", "disabled")
EDITS = ("label", "attribute", "front", "tail")
basic_sources = lab.sources


def sources():
    return basic_sources() | {
        str(p.relative_to(lab.ROOT)): lab.sha(p.read_bytes())
        for p in (Path(__file__).resolve(), PLAN, PLUGIN)
    }


def fixtures():
    pages = {}
    for store, state in enumerate(lab.STATES):
        group = {}
        for name in CASES:
            path = lab.INPUT / f"auto-{store}-{state if name == 'body' else name}.html"
            group[name] = path.read_bytes().decode()
        src = group["body"]
        (m,) = lab.BLOCK.finditer(src)
        lab.need(m[2] == lab.path_label(state) and group["summary"].count(m[0]) == 1)
        labels = '<p class="ow-history">' + m[2] + "</p>"
        attribute = "<p" + m[1] + "></p>"
        for key, value in zip(
            EDITS,
            (labels, attribute, m[0] + lab.ARTICLE, lab.ARTICLE + m[0]),
            strict=True,
        ):
            group[key] = src[: m.start()] + value + src[m.end() :]
        pages.update({f"{state}/{k}": v for k, v in group.items()})
    return pages


if __name__ == "__main__":
    with patch.object(lab, "fixtures", fixtures), patch.object(lab, "sources", sources):
        doc = lab.capture()
    payload = (
        json.dumps(doc, ensure_ascii=False, separators=(",", ":")) + "\n"
    ).encode()
    output = lab.WORK / (lab.sha(payload) + ".json")
    output.write_bytes(payload)
    print(output.relative_to(lab.ROOT))
