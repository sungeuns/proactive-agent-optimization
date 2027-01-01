"""Replay native WooCommerce public queries emitted by the FirstDesk reader."""

import json
import socket
import sys
import tempfile
from hashlib import sha256
from pathlib import Path
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

from tools import offerwatch_renew_firstdesk_source as source

from . import catch_renew_firstdesk_seller_live as live

ROOT = live.runtime.ROOT
BOOT = live.runtime.HERE / "bootstrap.php"
PLAN = ROOT / "research/catch-renew-firstdesk-seller-pages-plan.ko.md"
RUNNER = Path(__file__).with_name("catch_renew_firstdesk_seller_pages_run.sh")
STORE = "https://offerwatch.invalid"
PREFIX = "/wp-json/wc/store/v1/products"
N = 205
A, B = 204, 199
need = source.need
PHP = """
if ($op==='fetch') {
    $parts=parse_url($input['uri']);
    ib_ok($parts['path']==='/wp-json/wc/store/v1/products');
    parse_str($parts['query'],$params);
    $req=new WP_REST_Request('GET','/wc/store/v1/products');
    $req->set_query_params($params);
    $server=rest_get_server();
    $res=apply_filters('rest_post_dispatch',rest_do_request($req),$server,$req);
    $data=apply_filters('rest_pre_echo_response',$server->response_to_data($res,false),$server,$req);
    $body=wp_json_encode($data,JSON_THROW_ON_ERROR);
    $headers=$res->get_headers();
    ow_reply([$res->get_status(),$headers['X-WP-Total']??null,$headers['X-WP-TotalPages']??null,$body]);
}
if ($op==='switch') {
    $ids=get_option('ow_ib_ids');
    foreach([199,204] as $i) {
        $p=wc_get_product($ids[$i]);
        $target=$input['slot']===$i;
        $price=$target && !$input['stock']?95001:95000;
        $p->set_sale_price((string)$price);
        $p->set_price((string)$price);
        $p->set_stock_status($target && $input['stock']?'outofstock':'instock');
        ib_ok($p->save()===$ids[$i]);
    }
    ib_shipping(110000,5000);
    ow_reply([time()]);
}
"""


def pins():
    files = (
        PLAN,
        RUNNER,
        Path(live.__file__),
        Path(__file__),
        live.HERE / "catch_renew_firstinbox_store.php",
        BOOT,
        Path(live.runtime.__file__),
    )
    return {str(p.relative_to(ROOT)): sha256(p.read_bytes()).hexdigest() for p in files}


def prepare(folder):
    live.prepare(folder)
    p = folder / "store.php"
    marker = "$op=$input['op'];"
    src = p.read_text()
    need(src.count(marker) == 1 and src.count("count($prices)<=10") == 1)
    p.write_text(
        src.replace(marker, marker + PHP).replace(
            "count($prices)<=10", "count($prices)<=205"
        )
    )


def run(ask):
    def api(op, **args):
        return ask("firstinbox", op=op, **args)

    seed = api("seed", prices=[95000] * N)
    ids = seed["ids"]
    need(len(ids) == N and ids == sorted(set(ids)))
    readings = []
    lookup = {k: i for i, k in enumerate(ids)}

    def fetch(host, path):
        need(host == "offerwatch.invalid" and urlsplit(path).path == PREFIX)
        params = parse_qs(urlsplit(path).query)
        status, n, p, text = api("fetch", uri=path)
        raw = text.encode()
        slots = [
            lookup.get(int(j), -1)
            for j in params.get("include", [""])[0].split(",")
            if j
        ]
        rows = []
        if status == 200:
            for item in json.loads(raw):
                i = lookup[item["id"]]
                need(
                    item["sku"] == f"INBOX-{i}"
                    and item["is_in_stock"]
                    and item["on_sale"]
                )
                rows.append([i, int(item["prices"]["price"])])
        readings.append(
            [
                int(params["page"][0]),
                slots,
                status,
                n,
                p,
                len(raw),
                sha256(raw).hexdigest(),
                rows,
                len(path),
            ]
        )
        need(status == 200)
        return int(n), int(p), raw

    result = {
        "sources": pins(),
        "version": ask("versions"),
        "adapter": {
            str(p.relative_to(ROOT)): sha256(p.read_bytes()).hexdigest()
            for p in [Path(source.__file__), Path(source.desk.__file__)]
        },
        "probes": [],
        "trials": [],
    }
    for batch in ([ids[3]], ids[:100], [ids[-1] + 5000], ids, []):
        readings.clear()
        try:
            rows = source.fetch(STORE, batch, get=fetch)
            outcome = len(rows)
        except (ValueError, TypeError):
            outcome = None
        print(
            "probe",
            len(batch),
            outcome,
            [row[:1] + row[2:5] for row in readings],
            file=sys.stderr,
            flush=True,
        )
        result["probes"].append([outcome, readings.copy()])
    result["over"] = api("fetch", uri=PREFIX + "?per_page=101&page=1")[0]

    def one(stock, selected, a, b, twice):
        writes = []

        def change(slot):
            writes.append(
                [len(readings), slot, api("switch", stock=stock, slot=slot)[0]]
            )

        def get(host, path):
            if len(readings) == 2 or twice and len(readings) == 5:
                change(b)
            if twice and len(readings) == 3:
                change(a)
            return fetch(host, path)

        readings.clear()
        change(a)
        try:
            rows = source.fetch(STORE, ids if selected else [], get=get)
            outcome = [[lookup[r["id"]], int(r["prices"]["price"])] for r in rows]
        except ValueError:
            outcome = None
        return {
            "stock": stock,
            "include": selected,
            "twice": twice,
            "edits": writes,
            "reads": readings.copy(),
            "outcome": outcome,
        }

    for flag in (True, False):
        api("hide", value=flag)
        for use in (False, True):
            for a, b in ((A, B), (B, A)):
                for twice in (False, True):
                    result["trials"].append(one(flag, use, a, b, twice))
    result["orders"] = api("end")
    return result


if __name__ == "__main__":
    need(socket.if_nameindex() == [(1, "lo")] and Path.cwd() == Path("/lab"))
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        prepare(folder)
        with (
            patch.object(live.runtime, "HERE", folder),
            live.runtime.store("UTC", bytecode=True) as ask,
        ):
            print(json.dumps(run(ask), separators=(",", ":")))
