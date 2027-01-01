"""Synthetic two-line delivery through the isolated mail mapping. No account access."""

import argparse
import json
import subprocess
import tempfile
from email import policy
from email.message import EmailMessage
from email.parser import BytesParser
from itertools import product
from pathlib import Path

from tools.offer_line import Invalid, note, parts, review_line, verify_text

from . import inbox_reader as lab
from .inbox_line import CTES, ITEMS

REPORT = lab.REPORT.with_name("surprise-reader.json")
MODES = (
    "first",
    "before_long",
    "price_only",
    "split",
    "review_only",
    "wrong_time",
    "wrong_sku",
    "duplicate",
    "html_only",
    "html_stale",
    "hidden_duplicate",
    "last",
    "plain_only",
    "wrong_end",
)
DATES = tuple(end[:11] + "03:00:00+09:00" for _, _, end in ITEMS)


def expected(i):
    sku, _, end = ITEMS[i]
    return parts(*ITEMS[i])["line"], review_line(sku, end, DATES[i])


def wire(spec):
    mode, cte, i = spec
    price, hint = expected(i)
    pair = price + "\n" + hint
    wrong = hint.replace("18:00:00Z", "18:00:01Z")
    lab.require(wrong != hint)
    text = "배송료와 재고는 개인별로 다시 확인하세요."
    pad = "\n" + "상품 안내 0123456789\n" * 1050
    body = {
        "first": pair + "\n" + text,
        "before_long": pair + pad,
        "price_only": price + "\n" + text,
        "split": price + pad + hint,
        "review_only": hint + "\n" + text,
        "wrong_time": price + "\n" + wrong,
        "wrong_sku": price + "\n" + hint.replace(ITEMS[i][0], ITEMS[(i + 1) % 3][0]),
        "duplicate": pair + "\n" + hint,
        "html_only": None,
        "html_stale": pair,
        "hidden_duplicate": pair + pad + wrong,
        "last": text + pad + pair,
        "plain_only": pair,
        "wrong_end": pair.replace("18:04:05Z", "18:04:06Z"),
    }[mode]
    stamp = (
        DATES[i].replace("03:00:00", "03:00:01") if mode == "html_stale" else DATES[i]
    )
    html = note(*ITEMS[i], review=stamp)
    msg = EmailMessage(policy=policy.SMTP)
    msg["Subject"] = "Price alert"
    msg["From"] = "store@example.invalid"
    msg["To"] = "shopper@example.invalid"
    if body is None:
        msg.set_content(html, subtype="html", cte=cte)
    else:
        msg.set_content(body, cte=cte)
        if mode != "plain_only":
            msg.add_alternative(html, subtype="html", cte=cte)
            msg.set_boundary("offerwatch-review")
    out = BytesParser(policy=policy.default).parsebytes(msg.as_bytes())
    lab.require(
        out["To"] == "shopper@example.invalid"
        and out["From"] == "store@example.invalid"
    )
    return out


def accepts(text, i):
    price, hint = expected(i)
    try:
        verify_text(text, price, review=hint)
    except Invalid:
        return False
    return True


def intact(msg, i):
    # Only our exact synthetic seller template qualifies in the HTML cross-check.
    plain = msg.get_body(preferencelist=("plain",))
    html = msg.get_body(preferencelist=("html",))
    return (
        plain is not None
        and accepts(plain.get_content(), i)
        and (
            html is None
            or html.get_content().strip() == note(*ITEMS[i], review=DATES[i])
        )
    )


def browser(probes):
    """Render the local seller page and score the actual mapping strings."""
    js = r"""
    const { chromium }=require("playwright"),fs=require("node:fs");
    (async()=>{
      const input=JSON.parse(fs.readFileSync(0,"utf8"));
      const browser=await chromium.launch({executablePath:process.env.OW_HEADLESS_SHELL});
      try{
        const page=await browser.newPage({offline:true,serviceWorkers:"block"});
        const errors=[];
        page.on("request",r=>{if(r.url()!==process.argv[1])errors.push("Unexpected request");});
        page.on("pageerror",e=>errors.push(e.message));
        await page.goto(process.argv[1]);
        const results=[];
        for(const [index,fields] of input.entries()){
          const [sku,price,end,review,pair,html,items]=fields;
          await page.fill("#sku",sku);
          await page.fill("#price",String(price));
          await page.selectOption("#zone","9");
          await page.fill("#date",end.slice(0,19).replace("T"," "));
          await page.fill("#review",review.slice(0,19).replace("T"," "));
          if(await page.textContent("#line")!==pair)throw Error("Seller output mismatch "+index);
          for(const [id,expected] of [["#download",pair],["#note",html]]){
            const [file]=await Promise.all([page.waitForEvent("download"),page.click(id)]);
            const content=fs.readFileSync(await file.path(),"utf8");
            if(content!==expected+"\n")throw Error("Seller download mismatch "+id);
          }
          results.push(await page.evaluate(items=>items.map(text=>{
            const r=document.querySelector("#receipt");
            r.value=text;
            r.dispatchEvent(new Event("input"));
            return document.querySelector("#verdict").className==="good";
          }),items));
        }
        if(errors.length)throw Error(errors[0]);
        console.log(JSON.stringify(results));
      } finally{await browser.close()}
    })().catch(err=>{console.error(err);process.exitCode=1});
    """
    data = [
        [
            *item,
            DATES[i],
            "\n".join(expected(i)),
            note(*item, review=DATES[i]),
            [s for s, _ in probes[i]],
        ]
        for i, item in enumerate(ITEMS)
    ]
    raw = subprocess.check_output(
        ["node", "-e", js, (lab.ROOT / "docs/offer-line.ko.html").as_uri()],
        input=json.dumps(data, ensure_ascii=False).encode(),
        timeout=60,
    )
    lab.require(json.loads(raw) == [[ok for _, ok in group] for group in probes])


def run(reader=None):
    specs = list(product(MODES, CTES, range(len(ITEMS))))
    msgs = [wire(spec) for spec in specs]
    ref = json.loads(lab.REPORT.read_bytes())
    report = {k: ref[k] for k in ("openclaw", "gogcli", "node", "limit", "batches")}
    lab.require(report["gogcli"] == lab.GOG and report["limit"] == lab.CAP)
    report["pairs"] = [list(expected(i)) for i in range(len(ITEMS))]
    probes = [[] for _ in ITEMS]
    for key, decoded in (("encoded", False), ("decoded", True)):
        if reader:
            meta, bodies, texts = lab.chain(msgs, reader, decoded)
            lab.require(all(meta[k] == report[k] for k in meta))
        else:
            bodies = [lab.preferred(msg, decoded) for msg in msgs]
            texts = [lab.PLAIN + b["body"] for b in bodies]
        rows = []
        for spec, msg, body, text in zip(specs, msgs, bodies, texts, strict=True):
            mode, cte, i = spec
            lab.require(text.rstrip() == (lab.PLAIN + body["body"]).rstrip())
            ok = accepts(text, i)
            probes[i].append((text, ok))
            rows.append(
                {
                    "mode": mode,
                    "cte": cte,
                    "item": i,
                    "exact": ok,
                    "source": intact(msg, i),
                    "clipped": body["truncated"],
                    "length": body["length"],
                }
            )
        report[key] = rows
    if reader:
        browser(probes)
    return report


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--archive", type=Path)
    cli.add_argument("--measure", action="store_true")
    args = cli.parse_args()
    lab.require(not args.measure or args.archive is not None)
    baseline = run()
    if args.archive:
        path = args.archive.resolve(strict=True)
        with tempfile.TemporaryDirectory() as tmp:
            data = run(lab.exe(path, path.parent, Path(tmp)))
        lab.require(data == baseline)
        if args.measure:
            with REPORT.open("xb") as dst:
                dst.write(lab.canonical(data))
    lab.require(lab.canonical(baseline) == REPORT.read_bytes())
    for mode in MODES:
        rows = [r for r in baseline["decoded"] if r["mode"] == mode]
        print(
            mode,
            len(rows),
            *(sum(r[k] for r in rows) for k in ("exact", "source", "clipped")),
        )


if __name__ == "__main__":
    main()
