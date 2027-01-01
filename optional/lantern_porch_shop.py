"""Capture the store's own guest cookie and link in RAM, then load the native checkout block."""

import shutil
from http.client import HTTPConnection, HTTPResponse
from unittest.mock import patch

from . import lantern_desk_shop as t
from .lantern_desk_shop import millis, require, s, shop

PHP = "optional/lantern_porch.php"
ALLOW = """
elseif ($uri==='/checkout/' && $_SERVER['REQUEST_URI']===$uri &&
    $_SERVER['REQUEST_METHOD']==='GET' && !isset($_SERVER['HTTP_AUTHORIZATION']) &&
    !isset($_SERVER['HTTP_CART_TOKEN']) && !isset($_SERVER['HTTP_X_HTTP_METHOD_OVERRIDE']) &&
    empty($_SERVER['CONTENT_LENGTH']) && !empty($_SERVER['HTTP_X_OW_REF']) &&
    in_array($_SERVER['HTTP_X_OW_PORCH']??'',['same','copy'],true)) {
    $prefix='/';
    $path='checkout/';
    $allowed=[$path];
}
"""
INIT = """
if ($uri==='/checkout/') {
    define('OW_PORCH',true);
    $_SERVER['HTTP_HOST']=$_SERVER['SERVER_NAME']='offerwatch.invalid';
    $_SERVER['SERVER_PORT']='80';
    $_SERVER['SCRIPT_NAME']=$_SERVER['PHP_SELF']='/index.php';
    if ($_SERVER['HTTP_X_OW_PORCH']==='copy') {
        if ($_COOKIE) throw new RuntimeException('Not a new guest');
        $_GET['session']=$_SERVER['HTTP_X_OW_REF'];
    } elseif (count($_COOKIE)!==1 || !str_starts_with(array_key_first($_COOKIE),'wp_woocommerce_session_')) throw new RuntimeException('Invalid cookie');
}
"""
PAGE = """
if (defined('OW_PORCH') && OW_PORCH) {
    $page=(int)file_get_contents("$dir/porch-page");
    wp('page_id='.$page);
    if (!$page || !have_posts() || get_queried_object_id()!==$page || !is_checkout() ||
        get_current_user_id() || !WC()->session || WC()->session->get('order_awaiting_payment') || WC()->session->get('store_api_draft_order'))
        throw new RuntimeException('Expected new guest checkout');
    the_post();
    header('Content-Type: text/html; charset=UTF-8');
    echo '<!doctype html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">';
    wp_head();
    echo '</head><body ';body_class();echo '><main>';
    the_content();
    echo '</main>';
    wp_footer();
    echo '</body></html>';
    exit;
}
"""


def router(dest, source):
    path = t.router(dest, source)
    shutil.copyfile(
        s.lab.lab.ROOT / PHP, dest / "wordpress/wp-content/mu-plugins/lantern_porch.php"
    )
    text = path.read_text()
    for key, block in (
        ("elseif ($collection)", ALLOW),
        ("require ABSPATH.'wp-settings.php';", INIT),
        ("function ow_cart_counts()", PAGE),
    ):
        require(text.count(key) == 1, "Guard " + key)
        text = text.replace(key, block + key)
    path.write_text(text)
    return path


class Basket(t.p.Basket):
    def initial(self, seen, ref):
        self.link = self.cookie = None
        original = HTTPResponse.getheaders
        send = self.client.send

        def cookie(reply):
            heads = original(reply)
            for k, v in heads:
                if k.lower() == "set-cookie" and v.startswith(
                    "wp_woocommerce_session_"
                ):
                    self.cookie = v.split(";", 1)[0]
                if k.lower() == "x-ow-link":
                    self.link = v
            return heads

        def query(method, path, headers, body=None):
            if method == "GET" and not headers:
                headers = {"X-OW-Porch": "start"}
            return send(method, path, headers, body)

        with (
            patch.object(HTTPResponse, "getheaders", cookie),
            patch.object(self.client, "send", query),
        ):
            result = super().initial(seen, ref)
        require(self.cookie and self.link, "Unbound session")
        return result

    def page(self, mode):
        require(mode in ("same", "copy"), "Unknown handoff")
        conn = HTTPConnection("127.0.0.1", self.client.port, timeout=15)
        heads = {"X-OW-Lab": self.client.key, "X-OW-Porch": mode, "X-OW-Ref": self.link}
        if mode == "same":
            heads["Cookie"] = self.cookie
        start = millis()
        try:
            conn.request("GET", "/checkout/", headers=heads)
            with conn.getresponse() as reply:
                data = reply.read(3000000)
                require(
                    reply.status == 200
                    and data.startswith(b"<!doctype")
                    and data.endswith(b"</html>"),
                    f"Page error {reply.status} {len(data)}",
                )
        finally:
            conn.close()
        finish = millis()
        log = shop.store.read(self.client.metrics.with_name("porch-report"))
        return data, dict(log, start=start, finish=finish, bytes=len(data))
