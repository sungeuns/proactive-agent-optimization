"""Read a small, pre-approved Korean merchant notice. No fetching or cart writes."""

import json
import re
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from html.parser import HTMLParser

CODE = re.compile(r"(?<![A-Za-z0-9_-])[A-Z]{4}[0-9]{4}(?![A-Za-z0-9_-])")
SKU = re.compile(r"[A-Z][A-Z0-9]{1,14}-[0-9]{1,8}")
TIME = re.compile(
    r"(?<![0-9])[0-9]{4}-[0-9]{2}-[0-9]{2} [0-9]{2}:[0-9]{2}:[0-9]{2} KST"
)
KST = timezone(timedelta(hours=9))
TAGS = {
    "article",
    "section",
    "div",
    "h3",
    "h4",
    "p",
    "b",
    "strong",
    "em",
    "span",
    "s",
    "small",
    "aside",
    "table",
    "caption",
    "thead",
    "tbody",
    "tr",
    "td",
    "th",
    "ul",
    "ol",
    "li",
    "dl",
    "dd",
    "dt",
    "br",
}
BLOCKS = {"p", "h3", "h4", "div", "li", "tr", "dd", "dt", "aside", "section", "article"}
OLD = re.compile(
    "만료되었|지난 행사|예전 쿠폰|사용이 끝난|사용할 수 없|사용 종료|이미 종료|종료된"
)
FIELD = "data-ow-code"
JSON = '<script type="application/json" data-ow-offer>'


def need(ok):
    if not ok:
        raise ValueError("Unsupported merchant bulletin")


def unique(pairs):
    obj = dict(pairs)
    need(len(obj) == len(pairs))
    return obj


class Fragment(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.stack = []
        self.blocks = [[]]
        self.marked = []
        self.crossed = set()
        self.leaf = None

    def handle_starttag(self, tag, attrs):
        need(self.leaf is None and tag in TAGS and len(self.stack) < 12)
        if tag == "br":
            need(not attrs)
            return
        if attrs:
            need(
                attrs == [(FIELD, None)]
                and tag in ("td", "dd", "b", "strong", "span", "em")
                and "s" not in self.stack
            )
            self.leaf = []
        if tag in BLOCKS:
            self.blocks.append([])
        self.stack.append(tag)

    def handle_endtag(self, tag):
        need(self.stack and self.stack.pop() == tag)
        if self.leaf is not None:
            key = "".join(self.leaf)
            need(CODE.fullmatch(key))
            self.marked.append(key)
            self.leaf = None
        if tag in BLOCKS:
            self.blocks.append([])

    def handle_data(self, data):
        if self.leaf is not None:
            self.leaf.append(data)
        if "s" in self.stack:
            self.crossed.update(CODE.findall(data))
        self.blocks[-1].append(data)

    def invalid(self, *args):
        raise ValueError("Unsupported notice markup")

    handle_startendtag = handle_comment = handle_decl = unknown_decl = handle_pi = (
        invalid
    )


@dataclass(frozen=True)
class Notice:
    sku: str
    end: int
    text: str
    codes: tuple
    current: tuple
    source: str
    selected: str | None

    def choose(self, policy, answer=None):
        """Return a visible candidate. A cart and authorization check are still required."""
        if policy == "merchant":
            return self.selected
        if policy == "context":
            return self.current[0] if len(self.current) == 1 else None
        need(policy in ("single", "model", "mixed"))
        if policy != "model" and len(self.codes) == 1:
            return self.codes[0]
        if policy != "single" and answer in ("A", "B") and self.codes:
            i = ord(answer) - 65
            if i < len(self.codes):
                return self.codes[i]
        return None

    def question(self):
        return f"관심 상품 {self.sku}\n{self.text}\n" + "\n".join(
            f"{chr(i + 65)} = {code}" for i, code in enumerate(self.codes)
        )


def parse(markup, sku):
    """Strict fragment contract. No page scripts, CSS, hidden data or vendor links."""
    need(
        type(markup) is str
        and 0 < len(markup) <= 4096
        and type(sku) is str
        and SKU.fullmatch(sku)
    )
    need(not any(ord(c) < 32 and c not in "\n\t\r" for c in markup))
    body, extra, tail = markup.partition(JSON)
    obj = None
    if extra:
        need(tail.endswith("</script>") and "<" not in tail[:-9])
        obj = json.loads(tail[:-9], object_pairs_hook=unique)
        need(
            type(obj) is dict
            and obj.keys() == {"sku", "code", "end"}
            and obj["sku"] == sku
        )
    need("<script" not in body.lower() and "<!" not in body and "&" not in body)
    need(
        all(
            re.fullmatch(r"</?[a-z0-9]+(?: data-ow-code)?>", tag)
            for tag in re.findall("<[^>]*>", body)
        )
    )
    need(body.count("<") == body.count(">") == len(re.findall("<[^<>]*>", body)))
    f = Fragment()
    f.feed(body)
    f.close()
    need(not f.stack and len(f.marked) <= 1 and not (extra and f.marked))
    lines = [" ".join(" ".join(parts).split()) for parts in f.blocks if parts]
    text = "\n".join(line for line in lines if line)
    need(
        len(text) <= 500
        and len(
            re.findall(
                r"(?<![A-Za-z0-9_-])" + re.escape(sku) + r"(?![A-Za-z0-9_-])", text
            )
        )
        == 1
    )
    stamps = TIME.findall(text)
    need(len(stamps) == 1)
    end = int(
        datetime.strptime(stamps[0], "%Y-%m-%d %H:%M:%S KST")
        .replace(tzinfo=KST)
        .timestamp()
    )
    codes = tuple(CODE.findall(text))
    need(1 <= len(codes) <= 2 and len(set(codes)) == len(codes))
    current = tuple(
        k
        for line in lines
        if not OLD.search(line)
        for k in CODE.findall(line)
        if k not in f.crossed
    )
    if obj is not None:
        need(obj["end"] == stamps[0])
        value, source = obj["code"], "json"
    elif f.marked:
        value, source = f.marked[0], "marker"
    else:
        value, source = None, "plain"
    if source != "plain":
        need(value in codes and value not in f.crossed)
    return Notice(sku, end, text, codes, current, source, value)


def candidate(markup, sku, *, now, permitted, policy="merchant", answer=None):
    """A local check only. The host must bind the merchant and enforce the watch interval."""
    try:
        if permitted is not True or type(now) is not int or now < 0:
            return None
        notice = parse(markup, sku)
        if now >= notice.end or (policy != "merchant" and notice.source != "plain"):
            return None
        code = notice.choose(policy, answer)
        if code is not None:
            return {"code": code, "end": notice.end}
    except (KeyError, ValueError, TypeError, RecursionError, OverflowError):
        pass
    return None
