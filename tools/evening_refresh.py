"""One explicitly permitted public product read after a signed opening, before a guest cart."""

import argparse
import http.client
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

from tools import evening as e
from tools.bell import c, integer, memory, require

NAME = "offerwatch-evening"
# Accept only the exact suffix emitted by the local extension, including the Store API's
# reordered attributes. The HTML is never executed or used to choose a destination.
TAG = re.compile(
    r' <time class="offerwatch-evening"((?: (?:datetime|data-(?:instance|start|end|read))="[0-9a-f:T\-Z]{1,36}"){5})'
    r">Sale ends ([0-9: \-]{19}) UTC</time>\Z"
)


def from_html(markup):
    require(type(markup) is str)
    if NAME not in markup:
        return None
    match = TAG.search(markup)
    require(match and markup.count(NAME) == 1)
    fields = dict(re.findall(r' ([a-z-]+)="([^"]+)"', match[1]))
    require(
        set(fields)
        == {"datetime", "data-instance", "data-start", "data-end", "data-read"}
    )
    m = {"instance": fields["data-instance"]}
    for k in ("start", "end", "read"):
        value = fields["data-" + k]
        require(re.fullmatch(r"[1-9][0-9]{0,10}", value))
        m[k] = int(value)
    end = datetime.fromtimestamp(m["end"], timezone.utc)
    require(
        fields["datetime"] == end.strftime("%Y-%m-%dT%H:%M:%SZ")
        and match[2] == end.strftime("%Y-%m-%d %H:%M:%S")
    )
    return m


def observe(raw, p, mode, left, right):
    product = memory.parse(raw)
    costs = product["prices"]
    require(
        integer(product["id"])
        and [product["id"], product["sku"]] == p["item"][:2]
        and costs["currency_code"] == "KRW"
        and type(costs["currency_minor_unit"]) is int
        and costs["currency_minor_unit"] == 0
        and type(product["on_sale"]) is bool
        and mode in ("time", "api", "bare")
    )
    unit = c.money(costs["price"])
    sale = product["on_sale"]
    row = {"sale": sale, "unit": unit, "window": None}
    if not sale or mode == "bare":
        return row
    require(unit == c.money(costs["sale_price"]) < c.money(costs["regular_price"]))
    m = (
        from_html(product["price_html"])
        if mode == "time"
        else product["extensions"].get(NAME)
    )
    if m is None or m == []:
        return row
    require(type(m) is dict and set(m) == {"instance", "start", "end", "read"})
    require(type(m["instance"]) is str and e.k.UUID.fullmatch(m["instance"]))
    require(all(integer(m[k]) for k in ("start", "end", "read")))
    require(
        m["start"] <= m["read"] < m["end"]
        and left // 1000 <= m["read"] <= right // 1000 < m["end"]
        and 0 <= right - left < 60000
    )
    return row | {"window": m}


def refresh(home, mode, factory=c.HTTPS):
    with memory.exclusive(home / "flight"):
        with memory.exclusive(home) as fd:
            s = e.state(home)
            p, old = s["policy"], s["event"]
            stamp = c.millis()
            e.validate(p, stamp)
            require(
                s["early"] is True
                and s["phase"] == "planned"
                and not s["spent"]
                and not s.get("refresh")
                and old
                and mode in ("time", "api", "bare")
                and (mode != "bare" or p["origin"] == c.LAB)
                and s["created"] <= s["clock"] <= stamp
                and p["earliest"] * 1000
                <= stamp
                < s["next"]
                == e.target(p, old["end"], True)
            )
            s.update(refresh=True, clock=stamp)
            memory.save(home, fd, s)
        fetch = factory(p["origin"])
        with memory.exclusive(home):
            require(e.state(home) == s and stamp <= c.millis() < s["next"])
        raw, _ = fetch(c.API + "products/" + str(p["item"][0]))
        (receipt,) = fetch.traffic
        left, right, status, size = receipt
        require(status == 200 and size == len(raw) and stamp <= left <= right)
        observed = observe(raw, p, mode, left, right)
        m = observed["window"]
        with memory.exclusive(home) as fd:
            done = c.millis()
            require(e.state(home) == s and right <= done < p["until"] * 1000)
            state = "absent"
            if m:
                if any(m[k] != old[k] for k in ("instance", "start")):
                    state = "unmatched"
                elif (
                    m["read"] <= old["read"]
                    or done >= s["next"]
                    or done >= m["end"] * 1000
                ):
                    state = "late"
                else:
                    due = e.target(p, m["end"], True)
                    state = (
                        "earlier"
                        if due < s["next"]
                        else "later"
                        if due > s["next"]
                        else "same"
                    )
                    s.update(
                        next=due,
                        event=old
                        | {"previous": old["end"], "end": m["end"], "read": m["read"]},
                    )
            s.update(clock=done)
            memory.save(home, fd, s)
            return {
                "state": state,
                "next": s["next"],
                "observation": observed,
                "traffic": fetch.traffic,
            }


def main():
    cli = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    cli.add_argument("folder", type=Path)
    cli.add_argument("--public-once", action="store_true", required=True)
    cli.add_argument("--html", action="store_true")
    cli.add_argument("--lab", nargs=2, metavar=("PORT", "CA"), help=argparse.SUPPRESS)
    cli.add_argument("--mask", action="store_true", help=argparse.SUPPRESS)
    args = cli.parse_args(sys.argv[2:])
    try:
        home = args.folder.absolute()
        require(not args.mask or (args.lab and not args.html))
        mode = "bare" if args.mask else "time" if args.html else "api"
        if args.lab:
            require(e.state(home)["policy"]["origin"] == c.LAB)
            result = refresh(
                home,
                mode,
                lambda origin: c.HTTPS(origin, (int(args.lab[0]), args.lab[1])),
            )
        else:
            r = refresh(home, mode)
            result = {k: r[k] for k in ("state", "next")}
        print(c.compact(result).decode())
    except (
        ValueError,
        KeyError,
        TypeError,
        IndexError,
        AttributeError,
        RecursionError,
        OverflowError,
        OSError,
        http.client.HTTPException,
    ):
        cli.exit(2, "No change confirmed. Check local state before the next cart.\n")
