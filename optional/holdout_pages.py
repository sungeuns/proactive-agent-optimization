"""Render independently authored HTML with paired, reversible publication changes."""

import ast
import hashlib
import html
from datetime import datetime, timezone
from pathlib import Path

from tools.offer_line import parts
from tools.sale_times import iso

from . import holdout_store_a, holdout_store_b, holdout_store_c

SKU = "OW-42"
MODES = ("html", "offer", "time", "line")
ROUTES = ("source", "excerpt")
LANES = tuple(f"{r}_{m}" for r in ROUTES for m in MODES)
LAYOUTS = tuple(f"{lang}{i + 1}" for i in range(8) for lang in ("K", "E"))
REPLICATION = tuple(f"R{i + 1}" for i in range(8))


def digest(data):
    return hashlib.sha256(data).hexdigest()


def manifest(*, repeat=False):
    here = Path(__file__).parent
    names = ("reader", "store_c") if repeat else ("reader", "store_a", "store_b")
    return {key: digest((here / f"holdout_{key}.py").read_bytes()) for key in names}


def agrees_with_freeze(record, *, repeat=False):
    """Check original byte digests, including the exact pre-lint form used live."""
    files = manifest(repeat=repeat)
    if record == files:
        return True
    for key in files:
        text = Path(__file__).with_name(f"holdout_{key}.py").read_text(encoding="utf8")
        original = text
        if key == "reader":
            original = text.replace("  # noqa: SIM905 - preserve the frozen reader", "")
        if key in ("store_a", "store_b"):
            original = text.replace(
                "from html import escape\n\n_", "from html import escape\n\n\n_"
            )
        if ast.dump(ast.parse(text)) != ast.dump(ast.parse(original)):
            return False
        files[key] = digest(original.encode("utf8"))
    return record == files


def pages(layout, sku, price, until):
    if layout not in LAYOUTS + REPLICATION:
        raise ValueError("Unknown shop")
    module = {"K": holdout_store_a, "E": holdout_store_b, "R": holdout_store_c}[
        layout[0]
    ]
    bits = parts(sku, price, iso(datetime.fromtimestamp(until, timezone.utc)))
    raw = module.render(int(layout[1:]) - 1, sku, price, until)

    def apply(mode):
        page = raw
        for mark, value in (
            ("<!--END_OPEN-->", bits["time_open"] if mode == "time" else ""),
            ("<!--END_CLOSE-->", "</time>" if mode == "time" else ""),
            ("<!--SUMMARY-->", f"<p>{bits['line']}</p>" if mode == "line" else ""),
            ("</head>", (bits["script"] if mode == "offer" else "") + "</head>"),
        ):
            if page.count(mark) != 1:
                raise ValueError("Unpaired insertion")
            page = page.replace(mark, value)
        return page

    return {mode: apply(mode) for mode in MODES}


def predict(doc, sku, excerpt=False):
    from .holdout_reader import read, read_control

    if excerpt:
        doc = "<article>" + html.escape(doc, quote=False) + "</article>"
    observed = read_control(doc, sku) or read(doc, sku)
    if observed is None:
        return None
    price, until = observed
    if type(price) is not int or type(until) is not int:
        raise ValueError("Unexpected reader values")
    return [price, until]
