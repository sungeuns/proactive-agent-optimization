"""Save descriptions on the actual test product and use real Woo tabs plus OpenClaw."""

import argparse
import json
import tempfile
from itertools import product
from pathlib import Path
from unittest.mock import patch

from tools import counter as c
from tools.sale_times import require

from . import counter_agent as client
from . import counter_check, counter_reader, placement, revisit_woo
from . import lead_woo as woo

OUTPUT = counter_check.t.OUT.with_name("counter-article.json")
ROLE = "if ($role==='counter_article') {require __DIR__.'/../counter_article.php';exit(1);}\n"
SIZES = (0, 3, 80)


def capture():
    pages = []
    rows = []
    with (
        patch.object(woo, "ROLE", woo.ROLE + revisit_woo.ROLE + ROLE),
        tempfile.TemporaryDirectory() as tmp,
        woo.shop() as (ask, _, _),
    ):
        require(ask("revisit_woo", op="sale")["active"])
        require(ask("terms", cost=2500, threshold=100000)["fee"] == 2500)
        for fee in (0, 2200):
            if fee:
                require(ask("lead_woo", op="fee-on")["fee"] == fee)
            for n in SIZES:
                words = placement.COPY["ko"]
                text = "\n\n".join(
                    f"{i + 1}. {words[i % len(words)]}" for i in range(n)
                )
                require(ask("counter_article", id=11, copy=text)["saved"])
                start = c.now()
                folder = Path(tmp) / f"store-{fee}-{n}"
                c.begin(
                    folder,
                    {
                        "origin": c.client.LAB,
                        "product": [11, "LEAD-B"],
                        "until": start // 1000 + 240,
                        "ttl": 90,
                        "interval": 5,
                        "budget": 1,
                    },
                )
                actual = ask("lead_woo", op="cart", id=11)
                q = {
                    "began": start,
                    "ready": c.now(),
                    "expires": start + 90000,
                    "values": [actual[k] for k in ("unit", "shipping", "fee", "total")],
                }
                with c.state.exclusive(folder) as fd:
                    c.state.save(
                        folder,
                        fd,
                        c.current(folder) | {"last": start, "spent": 1, "quote": q},
                    )
                for front in (False, True):
                    raw = ask(
                        "counter_article", id=11, directory=str(folder), front=front
                    )["html"]
                    plain = raw.replace(counter_check.block(q, "div"), "")
                    require("offerwatch-counter" not in plain)
                    content = raw.find("offerwatch-counter")
                    cart = raw.find('class="cart"')
                    desc = raw.find(words[0][:10], cart)
                    pages.append(raw)
                    rows.append(
                        {
                            "fee": fee,
                            "count": n,
                            "front": front,
                            "quote": q,
                            "sha": client.sha(raw),
                            "size": len(raw.encode()),
                            "offsets": [content, cart, desc],
                            "blocks": raw.count("offerwatch-counter"),
                        }
                    )
                c.stop(folder)
    result = client.openclaw(pages)
    for row in result["out"]:
        for k in ("text", "saved"):
            raw = row.pop(k) or ""
            row[k] = [
                v.strip()
                for v in raw.splitlines()
                if any(
                    mark in v for mark in ("한국 비회원", "시험 배송지", "한국 시각")
                )
            ]
            row[k + "_hash"] = client.sha(raw)
    return {
        "build": client.sha(counter_reader.PHP.read_text()),
        "renders": rows,
        "tool": result,
    }


def score(data):
    require(data["build"] == client.sha(counter_reader.PHP.read_text()))
    summary = {}
    for row, (fee, n, front) in zip(
        data["renders"], product((0, 2200), SIZES, (False, True)), strict=True
    ):
        require((row["fee"], row["count"], row["front"]) == (fee, n, front))
        require(row["quote"]["values"] == [97500, 2500, fee, 100000 + fee])
        require(row["blocks"] == int(not front or n > 0))
        first, cart, description = row["offsets"]
        require(
            (0 < first < cart)
            if not front
            else ((cart < first < description) if n else first == -1)
        )
        require(
            row["blocks"] in (0, 1)
            and len(row["sha"]) == 64
            and (row["offsets"][0] >= 0) == bool(row["blocks"])
        )
    for r, (i, m, k) in zip(
        data["tool"]["out"],
        product(range(12), client.MODES, client.LIMITS),
        strict=True,
    ):
        require((r["i"], r["mode"], r["limit"], r["gets"]) == (i, m, k, 1))
        row = data["renders"][i]
        title = str(row["count"]) + ("-description" if row["front"] else "-summary")
        stats = summary.setdefault(
            title, {"reads": 0, "rendered": 0, "complete": 0, "amount": 0}
        )
        stats["reads"] += 1
        stats["rendered"] += row["blocks"]
        expected = counter_reader.expected(row["quote"])
        stats["complete"] += int(expected == r["text"])
        stats["amount"] += int(expected[0] in r["text"])
    return summary


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--measure", action="store_true")
    measure = cli.parse_args().measure
    raw = capture() if measure else json.loads(OUTPUT.read_bytes())["capture"]
    result = {"capture": raw, "summary": score(raw)}
    if measure:
        OUTPUT.write_bytes(c.client.compact(result) + b"\n")
    require(result == json.loads(OUTPUT.read_bytes()))
    print([(r["count"], r["front"], r["offsets"]) for r in raw["renders"][:6]])
    print(result["summary"])
