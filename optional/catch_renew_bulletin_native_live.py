"""Serve the Bulletin mu-plugin on loopback in the disposable WooCommerce lab."""

import json
import socket
import tempfile
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import patch

from . import catch_renew_cartlink_native_live as base

ROOT = base.ROOT
HERE = Path(__file__).resolve().parent
PHP = HERE / "catch_renew_watchlist_native.php"
PLUGIN = ROOT / "tools/offerwatch_renew_bulletin_woo.php"
CATALOG = "/wp-json/offerwatch/v1/catalog"
BULLETIN = "/wp-json/offerwatch/v1/bulletin"
STORE = "/wp-json/wc/store/v1/"
FIELDS = "id,sku,prices,is_in_stock"


def need(ok):
    if not ok:
        raise ValueError("Bulletin lab mismatch")


def router():
    source = base.SERVER.read_text()
    # Keep the underlying router's shared key, offline hooks and guest-only guard.
    # Permit only the exact read paths and three guest cart setup writes.
    a = source.index("$uri = ow_projection_path(")
    b = source.index("if (PHP_SAPI !== 'cli-server'")
    source = (
        source[:a]
        + """$uri = $_SERVER['REQUEST_URI'] ?? '';
$ids = json_decode(file_get_contents("$dir/lab-ids"),true,2,JSON_THROW_ON_ERROR);
$path = substr($uri, strlen($prefix));
$writes = ['cart/update-customer','cart/add-item','cart/apply-coupon'];
define('OFFERWATCH_BULLETIN_IDS', $ids);
$allowed = []; // Base lab cart paths are filtered before the guard runs.
$routes = [];
if ($_SERVER['REQUEST_METHOD'] === 'GET') {
    if (in_array($uri,['/wp-json/offerwatch/v1/catalog','/wp-json/offerwatch/v1/bulletin'],true)) {
        $prefix = '/wp-json/offerwatch/v1/';
        $routes[] = $path = substr($uri, strlen($prefix));
    } else {
        $routes[] = 'cart';
        $select = '_fields=__FIELDS__';
        for ($i = 1; $i <= 10; ++$i) {
            $query = 'products?per_page=100&orderby=id&order=asc&page='.$i;
            $routes[] = $query.'&'.$select;
            $routes[] = $query.'&on_sale=true&'.$select;
        }
        foreach ($ids as $id) {
            $routes[] = 'products/'.$id;
            $routes[] = 'products/'.$id.'?'.$select;
        }
    }
} elseif ($_SERVER['REQUEST_METHOD'] === 'POST') {
    $routes = $writes;
}
""".replace("__FIELDS__", FIELDS)
        + source[b:].replace(
            "!in_array($path,$allowed,true)", "!in_array($path,$routes,true)", 1
        )
    )
    old = "$GLOBALS['wp']->query_vars['rest_route']='/wc/store/v1/'.$path;"
    need(source.count(old) == 1)
    return source.replace(
        old,
        "$GLOBALS['wp']->query_vars['rest_route']=substr(explode('?', $uri, 2)[0], 8);",
    )


@contextmanager
def shop(count=1):
    """Yield (run, port, lab_header_value, ids). Run only inside an isolated netns."""
    need(type(count) is int and 1 <= count <= 1000)
    need([name for _, name in socket.if_nameindex()] == ["lo"])
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        server, fixture = root / "server.php", root / "fixture.php"
        server.write_text(router())
        fixture.write_text(PHP.read_text().replace("__LAB_COUNT__", str(count)))
        plugin = PLUGIN.read_bytes()
        with (
            patch.object(base, "SERVER", server),
            patch.object(base, "PHP", fixture),
            base.shop(plugin=plugin) as (cli, first, ids, port, key),
        ):
            need(len(ids) == count and ids[0] == first and sorted(set(ids)) == ids)

            def run(action, **kwargs):
                if action == "versions":
                    return cli(action)
                need(
                    action
                    in {
                        "terms",
                        "sessions",
                        "coupon",
                        "invalidate",
                        "metrics",
                        "prices",
                        "tick",
                    }
                )
                return cli("cartlink", action=action, **kwargs)

            yield run, port, key, ids


def request(port, key, path=BULLETIN, headers=None):
    conn = base.HTTPConnection(base.LO, port, timeout=15)
    try:
        conn.request(
            "GET",
            path,
            headers={"X-Ow-Lab": key, "Connection": "close"} | (headers or {}),
        )
        res = conn.getresponse()
        data = res.read(1024 * 1024)
        need(len(data) < 1024 * 1024)
        private = sum(
            bool(res.getheader(h)) for h in ("Set-Cookie", "Nonce", "Cart-Token")
        )
        return res.status, len(data), private, json.loads(data) if data else None
    finally:
        conn.close()
