"""Compare native product filters inside a new private WooCommerce lab only."""

import shutil
from contextlib import contextmanager
from unittest.mock import patch

from .lantern_channel_run import s
from .lantern_channel_shop import lab, read, require

PHP = "optional/lantern_window.php"
original = s.router


def router(dest, source):
    route = original(dest, source)
    shutil.copyfile(
        lab.ROOT / PHP, dest / "wordpress/wp-content/mu-plugins/lantern_window.php"
    )
    src = route.read_text()
    first = "&orderby=id&order=asc&_fields="
    last = "(?:_gmt)?)?$~D"
    require(src.count(first) == src.count(last) == 1, "Guard mismatch")
    route.write_text(
        src.replace(
            first, "&orderby=(?:id|modified)&order=(?:asc|desc)&_fields="
        ).replace(
            last,
            "(?:_gmt)?)?(?:&type=simple(?:&tag=ow-coupons|&search=data-ow-code)?&page=[1-5])?$~D",
        )
    )
    return route


def update(ask, client, op, **args):
    ask("versions", window={"op": op, "id": client.pid, **args})
    return read(client.metrics.with_name("window.json"))


@contextmanager
def shop(rank=101, n=201):
    with patch.object(s, "router", router), s.shop() as (ask, v, client, _):
        setup = update(ask, client, "setup", rank=rank, n=n)
        client.pid = setup["pid"]
        require(setup["ids"][rank - 1] == client.pid, "Catalog rank mismatch")
        yield ask, v, client, setup
