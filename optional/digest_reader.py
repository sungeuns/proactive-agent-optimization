"""Compare controlled digest bodies at the local Gmail mapping. No accounts or delivery."""

import argparse
import base64
import json
import re
import shutil
import subprocess
import tempfile
from collections import Counter
from email import policy
from email.message import EmailMessage
from email.parser import BytesParser
from functools import lru_cache
from pathlib import Path

from pao.core import require
from tools import offer_line, rule_notice, shipping_update

from . import inbox_reader as lab

RESULT = lab.REPORT.with_name("digest-reader.json")
STOP = "2031-06-04T18:04:05Z"
SIZES = (48, 192, 384, 768)
MODES = (
    "sale_line",
    "sale_html",
    "sale_ld",
    "sale_table",
    "sale_shared",
    "ship_line",
    "ship_html",
    "ship_tag",
    "ship_common",
    "ship_text",
    "ship_table",
)
CTES = ("quoted-printable", "base64")
TRIALS = (
    "same",
    "reversed",
    "wrong_price",
    "dup_price",
    "dup_cut",
    "plain_stale",
    "html_stale",
    "stale_end",
    "blank_summary",
    "utf8_front",
    "exact_cap",
    "over_cap",
    "utf8_back",
    "ld_conflict",
)


def code(i):
    return f"LAB-{i:03}"


def plain(mode):
    return mode not in ("sale_ld", "sale_html", "ship_html", "ship_tag", "ship_common")


@lru_cache(maxsize=999)
def item(i):
    return offer_line.parts(code(i), 100000 + i, STOP)


@lru_cache(maxsize=160)
def lines(mode, n):
    """Return the fixed common header, then the individual rows in ascending order."""
    require(mode in MODES and 1 <= n <= 999)
    ids = range(1, n + 1)
    if mode.endswith("_common") or mode == "ship_text":
        doc = {
            "group": "LAB-KR",
            "rev": 2,
            "rule": {"minimum": 100000, "fee": 15000, "before_coupon": True},
            "prices": {code(i): 100000 + i for i in ids},
        }
        raw = rule_notice.render(doc).splitlines()
        if mode == "ship_text":
            raw = [x[3:-4] for x in raw]
        return raw[:2], raw[2:]
    headings = {
        "sale_table": ["SKU,KRW,Ends"],
        "sale_shared": [f"Ends {STOP}", "SKU,KRW"],
        "ship_table": [
            "Group LAB-KR | KR | Revision 2 | Delivery KRW 15000 | Free from KRW 100000 before coupon",
            "SKU,KRW",
        ],
    }
    if mode in headings:
        suffix = "," + STOP if mode == "sale_table" else ""
        return headings[mode], [f"{code(i)},{100000 + i}" + suffix for i in ids]
    if mode.startswith("sale_"):

        def sale(i):
            text = item(i)["line"]
            if mode == "sale_line":
                return text
            return (
                "<p>" + text + "</p>" + (item(i)["script"] if mode == "sale_ld" else "")
            )

        return [], [sale(i) for i in ids]
    rows = [
        shipping_update.html(
            code(i),
            {
                "price": 100000 + i,
                "minimum": 100000,
                "fee": 15000,
                "basis": "before",
                "rev": 2,
            },
            mode == "ship_tag",
        )
        for i in ids
    ]
    return [], [x[3:-4] for x in rows] if mode == "ship_line" else rows


def size(mode, n):
    head, rows = lines(mode, n)
    return sum(len(x.encode()) + 2 for x in head + rows)


def boundary(mode):
    lo, hi = 0, 1000
    while hi - lo > 1:
        mid = (hi + lo) // 2
        if size(mode, mid) <= lab.CAP:
            lo = mid
        else:
            hi = mid
    return lo


def fixture(body, cte, is_plain, alt=None):
    msg = EmailMessage(policy=policy.SMTP)
    msg["Subject"] = "Price alert"
    msg["From"] = "store@example.invalid"
    msg["To"] = "shopper@example.invalid"
    msg.set_content(
        body, subtype="plain" if is_plain else "html", cte=cte, charset="utf-8"
    )
    if alt is not None:
        msg.add_alternative(alt, subtype="html", cte=cte, charset="utf-8")
        msg.set_boundary("digest-reader")
    raw = msg.as_bytes()
    parsed = BytesParser(policy=policy.default).parsebytes(raw)
    require(
        not parsed.defects
        and parsed.get_body(preferencelist=("plain", "html"))
        .get_content()
        .replace("\r\n", "\n")
        == body + "\n"
    )
    return parsed


def specs():
    for mode in MODES:
        last = boundary(mode)
        for n in sorted({*SIZES, last, min(last + 1, 999)}):
            for cte in CTES:
                yield mode, n, cte
    for name in TRIALS:
        for cte in CTES:
            yield name, 48, cte


def exception(name):
    rows = lines("sale_line", 48)[1]
    first = rows[0]
    regular = "\n".join(rows)
    high = regular.replace("100001", "190001")
    stale = regular.replace("100001", "190001") if name == "plain_stale" else regular
    html = "\n".join(lines("sale_html", 48)[1])
    wrong = first.replace("100001", "190001")
    pad = "가" * 6800
    exact = regular + "\n" + "a" * (lab.CAP - size("sale_line", 48) - 2)
    variants = {
        "same": regular,
        "wrong_price": high,
        "reversed": "\n".join(reversed(rows)),
        "dup_price": regular + "\n" + wrong,
        "dup_cut": regular + "\n" + pad + "\n" + wrong,
        "plain_stale": stale,
        "html_stale": regular,
        "stale_end": first.replace(STOP, "2029-01-01T00:00:00Z")
        + "\n"
        + "\n".join(rows[1:]),
        "blank_summary": "48 offers",
        "utf8_front": pad + "\n" + regular,
        "exact_cap": exact,
        "over_cap": exact + "a",
        "utf8_back": regular + "\n" + pad,
        "ld_conflict": "\n".join(lines("sale_ld", 48)[1]).replace(
            '"price":"100001"', '"price":"190001"'
        ),
    }
    alternatives = {
        "blank_summary": html,
        "plain_stale": html,
        "html_stale": html.replace("100001", "190001"),
    }
    return variants[name], alternatives.get(name)


def message(spec):
    mode, n, cte = spec
    if mode in TRIALS:
        body, alt = exception(mode)
        return fixture(body, cte, mode != "ld_conflict", alt)
    head, rows = lines(mode, n)
    return fixture("\n".join(head + rows), cte, plain(mode))


def matched(mode, n, text):
    """A formatting oracle, not a general parser. Count an identical entire row once."""
    head, rows = lines(mode, n)
    have = text.splitlines()
    exact = Counter(have[len(head) :]) if have[: len(head)] == head else {}
    good = [exact.get(x) == 1 for x in rows]
    visible = sum(good)
    if mode in ("sale_ld", "ship_tag"):
        wanted = lines("sale_line" if mode == "sale_ld" else "ship_line", n)[1]
        words = Counter(re.findall(r"<p(?: [^>]+)?>([^<]+)</p>", text))
        visible = sum(words[x] == 1 for x in wanted)
    return {
        "visible": visible,
        "intact": sum(good),
        "positions": [good[0], good[n // 2], good[-1]],
        "ordered": have == head + rows,
    }


def exception_score(name, text):
    """Consider only the first item's public price and end. Never authorise an alert."""
    first = item(1)["line"]
    candidates = re.findall(r"SKU LAB-001 \| KRW (\d+) \| Ends ([0-9TZ:-]+)", text)
    naive = bool(
        candidates and int(candidates[0][0]) <= 100001 and candidates[0][1] == STOP
    )
    # Only recognise the exact single-row template for each of the 48 products.
    # No price or delivery state is looked up by this reader.
    rows = [
        re.fullmatch(r"SKU (LAB-\d{3}) \| KRW ([1-9][0-9]{5}) \| Ends ([0-9TZ:-]+)", x)
        for x in text.splitlines()
    ]
    approved = {code(i) for i in range(1, 49)}
    strict = (
        naive and len(rows) == 48 and all(rows) and {m[1] for m in rows} == approved
    )
    return {
        "line": first in text,
        "count": len(candidates),
        "first": naive,
        "all_rows": strict,
        "consistent_source": name
        not in (
            "plain_stale",
            "html_stale",
            "dup_price",
            "dup_cut",
            "ld_conflict",
            "stale_end",
            "blank_summary",
        ),
        "expected_candidate": name
        not in (
            "plain_stale",
            "html_stale",
            "dup_price",
            "dup_cut",
            "ld_conflict",
            "stale_end",
            "wrong_price",
        ),
    }


def actual_chain(msgs, reader, decoded):
    """Run the pinned body picker and isolated OpenClaw Gmail preset."""

    def call(args, items):
        raw = subprocess.check_output(
            args, input=json.dumps(items).encode(), timeout=100
        )
        return json.loads(raw)

    chosen = call([reader], [lab.payload(m, decoded) for m in msgs])
    meta = call(
        ["node", Path(lab.__file__).with_suffix(".cjs"), shutil.which("openclaw")],
        chosen,
    )
    texts = meta.pop("texts")
    return meta, chosen, texts


def expected_body(msg, decoded):
    data = lab.preferred(msg, decoded)
    if (
        decoded
        and data["body"] == "48 offers\r\n"
        and msg.get_body(preferencelist=("plain",))["Content-Transfer-Encoding"]
        == "base64"
    ):
        # An already-decoded summary consisting entirely of the Base64 alphabet.
        again = base64.b64decode(data["body"])
        return {
            "length": len(again),
            "truncated": False,
            "body": again.decode(errors="replace"),
        }
    return data


def run(reader=None):
    cases = list(specs())
    msgs = [message(s) for s in cases]
    result = {"boundaries": {m: boundary(m) for m in MODES}, "gogcli": lab.GOG}
    reference = json.loads(lab.REPORT.read_bytes())
    meta = {key: reference[key] for key in ("node", "openclaw", "limit", "batches")}
    require(meta["limit"] == lab.CAP and reference["gogcli"] == lab.GOG)
    result.update(meta)
    for label, decoded in (("decoded", True), ("encoded", False)):
        bodies = [expected_body(m, decoded) for m in msgs]
        if reader:
            actual, observed, texts = actual_chain(msgs, reader, decoded)
            require(actual == meta and observed == bodies)
        else:
            texts = [lab.PLAIN + b["body"] for b in bodies]
        records = []
        for (name, n, cte), body, text in zip(cases, bodies, texts, strict=True):
            require(text.rstrip() == (lab.PLAIN + body["body"]).rstrip())
            raw = text.removeprefix(lab.PLAIN).rstrip("\r\n")
            row = {
                "name": name,
                "size": n,
                "cte": cte,
                "bytes": body["length"],
                "cut": body["truncated"],
                "mapped_body_bytes": len(body["body"].encode()),
                "replacement": "�" in body["body"],
            }
            if name in TRIALS:
                row.update(exception_score(name, raw))
            else:
                require(row["bytes"] == size(name, n))
                row.update(matched(name, n, raw))
            records.append(row)
        result[label] = records
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", type=Path)
    parser.add_argument("--measure", action="store_true")
    args = parser.parse_args()
    expected = run()
    require(not args.measure or args.archive)
    if args.archive:
        path = args.archive.resolve(strict=True)
        with tempfile.TemporaryDirectory() as tmp:
            actual = run(lab.exe(path, path.parent, Path(tmp)))
            require(expected == actual)
            if args.measure:
                with RESULT.open("xb") as out:
                    out.write(lab.canonical(actual))
    require(lab.canonical(expected) == RESULT.read_bytes())
    print(
        len(expected["decoded"]),
        "synthetic messages, two transfer representations per message",
    )
    for mode in MODES:
        print(
            mode,
            expected["boundaries"][mode],
            [
                r["intact"]
                for r in expected["decoded"]
                if r["name"] == mode and r["size"] in SIZES and r["cte"] == CTES[0]
            ],
        )


if __name__ == "__main__":
    main()
