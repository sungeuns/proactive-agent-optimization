"""Read an OpenClaw web_fetch content[0].text JSON message offline. No checkout."""

import argparse
import json
import re
import sys
import time
from html import escape
from urllib.parse import urlsplit

if __package__:
    from tools import offerwatch_renew_firstplan as app
else:
    import Plan as app

need = app.need
TITLE = "배송비와 쿠폰 일정"
NOTE = "세계 표준시 · 단품 한 개 · 쿠폰을 적용한 뒤 무료배송 여부를 정합니다. 장바구니에서 실제 합계를 확인하세요."
TYPES = {"text/html": "html", "application/json": "json"}
WRAP = re.compile(
    r'[^<>\r\n]{1,1024}\n{2,3}<<<EXTERNAL_UNTRUSTED_CONTENT id="([0-9a-f]{16})">>>\n'
    r'Source: Web Fetch\n---\n(.+)\n<<<END_EXTERNAL_UNTRUSTED_CONTENT id="\1">>>',
    re.DOTALL,
)


def parse(text, fmt, mode):
    """Accept only unwrapped, complete text from the calendar renderer."""
    need(type(text) is str and 0 < len(text.encode()) <= app.LIMIT)
    need(mode in ("markdown", "text") and fmt in ("html", "json"))
    if fmt == "json":
        return app.read(text, fmt)
    lines = text.split("\n\n")
    need(
        4 <= len(lines) <= 35
        and lines[0] == ("# " if mode == "markdown" else "") + TITLE
        and lines[-1] == NOTE
    )
    return app.read(
        "".join("<p>" + escape(line) + "</p>" for line in lines[1:-1]), "html"
    )


def consume(raw, *, store, url, now, allow_cache=False, previous=None):
    """Check fields against a trusted local caller's expected URL, store, prior plan and time."""
    need(type(raw) is bytes and 0 < len(raw) <= app.LIMIT and type(allow_cache) is bool)
    need(
        type(url) is str
        and url.isascii()
        and url.isprintable()
        and not any(c in url for c in (" ", "#", "\\"))
    )
    dest = urlsplit(url)
    need(
        dest.scheme in ("https", "http")
        and dest.hostname
        and dest.port != 0
        and dest.username is None
        and dest.password is None
    )
    msg = json.loads(raw.decode("utf-8"), object_pairs_hook=app.terms.unique)
    need(
        type(msg) is dict
        and msg.get("url") == url == msg.get("finalUrl")
        and type(msg.get("status")) is int
        and msg["status"] == 200
    )
    need(msg.get("truncated") is False and "spill" not in msg)
    cached = msg.get("cached", False)
    need(type(cached) is bool and (allow_cache or not cached))
    meta = msg.get("externalContent")
    need(
        type(meta) is dict
        and meta.get("source") == "web_fetch"
        and meta.get("untrusted") is True
        and meta.get("wrapped") is True
    )
    need(type(msg.get("text")) is str and msg["text"].count("<<<") == 2)
    match = WRAP.fullmatch(msg["text"])
    media = msg.get("contentType")
    need(match and type(media) is str and media in TYPES)
    doc = parse(match[2], TYPES[media], msg.get("extractMode"))
    need(doc["store"] == store)
    return app.replace(previous, doc, now)


def demo():
    t = 1900000000
    doc = {
        "store": "trial",
        "asof": t,
        "until": t + 900,
        "steps": [
            {
                "from": t,
                "freeFrom": 100000,
                "delivery": 5000,
                "coupon": 3000,
                "through": t + 60,
            }
        ],
    }
    url = "https://shop.example/plan"
    for media, fmt in TYPES.items():
        body = app.render(doc, fmt)
        if fmt == "html":
            parser = app.Reader()
            parser.feed(body)
            parser.close()
            body = "\n\n".join(["# " + TITLE, *parser.lines, NOTE])
        msg = {
            "url": url,
            "finalUrl": url,
            "contentType": media,
            "status": 200,
            "extractMode": "markdown",
            "externalContent": {
                "untrusted": True,
                "wrapped": True,
                "source": "web_fetch",
            },
            "truncated": False,
            "text": 'Sample input\n\n<<<EXTERNAL_UNTRUSTED_CONTENT id="123456789abcdef0">>>\nSource: Web Fetch\n---\n'
            + body
            + '\n<<<END_EXTERNAL_UNTRUSTED_CONTENT id="123456789abcdef0">>>',
        }
        need(consume(json.dumps(msg).encode(), store="trial", url=url, now=t) == doc)
    return {
        "formats": ["html", "json"],
        "store": "trial",
        "boundaries": app.boundaries(doc),
    }


def main():
    p = argparse.ArgumentParser(description=__doc__)
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("demo")
    arg = sub.add_parser("read")
    arg.add_argument("--url", required=True)
    arg.add_argument("--store", required=True)
    arg.add_argument("--allow-cache", action="store_true")
    args = p.parse_args()
    try:
        if args.cmd == "demo":
            result = demo()
        else:
            data = sys.stdin.buffer.read(app.LIMIT + 1)
            result = consume(
                data,
                store=args.store,
                url=args.url,
                now=int(time.time()),
                allow_cache=args.allow_cache,
            )
        print(json.dumps(result, ensure_ascii=False, separators=(",", ":")))
    except (
        KeyError,
        TypeError,
        IndexError,
        ValueError,
        OverflowError,
        RecursionError,
        OSError,
    ):
        raise SystemExit(
            "Hold. Check the exact source, complete web_fetch message, freshness and store."
        )


if __name__ == "__main__":
    main()
