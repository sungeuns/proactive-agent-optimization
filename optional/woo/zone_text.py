"""Follow-up. Three public copies read as text in the pinned OpenClaw web_fetch."""

import hashlib
import re
import shutil
import sys
from pathlib import Path

from tools import zone_brief, zone_offer

from .fresh_buyer import KEYS
from .fresh_origin import process, rpc
from .prices import require
from .reader import CEILING, COUPON, SKU
from .zone_reader import run

MODES = ("price", "page", "region", "region", "known", "brief", "always", "estimate")
LABELS = dict(zip(KEYS, MODES, strict=True)) | {"d": "region_embedded"}


def sources(data, style, order, conflict=False):
    plain = zone_offer.render(data, style=style, order=order, typed=False)
    extra = zone_offer.render(data, style=style, order=order)
    brief = zone_brief.add(plain, data)
    if conflict:
        line = zone_brief.lines(data)[1]
        brief = brief.replace(line, line.replace("적용 전", "적용 후"))
    return [plain, extra, brief]


def start(stack):
    cli = shutil.which("openclaw")
    require(cli is not None, "Install the pinned OpenClaw before this optional trial")
    return stack.enter_context(
        process(["node", "optional/fetch_zones.cjs", cli, "--stream"])
    )


def read(worker, bodies):
    result = rpc(worker, bodies)
    require(
        result["openclaw"] == "2026.12.12" and result["max_chars"] == 4096,
        "Reader changed",
    )
    text = []
    for sample, body in zip(result["samples"], bodies, strict=True):
        row = sample["results"]["text"]
        require(
            sample["sha256"] == hashlib.sha256(body.encode()).hexdigest()
            and row["requests"] == 1
            and not row["truncated"],
            "Incomplete reads",
        )
        text.append(row["text"])
    return {k: text[2 if k in "fh" else int(k == "d")] for k in KEYS}, result


def from_prose(line):
    amounts = re.findall(r"[0-9][0-9,]*", line)
    if len(amounts) == 2:
        a, b = (int(s.replace(",", "")) for s in amounts)
        for fee, minimum in ((a, b), (b, a)):
            for before in (False, True):
                rule = {"fee": fee, "minimum": minimum, "before_coupon": before}
                if any(
                    zone_offer.sentence("KR", rule, s) == line
                    for s in zone_offer.STYLES
                ):
                    return rule
    raise ValueError("Unknown fixture wording")


def parse(text, method):
    if len(text) > 4096:
        raise ValueError("Oversized article")
    rows = [r for r in text.splitlines() if r]
    if method in ("brief", "estimate"):
        doc = zone_brief.checked(text)
        if doc["sku"] != SKU:
            raise ValueError("Wrong synthetic item")
        return doc["price"], doc["zones"]["KR"]
    if len(rows) != 4 or rows[1] not in ("재고 있음", "In stock"):
        raise ValueError("Missing item")
    m = re.fullmatch(r"UTC · KRW ([1-9][0-9]{0,2}(?:,[0-9]{3}){0,2})", rows[0])
    if not m or sorted(r[:2] for r in rows[2:]) != ["JP", "KR"]:
        raise ValueError("Unknown article")
    price = int(m[1].replace(",", ""))
    (line,) = [r for r in rows[2:] if r.startswith("KR")]
    key = {
        "price": None,
        "always": None,
        "region": line,
        "page": rows[2:],
    }
    return price, from_prose(line) if method == "known" else key[method]


def decide(text, method, previous, spent):
    if spent >= 2 and method != "always":
        return None
    try:
        price, key = parse(text, method)
    except ValueError:
        return None
    estimate = price - COUPON
    if (
        method == "estimate"
        and (price if key["before_coupon"] else estimate) < key["minimum"]
    ):
        estimate += key["fee"]
    value = [price, key]
    if estimate <= CEILING and (method == "always" or value != previous):
        return value
    return None


def lifetime(now, deadline):
    remaining = deadline - now - 150
    return min(750, remaining) if remaining >= 350 else None


if __name__ == "__main__":
    run(Path(sys.argv[1]), MODES, decide)
