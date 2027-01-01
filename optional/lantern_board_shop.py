"""Enable just one additional public GET shape in the disposable lab."""

import shutil
from contextlib import contextmanager
from unittest.mock import patch

from tools.lantern_board import Page

from . import lantern_window_shop as store
from .lantern_window_run import lab, millis, require, s

PHP = "optional/lantern_board.php"
original = store.router


def router(dest, source):
    route = original(dest, source)
    shutil.copyfile(
        lab.ROOT / PHP, dest / "wordpress/wp-content/mu-plugins/lantern_board.php"
    )
    src = route.read_text()
    marker = "elseif ($collection) $allowed=['products'];"
    require(src.count(marker) == 1, "Route mismatch")
    route.write_text(
        src.replace(
            marker,
            r"""
elseif ($_SERVER['REQUEST_METHOD']==='GET' && !isset($_SERVER['HTTP_COOKIE'])
    && !isset($_SERVER['HTTP_AUTHORIZATION']) && !isset($_SERVER['HTTP_CART_TOKEN'])
    && preg_match('~^/wp-json/wp/v2/pages/[1-9][0-9]{0,8}\?_fields=id,slug,status,link,content$~D',$_SERVER['REQUEST_URI'])) {
    $prefix='/wp-json/wp/v2/';
    $path=substr($uri,strlen($prefix));
    $allowed=[$path];
}
"""
            + marker,
        )
    )
    return route


@contextmanager
def shop():
    with patch.object(store, "router", router), store.shop(221, 442) as data:
        yield data


def command(ask, client, role, **args):
    ask("versions", board={"role": role, **args})
    return store.read(client.metrics.with_name(f"board-{role}.json"))


def clear(ask, client):
    out = command(ask, client, "clear")
    return Page("local", out["page"], "ow-public", out["link"])


def fetch(client, source, which):
    if which == "page":
        url = source.path()
        start = millis()
        data, _, bill = client.send("GET", url, {})
        require(bill["http"] == 200 and bill["sessions"] == 0, "Private response")
        log = {
            "start": start,
            "finish": millis(),
            "n": 1,
            **{k: bill[k] for k in ("wire", "cpu", "us")},
        }
        source.body("local", url, True, data)
    else:
        require(which == "item", "Unknown read")
        url = s.path([client.pid])
        (data,), log = s.fetch(client, url)
    return {**log, "path": url, "data": data}
