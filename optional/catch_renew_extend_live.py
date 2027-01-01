"""Local HTTP test of an actual product extension, using only temporary lab data."""

import base64
import gzip
import http.client
import json
import socket
import sys
from contextlib import ExitStack, contextmanager
from pathlib import Path
from unittest.mock import patch

from . import catch_renew_headroom_live as hr

b, need = hr.b, hr.need
MASKS = (65535, 0, 32768, 1, 0x5555, 0xAAAA, 384, 65535)
ARMS = ("base", "extra", "brief", "extra_brief", "one", "separate")
FIELDS = "sku,prices.price,prices.currency_code,on_sale,is_in_stock,is_purchasable,is_on_backorder,add_to_cart.maximum"
FLAG = "extensions.ow_lab.can_add_one"


def router(folder):
    target = folder / "lab-router.php"
    text = target.read_text()
    pairs = [
        (
            "!preg_match('/^_fields=[a-z_,.]{1,512}$/D'",
            "!preg_match('/^(?:per_page=16&sku=WX-101,WX-102,WX-103,WX-104,WX-105,WX-106,WX-107,WX-108,WX-109,WX-110,WX-111,WX-112,WX-113,WX-114,WX-115,WX-116(?:&_fields=[a-z_,.]{1,512})?|_fields=[a-z_,.]{1,512})$/D'",
        ),
        (
            "if (PHP_SAPI !== 'cli-server'",
            """if ($_SERVER['REQUEST_METHOD']==='GET' && preg_match('~^products(/[1-9][0-9]{0,7})?$~D',$path)) $allowed=[$path];
if (PHP_SAPI !== 'cli-server'""",
        ),
        (
            "$GLOBALS['wp']->query_vars",
            """if (($_SERVER['HTTP_X_OW_FLAG']??'')==='1') require __DIR__.'/stock_extension.php';
$GLOBALS['wp']->query_vars""",
        ),
    ]
    for a, z in pairs:
        need(text.count(a) == 1)
        text = text.replace(a, z)
    target.write_text(text)
    (folder / "stock_extension.php").write_bytes(
        Path(__file__).with_name("catch_renew_extend.php").read_bytes()
    )


def request(v, log, arm, item=None):
    fields = {
        "brief": FIELDS,
        "extra_brief": FIELDS + "," + FLAG,
        "one": "sku," + FLAG,
        "separate": FIELDS + "," + FLAG,
    }.get(arm)
    url = "/wp-json/wc/store/v1/products"
    url += (
        "/" + str(item) + "?"
        if item
        else "?per_page=16&sku=WX-101,WX-102,WX-103,WX-104,WX-105,WX-106,WX-107,WX-108,WX-109,WX-110,WX-111,WX-112,WX-113,WX-114,WX-115,WX-116"
    )
    if fields:
        url += ("" if item else "&") + "_fields=" + fields
    flag = int(arm not in ("base", "brief"))
    host = b.wire.HOST
    raw = (
        f"GET {url} HTTP/1.1\r\nHost: {host}:{v.port}\r\nConnection: close\r\n"
        f"X-OW-Lab: {v.key}\r\nX-OW-Flag: {flag}\r\nAccept-Encoding: gzip\r\n\r\n"
    ).encode("ascii")
    before = b.now()
    with socket.create_connection((host, v.port), timeout=15) as client:
        client.sendall(raw)
        with client.makefile("rb") as fp:
            reply = fp.read(1024 * 1024)
    after = b.now()
    headers, sep, body = reply.partition(b"\r\n\r\n")
    need(sep and len(reply) < 1024 * 1024)
    with http.client.HTTPResponse(b.wire.cart.quote_http.Memory(reply)) as answer:
        answer.begin()
        need(
            answer.read() == body
            and answer.status == 200
            and answer.getheader("Content-Encoding") == "gzip"
        )
        need(
            all(
                not answer.getheader(k)
                for k in ("Cart-Token", "Nonce", "Set-Cookie", "X-WP-Nonce")
            )
        )
        modified = answer.getheader("Last-Modified")
        cache = answer.getheader("Cache-Control")
    metric = json.loads(log.read_text().splitlines()[-1])
    need(metric[-2] == [200])
    return [
        url,
        before,
        after,
        len(raw),
        len(headers) + 4,
        base64.b64encode(body).decode(),
        metric,
        modified,
        cache,
    ]


def decode(r):
    return json.loads(gzip.decompress(base64.b64decode(r[5])))


def main(probe):
    b.bootstrap()
    original = b.lab.native.store

    @contextmanager
    def store():
        with original() as fixture:
            router(fixture[-1].parent)
            yield fixture

    with ExitStack() as stack:
        with (
            patch.object(b, "setup", hr.setup),
            patch.object(b.lab.native, "store", store),
        ):
            ask, phase, v, log = b.fixture(stack)

        def act(op, mask=0):
            return ask("headroom", op=op, mask=mask)

        result = {"versions": ask("versions"), "seed": act("seed"), "cases": []}
        hr.instrument(log)
        end = b.now() + 300000
        result["normal"] = phase("regular", end, 65535)
        result["active"] = phase("deal", end)
        rows = decode(request(v, log, "base"))
        ids = {r["sku"]: r["id"] for r in rows}
        print("catalog", len(rows), list(ids), flush=True)
        need(len(rows) == len(ids) == 16 and set(ids) == set(hr.w.KEYS))
        result["ids"] = ids
        warm = decode(request(v, log, "extra_brief"))[0]
        print(
            "fields",
            list(warm),
            list(warm.get("prices", {})),
            warm.get("extensions"),
            flush=True,
        )
        need(warm["extensions"]["ow_lab"]["can_add_one"] is True)
        for j, mask in enumerate((1, 65535) if probe else MASKS):
            c = {"free": mask, "hold": act("hold", 65535 ^ mask), "measure": {}}
            for arm in ARMS[j % len(ARMS) :] + ARMS[: j % len(ARMS)]:
                reqs = (
                    [request(v, log, arm, ids[k]) for k in hr.w.KEYS]
                    if arm == "separate"
                    else [request(v, log, arm)]
                )
                c["measure"][arm] = reqs
                values = (
                    [decode(r) for r in reqs] if arm == "separate" else decode(reqs[0])
                )
                need(len(values) == 16 and {a["sku"] for a in values} == set(ids))
                if arm not in ("base", "brief"):
                    need(
                        all(
                            a["extensions"]["ow_lab"]["can_add_one"]
                            is bool(mask & (1 << hr.w.KEYS.index(a["sku"])))
                            for a in values
                        )
                    )
            c["guest"] = [hr.guest(v, k, log) for k in hr.w.KEYS]
            need(sum(1 << i for i, r in enumerate(c["guest"]) if r[3] == 200) == mask)
            c["reset"] = act("reset")
            result["cases"].append(c)
            print(
                "done",
                j,
                {
                    k: sum(i[3] + i[4] + len(base64.b64decode(i[5])) for i in rows)
                    for k, rows in c["measure"].items()
                },
                flush=True,
            )
        result["after"] = ask("orders")["count"]
        result["requests"] = len(log.read_text().splitlines())
        need(b.now() < end)
        (b.OUT / "trial.json").write_bytes(b.wire.encode(result))
        print("OK", result["requests"])


if __name__ == "__main__":
    need(sys.argv[1:] in ([], ["--probe"]))
    main(bool(sys.argv[1:]))
