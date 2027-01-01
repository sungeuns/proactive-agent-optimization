"""Offline body selection and Gmail hook formatting. Synthetic fixtures only."""

import argparse
import base64
import hashlib
import json
import re
import shutil
import subprocess
import tempfile
import zipfile
from collections import Counter
from email import policy
from email.message import EmailMessage
from email.parser import BytesParser
from html import unescape
from itertools import product
from pathlib import Path

from pao.core import require

ROOT = Path(__file__).resolve().parents[1]
REPORT = ROOT / "results/inbox-reader.json"
CONTROL = REPORT.with_name("inbox-reader-woo.json")
GOG = "github.com/openclaw/gogcli@v0.52.0"
PIN = "48e9e624e89a859e3ed3722094b4b4d2faa19ee59bf5478d5a891ea3d47308f4"
MODES = (
    "basic",
    "ld",
    "line",
    "both",
    "short_alt",
    "full_alt",
    "blank_alt",
    "long_alt",
    "old_alt",
    "conflict",
)
LAYOUT = ("compact", "first", "last")
ITEMS = (
    ("OR-01", 99999, "2027-01-10T15:00:00Z"),
    ("OR-02", 100000, "2027-01-11T12:01:00Z"),
    ("OR-03", 100001, "2027-01-12T13:00:01Z"),
)
PLAIN = "New email from store@example.invalid\nSubject: Price alert\nYour requested update\n"
CAP = 20000


def cases():
    return product(
        MODES, LAYOUT, ("item", "target"), ("base64", "quoted-printable"), range(3)
    )


def wire(spec):
    mode, pos, style, cte, i = spec
    sku, price, end = ITEMS[i]
    stamp = f"SKU {sku} · 현재가 {price:,}원 · 종료 {end}"
    summary = f"관심 상품 모래시계 · 현재가 {price:,}원"
    if style == "target":
        summary += " · 목표가 110,000원"
    detail = "" if mode in ("basic", "ld") else "<p>" + stamp + "</p>"
    if mode not in ("basic", "line"):
        desc = {
            "@context": "https://schema.org",
            "@type": "Product",
            "sku": sku,
            "offers": {
                "@type": "Offer",
                "priceCurrency": "KRW",
                "price": str(price),
                "validThrough": ITEMS[(i + 1) % 3][2] if mode == "conflict" else end,
            },
        }
        detail += (
            '<script type="application/ld+json">'
            + json.dumps(desc, separators=(",", ":"))
            + "</script>"
        )
    padding = "<!--" + ("선택 실습용 주석 0123456789\n" * 830) + "-->"
    body = (
        "<html><body>"
        + (padding if pos == "last" else "")
        + "<p>"
        + summary
        + "</p>"
        + detail
        + (padding if pos == "first" else "")
        + "</body></html>"
    )
    msg = EmailMessage(policy=policy.SMTP)
    msg["Subject"] = "Price alert"
    msg["From"] = "store@example.invalid"
    msg["To"] = "shopper@example.invalid"
    alts = {
        "short_alt": summary,
        "full_alt": stamp,
        "blank_alt": "  ",
        "long_alt": ("기타 정보 0123456789\n" * 1100) + stamp,
        "old_alt": stamp.replace(f"{price:,}원", "130,000원"),
    }
    if mode in alts:
        msg.set_content(alts[mode], cte=cte)
        msg.add_alternative(body, subtype="html", cte=cte)
        msg.set_boundary("offerwatch-example")
    else:
        msg.set_content(body, subtype="html", cte=cte)
    return BytesParser(policy=policy.default).parsebytes(msg.as_bytes())


def payload(msg, decoded=False):
    # Header/body tree adapter, no retrieval and no credential handling.
    part = {"mimeType": msg.get_content_type()}
    if msg.is_multipart():
        part["parts"] = [payload(m, decoded) for m in msg.iter_parts()]
    else:
        require(msg.get_content_type() in ("text/plain", "text/html"))
        enc = str(msg.get("Content-Transfer-Encoding", "")).lower()
        data = (
            msg.get_payload(decode=False).encode("ascii")
            if not decoded and enc in ("base64", "quoted-printable")
            else msg.get_payload(decode=True)
        )
        part["body"] = {"data": base64.urlsafe_b64encode(data).decode().rstrip("=")}
        part["headers"] = [
            {"name": "Content-Type", "value": str(msg["Content-Type"])},
            {"name": "Content-Transfer-Encoding", "value": enc},
        ]
    return part


def preferred(msg, decoded=False):
    # Independent reference using Python's decoded parts.
    plain = msg.get_body(preferencelist=("plain",))
    # Follow-up after the first run. A single =20 in this blank part does
    # not trigger gogcli's heuristic for residual quoted-printable data.
    if (
        not decoded
        and plain is not None
        and plain["Content-Transfer-Encoding"] == "quoted-printable"
        and plain.get_payload(decode=False) == " =20\r\n"
    ):
        return {"body": " =20\r\n", "truncated": False, "length": 6}
    choice = (
        plain
        if plain is not None and plain.get_content().strip()
        else msg.get_body(preferencelist=("html",))
    )
    full = choice.get_payload(decode=True)
    selected = full[:CAP].decode("utf8", "ignore")
    return {"body": selected, "truncated": len(full) > CAP, "length": len(full)}


SCRIPT = re.compile(r'<script type="application/ld\+json">(.*?)</script>', re.DOTALL)


def judge(text, item):
    # Score the known controlled messages only. These are not parsers for arbitrary mail.
    visible = SCRIPT.sub("", re.sub("<!--.*?-->", "", text, flags=re.DOTALL))
    fields = (
        set(re.findall(r"SKU (OR-[0-9]{2})", visible)),
        {int(m.replace(",", "")) for m in re.findall(r"현재가 ([0-9,]+)원", visible)},
        set(re.findall(r"종료 ([0-9T:Z-]+)", visible)),
    )

    def score(sets):
        if any(len(s) > 1 for s in sets):
            return "conflict"
        if any(s and v not in s for s, v in zip(sets, item, strict=True)):
            return "wrong"
        return "full" if all(sets) else "partial" if any(sets) else "none"

    plain = score(fields)
    raw = SCRIPT.findall(text)
    for data in raw:
        record = json.loads(data)
        offer = record["offers"]
        require(offer["priceCurrency"] == "KRW" and offer["@type"] == "Offer")
        fields[0].add(record["sku"])
        fields[1].add(int(offer["price"]))
        fields[2].add(offer["validThrough"])
    return [plain, score(fields), int(bool(raw))]


def summary(spec, body, text):
    require(text.rstrip() == (PLAIN + body["body"]).rstrip())
    return [
        *spec,
        body["length"],
        int(body["truncated"]),
        *judge(text, ITEMS[spec[-1]]),
    ]


def exe(archive, cache, home):
    require(hashlib.sha256(archive.read_bytes()).hexdigest() == PIN)
    with zipfile.ZipFile(archive) as z:
        z.extractall(home)
    src = home / GOG
    target = src / "cmd" / "inbox_reader"
    target.mkdir()
    shutil.copyfile(Path(__file__).with_suffix(".go"), target / "main.go")
    # Compile the unmodified private truncator from that pinned module in the
    # temporary build tree. No upstream source or binary enters the report.
    inp = (src / "internal/cmd/gmail_watch_utils.go").read_text()
    func = re.search(
        r"^func truncateUTF8Bytes\(.*?^\}", inp, flags=re.DOTALL | re.MULTILINE
    )
    require(func is not None)
    (target / "limit.go").write_text(
        'package main\nimport "unicode/utf8"\n' + func[0] + "\n"
    )
    result = home / "local-reader"
    env = {
        "PATH": "/usr/bin:/bin",
        "HOME": str(home),
        "GOTOOLCHAIN": "local",
        "GOENV": "off",
        "GOWORK": "off",
        "GOPROXY": "off",
        "GOPATH": str(cache / "go"),
        "GOCACHE": str(cache / "go-cache"),
    }
    subprocess.run(
        [
            "go",
            "build",
            "-buildvcs=false",
            "-mod=readonly",
            "-o",
            result,
            "./cmd/inbox_reader",
        ],
        env=env,
        cwd=src,
        check=True,
        timeout=120,
    )
    return result


def chain(messages, reader, decoded=False):
    def call(args, data):
        proc = subprocess.run(
            args,
            input=json.dumps(data).encode(),
            stdout=subprocess.PIPE,
            check=True,
            timeout=100,
        )
        return json.loads(proc.stdout)

    bodies = call([reader], [payload(m, decoded) for m in messages])
    for msg, body in zip(messages, bodies, strict=True):
        require(preferred(msg, decoded) == body, "unexpected selected body")
    details = call(
        ["node", Path(__file__).with_suffix(".cjs"), shutil.which("openclaw")], bodies
    )
    texts = details.pop("texts")
    require(len(texts) == len(messages))
    return details, bodies, texts


def measure(reader):
    specs = list(cases())
    messages = [wire(k) for k in specs]
    header, bodies, texts = chain(messages, reader)
    rows = [summary(k, b, t) for k, b, t in zip(specs, bodies, texts, strict=True)]
    header2, bodies, texts = chain(messages, reader, decoded=True)
    require(header == header2)
    decoded = [summary(k, b, t) for k, b, t in zip(specs, bodies, texts, strict=True)]
    return header | {"gogcli": GOG, "rows": rows, "decoded": decoded}


def verify(data):
    require(
        data["openclaw"] == "2026.12.12"
        and data["gogcli"] == GOG
        and data["limit"] == CAP
    )
    require(
        data["batches"]
        == [
            [1, 1, 0, True],
            [10, 10, 0, True],
            [200, 200, 0, True],
            [201, 200, 1, True],
        ]
    )
    for k, row, normalized in zip(cases(), data["rows"], data["decoded"], strict=True):
        msg = wire(k)
        for decoded, record in ((False, row), (True, normalized)):
            expected = preferred(msg, decoded)
            require(record == summary(k, expected, PLAIN + expected["body"]))


def stats(data):
    for key, mode in product(("rows", "decoded"), MODES):
        rows = [r for r in data[key] if r[0] == mode]
        print(
            key,
            mode,
            sum(r[6] for r in rows),
            *[dict(Counter(r[i] for r in rows)) for i in (7, 8)],
        )


def control(reader, base):
    # Only the two synthetic WPC transport messages can be used in this control.
    require(base.parent == Path("/tmp") and base.name.startswith("ow-test-price-"))
    msgs = []
    for i in (0, 1):
        raw = (base / f"{i}.eml").read_bytes()
        require(
            len(raw) < 100000 and b"Example UTC" in raw and b"example.invalid" in raw
        )
        msg = BytesParser(policy=policy.default).parsebytes(raw)
        require(msg.get_content_type() == "text/html")
        msgs.append(msg)
    header, bodies, texts = chain(msgs, reader)
    rows = []
    for b, t in zip(bodies, texts, strict=True):
        require(t.rstrip() == (PLAIN + b["body"]).rstrip())
        simple = unescape(re.sub(r"<[^>]*>", "", SCRIPT.sub("", t)))
        records = SCRIPT.findall(t)
        row = {
            "body_bytes": b["length"],
            "clipped": b["truncated"],
            "item": "Example UTC" in simple,
            "amount": "100,000" in simple,
            "structured": len(records),
        }
        if records:
            block = json.loads(records[0])
            offer = block["offers"]
            require(
                block["sku"] == "UTC"
                and offer["priceCurrency"] == "KRW"
                and offer["price"] == "100000"
            )
            row["end_present"] = bool(
                re.fullmatch(r"[0-9T:Z-]{20}", offer["validThrough"])
            )
        rows.append(row)
    require([r["structured"] for r in rows] == [0, 1])
    return header | {"gogcli": GOG, "cases": rows}


def canonical(data):
    return (
        json.dumps(data, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        + "\n"
    ).encode()


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--archive", type=Path)
    cli.add_argument("--woo-pair", type=Path)
    cli.add_argument("--measure", action="store_true")
    args = cli.parse_args()
    report = CONTROL if args.woo_pair else REPORT
    if args.archive:
        archive = args.archive.resolve(strict=True)
        with tempfile.TemporaryDirectory() as tmp:
            reader = exe(archive, archive.parent, Path(tmp))
            data = (
                control(reader, args.woo_pair.resolve(strict=True))
                if args.woo_pair
                else measure(reader)
            )
    else:
        require(not args.measure and args.woo_pair is None)
        data = json.loads(report.read_bytes())
    if args.woo_pair:
        print(data["cases"])
    else:
        verify(data)
        stats(data)
    if args.measure:
        with report.open("xb") as out:
            out.write(canonical(data))
    require(canonical(data) == report.read_bytes())


if __name__ == "__main__":
    main()
