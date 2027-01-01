"""PriceBuddy configurations for anonymous WooCommerce guest HTML."""

from . import lantern_terms as terms

MODES = ("plain", "line", "focus", "attr", "card", "cart")


def profile(domain, mode):
    terms.valid(mode in MODES)
    store = terms.store(domain, "attr")
    strategy = store["scrape_strategy"]
    if mode == "card":
        strategy["price"] = {"type": "selector", "value": ".ow-unit|data-krw"}
    elif mode in ("line", "focus"):
        strategy["shipping"]["value"] = (
            ".ow-delivery" if mode == "line" else ".ow-shipping"
        )
    return store
