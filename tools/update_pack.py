"""Build an offline one-SKU change feed from a verified, append-only test history."""

import argparse
import io
import re
import zipfile
from datetime import datetime
from pathlib import Path

from .offer_updates import ATOM, alternate, article, feed, listing, notice, path
from .woo_list import SKU
from .woo_watch import Invalid, load

# A simple Korean test store. Only canonical public HTTPS roots with a fixed path.
LABEL = r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?"
BASE = re.compile(rf"https://(?:{LABEL}\.)+[a-z]{{2,63}}/(?:[a-zA-Z0-9_-]+/)+")
FIELDS = {"at", "price", "fee", "minimum", "before_coupon", "test_total"}


def fixture(data):
    if (
        type(data) is not dict
        or set(data) != {"root", "sku", "checks"}
        or type(data["root"]) is not str
        or len(data["root"]) > 256
        or not BASE.fullmatch(data["root"])
        or type(data["sku"]) is not str
        or not SKU.fullmatch(data["sku"])
        or type(data["checks"]) is not list
        or not 1 <= len(data["checks"]) <= 500
    ):
        raise Invalid(
            "Expected a public HTTPS directory, one SKU and 1 to 500 public test checks"
        )
    rows = []
    last = 0
    for index, check in enumerate(data["checks"], 1):
        if (
            type(check) is not dict
            or set(check) != FIELDS
            or type(check["before_coupon"]) is not bool
            or not all(
                type(check[k]) is int and 0 < check[k] < 10**9
                for k in ("price", "fee", "minimum", "test_total")
            )
            or check["price"] <= 10000
            or type(check["at"]) is not str
            or not re.fullmatch(
                r"20[0-9]{2}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z", check["at"]
            )
        ):
            raise Invalid(f"Check {index} has invalid fields")
        try:
            epoch = int(datetime.fromisoformat(check["at"][:-1] + "+00:00").timestamp())
        except ValueError:
            raise Invalid(f"Invalid UTC instant at check {index}") from None
        if epoch <= last:
            raise Invalid("UTC times must increase")
        last = epoch
        price = check["price"]
        net = price - 10000
        basis = price if check["before_coupon"] else net
        total = net + (0 if basis >= check["minimum"] else check["fee"])
        if total != check["test_total"]:
            raise Invalid(
                f"Check {index} disagrees with the test cart. No package created"
            )
        terms = {k: check[k] for k in ("fee", "minimum", "before_coupon")}
        if not rows or price != rows[-1]["price"] or terms != rows[-1]["terms"]:
            rows.append(article(data["sku"], price, terms, len(rows) + 1, epoch))
    return rows


def files(data, previous=None):
    rows = fixture(data)
    if previous is not None:
        fixture(previous)
        if (
            any(data[k] != previous[k] for k in ("root", "sku"))
            or data["checks"][: len(previous["checks"])] != previous["checks"]
        ):
            raise Invalid("Previous public history changed")
    base = data["root"]
    newest = rows[-1]
    output = {
        "index.html": listing(base, newest, "event").replace(
            "</head>", alternate("atom.xml", ATOM) + "</head>"
        ),
        "product.html": listing(base, newest, "html_event"),
        "rss.xml": feed(base, rows[::-1], "event"),
        "atom.xml": feed(base, rows[::-1], "atom"),
    }
    for row in rows:
        output[path(row)] = notice(row, "../product.html")
    return output


def package(data, previous=None):
    output = files(data, previous)
    stream = io.BytesIO()
    with zipfile.ZipFile(stream, "w") as z:
        for name, body in sorted(output.items()):
            info = zipfile.ZipInfo(name, date_time=(2026, 1, 1, 0, 0, 0))
            info.create_system = 3
            info.external_attr = 0o100644 << 16
            z.writestr(info, body.encode())
    return stream.getvalue()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--previous", type=Path)
    args = parser.parse_args()
    try:
        data = load(args.source)
        prior = load(args.previous) if args.previous else None
        if args.previous and prior is None:
            raise Invalid("Missing previous history")
        result = package(data, prior)
        with args.output.open("xb") as out:
            out.write(result)
        print(f"{len(fixture(data))} public changes. Local archive only.")
    except (Invalid, OSError) as exc:
        parser.error(str(exc))
