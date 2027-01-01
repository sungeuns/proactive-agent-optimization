"""Check one locally saved classic WooCommerce product page without loading assets."""

import argparse
import json
import re
import runpy
from html.parser import HTMLParser
from pathlib import Path

if __package__:
    from .offerwatch_renew_clock import compare, unique
else:
    here = Path(__file__).resolve()
    name = "clock.py" if here.name == "page.py" else "offerwatch_renew_clock.py"
    support = runpy.run_path(str(here.with_name(name)))
    compare, unique = support["compare"], support["unique"]

MAX_BYTES = 2 * 1024 * 1024
VOID = {
    "area",
    "base",
    "br",
    "col",
    "embed",
    "hr",
    "img",
    "input",
    "link",
    "meta",
    "param",
    "source",
    "track",
    "wbr",
}
CONTEXTS = {
    "https://schema.org",
    "https://schema.org/",
    "http://schema.org",
    "http://schema.org/",
}


def require(ok):
    if not ok:
        raise ValueError("단일 상품의 가격, SKU 또는 Offer를 확인할 수 없습니다.")


def objects(value, depth=0):
    require(depth < 48)
    if type(value) is dict:
        yield value
        for v in value.values():
            yield from objects(v, depth + 1)
    elif type(value) is list:
        for v in value:
            yield from objects(v, depth + 1)


def single(documents, sku):
    products = []
    offers = []
    for doc in documents:
        require(type(doc) is dict)
        require(type(doc.get("@context")) is str and doc["@context"] in CONTEXTS)
        for obj in objects(doc):
            if "@context" in obj:
                require(type(obj["@context"]) is str and obj["@context"] in CONTEXTS)
            kind = obj.get("@type")
            if kind is None:
                continue
            require(type(kind) is str)
            require(kind not in ("ProductGroup", "AggregateOffer", "ProductModel"))
            if kind == "Product":
                products.append(obj)
            elif kind == "Offer":
                offers.append(obj)
            else:
                require(
                    "product" not in kind.lower()
                    and "offer" not in kind.lower()
                    or kind == "OfferShippingDetails"
                )
    require(len(products) == len(offers) == 1)
    prod = products[0]
    require(prod.get("sku") == sku)
    require(
        not {"hasVariant", "isVariantOf", "price", "priceSpecification", "validThrough"}
        & prod.keys()
    )
    listed = prod.get("offers")
    require(type(listed) is list and len(listed) == 1 and listed[0] is offers[0])
    return json.dumps(offers[0], allow_nan=False)


class Page(HTMLParser):
    def __init__(self, source):
        super().__init__(convert_charrefs=False)
        self.lines = [0] + [m.end() for m in re.finditer("\n", source)]
        self.raw = source
        self.stack = []
        self.products = 0
        self.related = 0
        self.parts = {"sku": [], "price": [], "ld": []}
        self.feed(source)
        self.close()
        require(not self.stack and self.products == 1)
        require(len(self.parts["price"]) == len(self.parts["sku"]) == 1)

    def index(self):
        line, col = self.getpos()
        return self.lines[line - 1] + col

    def handle_starttag(self, tag, attrs):
        require(len(self.stack) < 128)
        a = dict(attrs)
        require(len(a) == len(attrs))
        classes = set((a.get("class") or "").split())
        parent = self.stack[-1] if self.stack else None
        product = (parent and parent[1]) or "product" in classes
        blocked = (parent and parent[2]) or (
            tag
            in {
                "noscript",
                "template",
                "textarea",
                "title",
                "iframe",
                "svg",
                "style",
                "object",
                "select",
                "dialog",
            }
            or bool({"hidden", "inert", "style"} & a.keys())
            or bool({"hidden", "screen-reader-text", "d-none"} & classes)
            or (a.get("aria-hidden") or "").strip().lower() == "true"
        )
        # Classic Woo renders other sale prices under the primary product.
        # Only a list item in its dedicated related-products list is a card.
        card = (parent and parent[5]) or False
        area = None
        if tag == "section" and {"related", "products"} <= classes and product:
            area = "related"
        elif (
            tag == "ul" and "products" in classes and parent and parent[6] == "related"
        ):
            area = "cards"
        if tag == "li" and "product" in classes and parent and parent[6] == "cards":
            require(not card and self.products == 1)
            self.related += 1
            card = True
        elif "product" in classes:
            require(tag == "div" and not blocked)
            self.products += 1
        role = None
        if card:
            require("sku" not in classes)
            if "price" in classes:
                require(tag == "span")
        elif classes & {"price", "sku"}:
            require(product and not blocked)
            require(
                not any(t in ("head", "details", "datalist") for t, *_ in self.stack)
            )
            require(not {"price", "sku"} <= classes)
            role = "price" if "price" in classes else "sku"
            require(tag == ("p" if role == "price" else "span"))
        if "woocommerce-Price-amount" in classes and not card:
            require(any(frame[3] == "price" for frame in self.stack))
        require(
            not (
                {"price", "sku", "priceValidUntil", "validThrough"}
                & set((a.get("itemprop") or "").split())
            )
        )
        if (
            tag == "script"
            and (a.get("type") or "").strip().lower().partition(";")[0].strip()
            == "application/ld+json"
        ):
            require(not blocked and "src" not in a)
            role = "ld"
        if tag not in VOID:
            self.stack.append(
                (
                    tag,
                    product,
                    blocked,
                    role,
                    self.index() + len(self.get_starttag_text()),
                    card,
                    area,
                )
            )

    def handle_startendtag(self, tag, attrs):
        require(
            tag in VOID
            or tag
            in ("path", "use", "circle", "rect", "line", "polyline", "polygon", "stop")
        )
        self.handle_starttag(tag, attrs)
        if tag not in VOID:
            self.handle_endtag(tag)

    def handle_endtag(self, tag):
        require(self.stack and self.stack[-1][0] == tag)
        _, _, _, role, start, _, _ = self.stack.pop()
        if role:
            self.parts[role].append(self.raw[start : self.index()].strip())


def inspect_page(source: str, sku: str) -> str:
    """Require an exact user-supplied key and two independent in-page SKU matches."""
    require(
        isinstance(sku, str) and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}", sku)
    )
    require(
        isinstance(source, str)
        and len(source.encode("utf-8")) <= MAX_BYTES
        and "\x00" not in source
    )
    try:
        parts = Page(source).parts
        require(parts["sku"] == [sku])
        docs = [
            json.loads(
                raw, object_pairs_hook=unique, parse_constant=lambda _: require(False)
            )
            for raw in parts["ld"]
        ]
        return compare(parts["price"][0], single(docs, sku))
    except (ValueError, RecursionError, AssertionError):
        raise ValueError(
            "저장된 HTML에서 같은 SKU의 가격과 Offer를 대조할 수 없습니다."
        ) from None


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--sku", required=True)
    parser.add_argument("file", type=Path)
    args = parser.parse_args()
    try:
        require(args.file.is_file())
        with args.file.open("rb") as src:
            data = src.read(MAX_BYTES + 1)
        require(len(data) <= MAX_BYTES)
        result = inspect_page(data.decode("utf-8-sig"), args.sku)
    except (ValueError, OSError):
        parser.error(
            "2 MiB 이하 UTF-8 HTML, 같은 SKU가 있는 단일 상품·가격, 기본 원화 할인 표기와 단일 재고 보유 Offer를 확인하세요."
        )
    print(result)


if __name__ == "__main__":
    main()
