"""Prepare a disposable CLI WooCommerce store for joint price and stock trials."""

from pathlib import Path

from .woo import runtime

PLUGIN = runtime.ROOT / "woocommerce/offerwatch-firststock/offerwatch-firststock.php"
HERE = Path(__file__).resolve().parent

HOOK = """
if ($role==='firstinbox') {
    $_SERVER['REQUEST_URI']='/wp-json/wc/store/v1/cart';
    define('OW_FIRSTSTOCK_LAB',true);
    $GLOBALS['wp_filter']['muplugins_loaded'][1][]=[
        'function'=>static function(){ require __DIR__.'/stock.php'; },
        'accepted_args'=>0
    ];
}
"""

ACTIONS = """
if ($op==='seed' || $op==='commit') {
    $prices=$input['prices'];
    ib_ok(is_array($prices) && array_is_list($prices) && $prices && count($prices)<=10);
    foreach ($prices as $price) ib_ok(is_int($price) && $price>0 && $price<110000);
}
if ($op==='commit') {
    $ids=get_option('ow_ib_ids');
    $stock=$input['stock'];
    ib_ok(is_array($stock) && array_is_list($stock) && count($stock)===count($prices));
    foreach ($stock as $value) ib_ok(is_bool($value) || $value===null);
    $fee=$input['fee'];
    $ttl=$input['ttl'];
    ib_ok(is_array($ids) && count($prices)===count($ids) && is_int($fee)
        && $fee>=0 && $fee<1000000000 && is_int($ttl) && $ttl>=0 && $ttl<=3600);
    foreach ($ids as $slot=>$id) {
        $p=wc_get_product($id);
        $p->set_sale_price((string)$prices[$slot]);
        $p->set_price((string)$prices[$slot]);
        $p->set_stock_status($stock[$slot]===false?'outofstock':'instock');
        ib_ok($p->save()===$id && (int)wc_get_product($id)->get_price()===$prices[$slot]);
    }
    ib_shipping(110000,$fee);
    ow_reply(ow_firststock_publish(time()+$ttl,array_map(static fn($s)=>$s===null,$stock)));
}
if ($op==='export') ow_reply(ow_firststock_export());
"""


def prepare(folder):
    """Use runtime.store() with runtime.HERE temporarily patched to folder.

    ask('firstinbox', op=..., **args) supports seed(prices), commit(prices,fee,ttl,stock),
    export(), prime/return/fresh(slot,raw=False), end(). raw=True appends a private
    Store API body. Keep it in memory, never in a measurement or report.
    """
    path = Path(folder)
    boot = (runtime.HERE / "bootstrap.php").read_text()
    setup = "require ABSPATH.'wp-settings.php';"
    first = "if ($role==='discovery') {"
    if boot.count(setup) != 1 or boot.count(first) != 1:
        raise ValueError("Unexpected bootstrap")
    source = (HERE / "catch_renew_firstinbox_store.php").read_text()
    for a, b in [
        ("$op=$input['op'];", "$op=$input['op'];" + ACTIONS),
        (
            "if (!$errors || count($out)>1) break;",
            "if ($op==='return' || !$errors || count($out)>1) break;",
        ),
        ("$out=[];", "$cart=$op==='return'?$cart:$request('');\n    $out=[];"),
        ("&$bytes,&$token)", "&$bytes,&$token,&$body)"),
        (
            "$res=rest_do_request($req);\n        $codes[]",
            """if ($route==='' && array_key_exists('after',$GLOBALS['input'])) {
            $req->set_header('OfferWatch-After',(string)$GLOBALS['input']['after']);
        }
        $res=apply_filters('rest_post_dispatch',rest_do_request($req),rest_get_server(),$req);
        ib_ok(($res->get_headers()['Cache-Control']??null)==='private, no-store');
        $codes[]""",
        ),
        (
            "return [$slot,$at,time(),$codes,$bytes,$out];",
            """$extension=$cart['extensions']['offerwatch-firstwindow']??null;
    $result=[$slot,$at,time(),$codes,$bytes,$out,$extension];
    if (($GLOBALS['input']['raw']??false)===true) $result[]=$body;
    return $result;""",
        ),
    ]:
        if source.count(a) != 1:
            raise ValueError(a)
        source = source.replace(a, b)
    (path / "bootstrap.php").write_text(
        boot.replace(setup, HOOK + setup).replace(
            first, "if ($role==='firstinbox') require __DIR__.'/store.php';\n" + first
        )
    )
    (path / "store.php").write_text(source)
    (path / "stock.php").write_bytes(PLUGIN.read_bytes())
