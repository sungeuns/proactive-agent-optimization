"""Read a later public sentence from one reviewed example for the same SKU."""

import re
import unicodedata
from dataclasses import dataclass

from . import sale_card as card
from .sale_times import require


def line(raw):
    """One complete, bounded line, no markup, invisible controls or bidi overrides."""
    require(type(raw) is str and len(raw.encode()) <= card.LIMIT)
    value = raw.removesuffix("\n").removesuffix("\r")
    require(value and value == value.strip())
    require(
        all(
            c not in "<>&" and unicodedata.category(c)[0] not in "CZ" or c == " "
            for c in value
        )
    )
    return value


def public(values):
    card.validate(values)
    require(re.fullmatch("[a-z0-9][a-z0-9-]{0,39}", values["identifier"]))
    return values


@dataclass(frozen=True)
class Pattern:
    sku: str
    order: tuple
    gaps: tuple

    def read(self, sentence):
        text = line(sentence)
        require(text.startswith(self.gaps[0]))
        # Only the sale label and integer have variable length. Enumerate their
        # bounded widths and reject competing splits. No learned regular expression.
        matches = []

        def step(index, start, values):
            if index == len(self.order):
                if start == len(text):
                    matches.append(values)
                return
            key = self.order[index]
            gap = self.gaps[index + 1]
            if key == "price":
                widths = range(1, 13)
            elif key == "identifier":
                widths = range(1, 41)
            else:
                widths = ({"sku": len(self.sku), "priceCurrency": 3}.get(key, 20),)
            for width in widths:
                end = start + width
                if not text.startswith(gap, end):
                    continue
                token = text[start:end]
                if key == "sku" and token != self.sku:
                    continue
                if key == "identifier" and not re.fullmatch(
                    "[a-z0-9][a-z0-9-]{0,39}", token
                ):
                    continue
                if key == "price" and not re.fullmatch("[1-9][0-9]{0,11}", token):
                    continue
                step(index + 1, end + len(gap), {**values, key: token})

        step(0, len(self.gaps[0]), {})
        require(len(matches) == 1)
        return public(matches[0])

    def mark(self, values, style="both"):
        """Annotate the existing visible sentence. No scripts, links or hidden values."""
        public(values)
        require(
            values["sku"] == self.sku and style in ("plain", "micro", "labels", "both")
        )
        own = style in ("labels", "both")
        micro = style in ("micro", "both")
        scope = ' itemscope itemtype="https://schema.org/Offer"' if micro else ""
        if own:
            scope += ' data-ow-card="1"'
        parts = [f"<p{scope}>", self.gaps[0]]
        for key, after in zip(self.order, self.gaps[1:], strict=True):
            tag = "time" if key.startswith("valid") else "span"
            labels = f' itemprop="{key}"' if micro else ""
            if own:
                labels += f' data-ow-field="{key}"'
            parts.extend((f"<{tag}{labels}>{values[key]}</{tag}>", after))
        markup = "".join(parts) + "</p>"
        require(len(markup.encode()) <= card.LIMIT)
        return markup


def checked(values, order, gaps):
    public(values)
    require(len(order) == 6 and set(order) == set(card.FIELDS))
    require(len(gaps) == 7 and all(gaps[1:-1]))
    pattern = Pattern(values["sku"], tuple(order), tuple(gaps))
    visible = gaps[0] + "".join(
        values[k] + g for k, g in zip(order, gaps[1:], strict=True)
    )
    require(pattern.read(visible) == values)
    return pattern


def fit(values, sentence):
    """Both the six reference facts and the phrasing must be reviewed by the caller."""
    public(values)
    text = line(sentence)
    slots = []
    for key, value in values.items():
        pos = text.find(value)
        require(pos >= 0 and text.find(value, pos + 1) == -1)
        slots.append((pos, key))
    order, gaps = [], []
    end = 0
    for start, key in sorted(slots):
        require(start >= end)
        gaps.append(text[end:start])
        order.append(key)
        end = start + len(values[key])
    return checked(values, order, gaps + [text[end:]])


def unpack(raw):
    require(type(raw) is str and len(raw.encode()) <= card.LIMIT)
    parser = card.Card()
    parser.feed(raw)
    parser.close()
    require(parser.root is not None and not parser.stack and parser.script is None)
    require(len(parser.items) == 6)
    return parser


def marked(raw):
    """Only the exact reviewed OfferWatch fragment is accepted as a role example."""
    parser = unpack(raw)
    attr = "itemprop" if "itemscope" in parser.root else "data-ow-field"
    fields = card.annotated(parser, attr)
    pattern = checked(fields, [a[attr] for _, a, _ in parser.items], parser.gaps)
    require(
        any(
            raw.rstrip("\r\n") == pattern.mark(fields, s)
            for s in ("labels", "micro", "both")
        )
    )
    return pattern, fields


def review(original, example, current):
    fields = card.inspect_card(original)
    if example.startswith("<"):
        pattern, facts = marked(example)
        require(facts == fields)
    else:
        pattern = fit(fields, example)
    fresh = pattern.read(current)
    return {
        "public_offer": fresh,
        "changed": [key for key in card.FIELDS if fields[key] != fresh[key]],
        "same_campaign_label": fields["identifier"] == fresh["identifier"],
        "needs_live_check": True,
    }
