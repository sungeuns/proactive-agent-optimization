"""Live one-item requests over stdin/stdout in a disposable no-network lab."""

import json
import secrets
import sys
from concurrent.futures import ThreadPoolExecutor
from contextlib import redirect_stdout
from unittest.mock import patch

from tools.sale_times import require, unique

from . import lead_woo as native
from .markup_shipping_woo import paired

ROLE = """if (in_array($role,['markup_live','lead_woo','counter_woo'],true))
    require __DIR__.'/../markup_live.php';
"""
SKU = "LEAD-B"
PID = 11
MAX_COMMAND = 256
DEFAULT_THEME = "ipsum"
THEMES = (DEFAULT_THEME, "twentytwentythree", "twentytwentyfour", "twentytwentyfive")


def theme_arg(args):
    require(len(args) <= 1 and (not args or args[0] in THEMES), "Unexpected theme")
    return args[0] if args else DEFAULT_THEME


def command(line, *, shared=False):
    require(0 < len(line) <= MAX_COMMAND and line.endswith(b"\n"))
    data = json.loads(line.decode("utf-8"), object_pairs_hook=unique)
    require(isinstance(data, dict) and "op" in data)
    op = data["op"]
    if op == "set":
        require(set(data) == {"op", "unit", "shipping", "fee"})
        require(all(type(data[k]) is int for k in ("unit", "shipping", "fee")))
        require(1 <= data["unit"] < 100000)
        require(data["shipping"] in (2500, 4000) and data["fee"] in (0, 2200))
    elif shared and op == "shared":
        require(set(data) == {"op", "n"} and type(data["n"]) is int and data["n"] == 4)
    elif op in ("cart", "quotes"):
        require(
            set(data) == {"op", "n"} and type(data["n"]) is int and 1 <= data["n"] <= 12
        )
    else:
        require(op in ("stop", "page", "quote") and len(data) == 1)
    return data


def page(ask, state, theme=DEFAULT_THEME):
    rendered = ask("counter_woo", id=PID, state=state)
    require(
        rendered["theme"] == theme and rendered["template"] == "template-canvas.php"
    )
    require(rendered["summary_calls"] == 1 and rendered["sku"] == SKU)
    require(len(rendered["html"].encode()) == rendered["bytes"])
    unit, shipping, pages = paired(rendered["html"], SKU, state["shipping"])
    require((unit, shipping) == (state["unit"], state["shipping"]))
    return {"pages": pages, "unit": unit, "shipping": shipping}


def cart(ask, state):
    # One clean PHP process, one empty guest cart and three WP REST requests.
    return checked_cart(ask("lead_woo", op="cart", id=PID), state)


def checked_cart(row, state):
    require(row["status"] == "added" and row["id"] == PID and row["sku"] == SKU)
    require(row["currency"] == "KRW" and row["decimals"] == row["tax"] == 0)
    data = {key: row[key] for key in ("sku", "unit", "shipping", "fee", "total")}
    require(data == {"sku": SKU, **state, "total": sum(state.values())})
    return data


def quote(ask, state):
    # The fixture serves only as a cross-check after this independent PHP read.
    result = ask("markup_live", op="quote")
    require(
        result == {"sku": SKU, "unit": state["unit"], "shipping": state["shipping"]}
        and type(result["unit"]) is int
        and type(result["shipping"]) is int
    )
    return result


def label(versions, key, prefix):
    if key not in versions:
        value = prefix + secrets.token_hex(8)
        require(value not in versions.values())
        versions[key] = value
    return versions[key]


def serve(ask, source, output, theme=DEFAULT_THEME, *, shared=None):
    require(theme in THEMES)
    if theme != DEFAULT_THEME:
        # Switch once before the first storefront request. Each page is rendered
        # by a new PHP process and must identify the requested active theme.
        require(ask("markup_live", op="theme", theme=theme) == {"theme": theme})
    state = None
    versions = {}
    count = 0
    quotes = 0
    with ThreadPoolExecutor(max_workers=4) as pool:
        while True:
            data = command(source.readline(MAX_COMMAND + 1), shared=shared is not None)
            op = data["op"]
            if op == "stop":
                result = ask("markup_live", op="stop")
                expected = {"orders": 0, "cartCount": count}
                if quotes:
                    expected["quoteCount"] = quotes
                require(
                    result == expected and all(type(v) is int for v in result.values())
                )
                if shared is not None and shared.batches:
                    result["shared"] = shared.stats()
            elif op == "set":
                state = ask("markup_live", **data)
                require({"op": "set", **state} == data)
                cost = state["shipping"]
                labels = {
                    "version": label(versions, cost, "v"),
                    "allVersion": label(versions, (cost, state["fee"]), "a"),
                }
                result = {**state, **labels}
            else:
                require(state is not None)
                if op == "page":
                    result = page(ask, state, theme) | labels
                elif op in ("quote", "quotes"):
                    require(state["fee"] == 0)
                    if op == "quote":
                        result = quote(ask, state)
                        quotes += 1
                    else:
                        jobs = [
                            pool.submit(quote, ask, state) for _ in range(data["n"])
                        ]
                        result = {"quotes": [job.result() for job in jobs]}
                        quotes += len(jobs)
                elif op == "shared":
                    carts = shared.carts(state, pool)
                    require(len(carts) == data["n"])
                    result = {"first": count + 1, "carts": carts}
                    count += len(carts)
                else:
                    jobs = [pool.submit(cart, ask, state) for _ in range(data["n"])]
                    result = {
                        "first": count + 1,
                        "carts": [job.result() for job in jobs],
                    }
                    count += len(jobs)
            output.write(
                json.dumps(result, ensure_ascii=False, separators=(",", ":")).encode()
                + b"\n"
            )
            output.flush()
            if op == "stop":
                return


def main():
    theme = theme_arg(sys.argv[1:])
    with (
        redirect_stdout(sys.stderr),
        patch.object(native, "ROLE", ROLE + native.ROLE),
        native.shop() as (ask, ids, _),
    ):
        require(ids[SKU] == PID)
        serve(ask, sys.stdin.buffer, sys.__stdout__.buffer, theme)


if __name__ == "__main__":
    main()
