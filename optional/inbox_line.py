"""Offline seller page → synthetic mail → OpenClaw mapping → exact-line check."""

import argparse
import json
import subprocess
import tempfile
from email import policy
from email.message import EmailMessage
from email.parser import BytesParser
from itertools import product
from pathlib import Path

from tools.offer_line import Invalid, note, parts, verify_text

from . import inbox_reader as lab

REPORT = lab.REPORT.with_name("inbox-line.json")
ITEMS = (
    ("OW-42", 100000, "2031-06-05T03:04:05+09:00"),
    ("OW-41", 99999, "2031-06-06T03:04:05+09:00"),
    ("OW-43", 100001, "2031-06-07T03:04:05+09:00"),
)
MODES = ("html", "summary", "first", "long_first", "long_last", "duplicate")
CTES = ("base64", "quoted-printable")


def seller_lines():
    # Render the actual offline form in a disposable browser context.
    js = """
    const { chromium } = require("playwright");
    (async () => {
      const browser = await chromium.launch({executablePath:process.env.OW_HEADLESS_SHELL});
      try {
        const page = await browser.newPage({offline:true});
        await page.goto(process.argv[1]);
        const lines = [];
        for (const [sku, price, date] of JSON.parse(process.argv[2])) {
          await page.fill("#sku",sku);
          await page.fill("#price",String(price));
          await page.fill("#date",date.slice(0,19).replace("T"," "));
          await page.selectOption("#zone","9");
          lines.push(await page.textContent("#line"));
        }
        console.log(JSON.stringify(lines));
      } finally {await browser.close();}
    })().catch(err => {console.error(err);process.exitCode = 1;});
    """
    url = (lab.ROOT / "docs/offer-line.ko.html").as_uri()
    return json.loads(
        subprocess.check_output(["node", "-e", js, url, json.dumps(ITEMS)], timeout=60)
    )


def wire(spec, line):
    mode, cte, i = spec
    html = note(*ITEMS[i])
    summary = f"관심 상품 모래시계 · 현재가 {ITEMS[i][1]:,}원"
    pad = "\n" + ("기타 정보 0123456789\n" * 1100)
    plain = {
        "summary": summary,
        "first": line + "\n" + summary,
        "long_first": line + "\n" + summary + pad,
        "long_last": summary + pad + line,
        "duplicate": line + "\n" + summary + "\n" + line,
    }
    msg = EmailMessage(policy=policy.SMTP)
    msg["Subject"] = "Price alert"
    msg["From"] = "store@example.invalid"
    msg["To"] = "shopper@example.invalid"
    if mode == "html":
        msg.set_content(html, subtype="html", cte=cte)
    else:
        msg.set_content(plain[mode], cte=cte)
        msg.add_alternative(html, subtype="html", cte=cte)
        msg.set_boundary("offerwatch-line")
    return BytesParser(policy=policy.default).parsebytes(msg.as_bytes())


def run(reader=None):
    lines = [parts(*item)["line"] for item in ITEMS]
    if reader:
        page_lines = seller_lines()
        lab.require(lines == page_lines)
        lines = page_lines
    specs = list(product(MODES, CTES, range(len(ITEMS))))
    msgs = [wire(k, lines[k[-1]]) for k in specs]
    if reader:
        meta, bodies, texts = lab.chain(msgs, reader)
        meta["gogcli"] = lab.GOG
    else:
        ref = json.loads(lab.REPORT.read_bytes())
        meta = {k: ref[k] for k in ("gogcli", "openclaw", "node", "limit", "batches")}
        bodies = [lab.preferred(m) for m in msgs]
        texts = [lab.PLAIN + b["body"] for b in bodies]
    rows = []
    for (mode, cte, i), body, text in zip(specs, bodies, texts, strict=True):
        line = lines[i]
        lab.require(text.rstrip() == (lab.PLAIN + body["body"]).rstrip())
        try:
            verify_text(text, line)
            matched = True
        except Invalid:
            matched = False
        rows.append(
            {
                "mode": mode,
                "cte": cte,
                "item": i,
                "copies": text.count(line),
                "exact": matched,
                "truncated": body["truncated"],
            }
        )
    return meta | {"lines": lines, "rows": rows}


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--archive", type=Path)
    cli.add_argument("--measure", action="store_true")
    args = cli.parse_args()
    expected = run()
    if args.archive:
        archive = args.archive.resolve(strict=True)
        with tempfile.TemporaryDirectory() as tmp:
            measured = run(lab.exe(archive, archive.parent, Path(tmp)))
        lab.require(measured == expected)
        if args.measure:
            with REPORT.open("xb") as out:
                out.write(lab.canonical(measured))
    else:
        lab.require(not args.measure)
    lab.require(REPORT.read_bytes() == lab.canonical(expected))
    for mode in MODES:
        rows = [r for r in expected["rows"] if r["mode"] == mode]
        print(mode, sum(r["exact"] for r in rows), "/", len(rows))


if __name__ == "__main__":
    main()
