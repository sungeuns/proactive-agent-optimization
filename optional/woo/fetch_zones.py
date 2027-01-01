"""Test text survival in an installed, isolated web_fetch with a synthetic article."""

import argparse
import hashlib
import json
import shutil
import subprocess
from collections import Counter
from pathlib import Path

from tools import zone_brief, zone_offer
from tools.woo_watch import Invalid

from .zones import REPORT as SOURCE

ROOT = Path(__file__).resolve().parents[2]
REPORT = ROOT / "results/fetch-zones.json"
MODES = ("text", "markdown")


def pages():
    """Four paired sources per observation and style, plus deliberate discrepancies."""
    rows = json.loads(SOURCE.read_bytes())["observations"]
    if len(rows) != 30:
        raise ValueError("Unexpected fixture size")
    for i, row in enumerate(rows):
        data = row["public"]
        for style in zone_offer.STYLES:
            plain = zone_offer.render(data, style=style, typed=False)
            typed = zone_offer.render(data, style=style)
            if zone_offer.block(typed) != data:
                raise ValueError("Stale typed source")
            yield i, style, "ordinary", plain
            yield i, style, "embedded", typed
            yield i, style, "visible", zone_brief.add(plain, data)
            yield i, style, "plain_text", "\n".join(zone_brief.lines(data))
    # Different rules in KR and JP. Move one stale line over unchanged prose.
    data = rows[6]["public"]
    brief = zone_brief.lines(data)
    stale = zone_brief.lines(rows[7]["public"])[1]
    if brief[1] == stale:
        raise ValueError("Expected stale KR shipping")
    for style in zone_offer.STYLES:
        html = zone_offer.render(data, style=style, typed=False)
        good = zone_brief.add(html, data)
        damaged = {
            "duplicate": good.replace("</b>", f"</b>\n<p>{brief[1]}</p>"),
            "conflict": good.replace("</b>", f"</b>\n<p>{stale}</p>"),
            "missing": good.replace(f"<p>{brief[2]}</p>", ""),
            "stale": good.replace(brief[1], stale),
        }
        for name, body in damaged.items():
            yield 6, style, name, body


def consistent(text, style):
    """Known article templates only. Reject missing, duplicate or contradictory copy."""
    try:
        terms = zone_brief.extract(text)
    except Invalid:
        return None
    # Compare exact visible sentences, including the coupon basis in the prose.
    expected = [zone_offer.sentence(c, terms[c], style) for c in zone_offer.COUNTRIES]
    actual = [
        s for s in text.splitlines() if s.startswith(("KR ", "JP ", "KR에", "JP에"))
    ]
    if len(actual) != 4 or any(actual.count(s) != 1 for s in expected):
        return None
    return terms


def score(data, style, text):
    """A fixture-specific exact phrase check, not natural language understanding."""
    lines = text.splitlines()
    result = {}
    for c in zone_offer.COUNTRIES:
        phrase = zone_offer.sentence(c, data["zones"][c], style)
        result[c] = lines.count(phrase) == 1
    result["article"] = result["KR"] and result["JP"]
    result["heading"] = f"{data['sku']} · KRW {data['price']:,}" in text
    result["stock"] = ("재고 있음" if style.startswith("ko") else "In stock") in lines
    result["typed_marker"] = "before_coupon" in text or zone_offer.START in text
    try:
        parsed = zone_brief.extract(text)
    except Invalid:
        parsed = None
    result["brief_exact"] = parsed == data["zones"]
    result["brief_wrong"] = parsed is not None and parsed != data["zones"]
    result["cross_checked"] = consistent(text, style) == data["zones"]
    result["plain_exact"] = text == "\n".join(zone_brief.lines(data))
    return result


def count(group):
    rows = json.loads(SOURCE.read_bytes())["observations"]
    scores = {}
    for (index, style, name, body), sample in zip(pages(), group, strict=True):
        if (
            sample["sha256"] != hashlib.sha256(body.encode()).hexdigest()
            or sample["media"]
            != ("text/plain" if name == "plain_text" else "text/html")
            or set(sample["results"]) != set(MODES)
        ):
            raise ValueError("Unpaired article")
        for mode in MODES:
            obs = sample["results"][mode]
            if (
                obs["requests"] != 1
                or obs["truncated"]
                or not 0 < obs["length"] <= 4096
            ):
                raise ValueError("Incomplete read")
            counters = scores.setdefault(name, {}).setdefault(mode, Counter())
            counters.update(score(rows[index]["public"], style, obs["text"]))
            counters["reads"] += 1
    return scores


def run():
    cli = shutil.which("openclaw")
    if not cli:
        raise RuntimeError("The pinned reader must already be installed")
    bodies = [body for _, _, _, body in pages()]
    response = json.loads(
        subprocess.check_output(
            ["node", "optional/fetch_zones.cjs", cli],
            cwd=ROOT,
            input=json.dumps(bodies, ensure_ascii=False).encode(),
            timeout=200,
        )
    )
    response["scores"] = count(response["samples"])
    return response


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--save", action="store_true")
    args = parser.parse_args()
    report = run()
    print(json.dumps(report["scores"], indent=2))
    if args.save:
        REPORT.write_text(
            json.dumps(report, ensure_ascii=False, separators=(",", ":")) + "\n",
            encoding="utf-8",
        )
