"""Local Store API field test, inside one bwrap namespace."""

from pathlib import Path

from .woo import runtime

PLUGIN = runtime.ROOT / "woocommerce/offerwatch-firstwindow/offerwatch-firstwindow.php"
HERE = Path(__file__).resolve().parent

HOOK = """
if ($role==='firstinbox') {
    $_SERVER['REQUEST_URI']='/wp-json/wc/store/v1/cart';
    define('OW_FIRSTWINDOW_LAB',true);
    $GLOBALS['wp_filter']['muplugins_loaded'][1][]=[
        'function'=>static function(){ require __DIR__.'/again.php'; },
        'accepted_args'=>0
    ];
}
"""

ACTIONS = """
if ($op==='confirm') {
    $id=get_option('ow_ib_ids')[$input['slot']];
    $until=time()+$input['ttl'];
    $batch=[];
    for ($i=0;$i<$input['count'];$i++) {
        $batch[]=ow_firstwindow_publish($id,$until);
    }
    ow_reply([$until,$batch]);
}
if ($op==='change') {
    $id=get_option('ow_ib_ids')[0];
    $p=wc_get_product($id);
    $p->set_sale_price((string)$input['price']);
    $p->set_price((string)$input['price']);
    ib_ok($p->save()===$id);
    ib_shipping($input['minimum'],$input['fee']);
    ow_reply([(int)wc_get_product($id)->get_price()]);
}
"""


def prepare(path):
    boot = (runtime.HERE / "bootstrap.php").read_text()
    setup = "require ABSPATH.'wp-settings.php';"
    first = "if ($role==='discovery') {"
    if boot.count(setup) != 1 or boot.count(first) != 1:
        raise ValueError("Unexpected bootstrap")
    source = (HERE / "catch_renew_firstinbox_store.php").read_text()
    for a, b in [
        (
            "$res=rest_do_request($req);\n        $codes[]",
            """if ($route==='' && array_key_exists('after',$GLOBALS['input'])) {
            $req->set_header('OfferWatch-After',(string)$GLOBALS['input']['after']);
        }
        $res=rest_do_request($req);
        $codes[]""",
        ),
        ("$op=$input['op'];", "$op=$input['op'];" + ACTIONS),
        (
            "$t=$cart['totals'];",
            "$t=$cart['totals']; $extension=$cart['extensions']['offerwatch-firstwindow']??null;",
        ),
        ("$codes,$bytes,$out];", "$codes,$bytes,$out,$extension];"),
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
    (path / "again.php").write_bytes(PLUGIN.read_bytes())
