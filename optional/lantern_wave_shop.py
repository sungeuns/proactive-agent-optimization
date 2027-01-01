"""One opt-in public variant. Observe only the allowlisted response metadata."""

import shutil
from http.client import HTTPResponse
from unittest.mock import patch

from .lantern_blend_run import r, require, s, shop

PHP = "optional/lantern_wave.php"


def router(dest, source):
    path = s.router(dest, source)
    shutil.copyfile(
        s.lab.lab.ROOT / PHP, dest / "wordpress/wp-content/mu-plugins/lantern_wave.php"
    )
    return path


def permit(ask, client, code, allowed):
    ask("versions", wave={"code": code, "allowed": allowed})
    return shop.store.read(client.metrics.with_name("wave.json"))


def read(client, page):
    rows = []
    original = HTTPResponse.getheaders

    def capture(response):
        result = original(response)
        keep = {"date", "age", "vary", "cache-control", "x-offerwatch-public"}
        reject = {
            "cart-token",
            "nonce",
            "set-cookie",
            "x-wp-nonce",
            "authorization",
            "proxy-authenticate",
            "www-authenticate",
        }
        headers = [(k.lower(), v) for k, v in result]
        require(not any(k in reject for k, _ in headers), "Private response")
        rows.append([[k, v] for k, v in headers if k in keep])
        return result

    with patch.object(HTTPResponse, "getheaders", capture):
        entry = r.read(client, page)
    [entry["headers"]] = rows
    return entry
