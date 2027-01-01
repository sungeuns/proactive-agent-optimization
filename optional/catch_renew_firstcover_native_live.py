"""Add time-bounded shipping coverage to disposable WooCommerce guest sessions."""

from pathlib import Path

from . import catch_renew_firstbasket_native_live as previous

runtime = previous.runtime
HERE = Path(__file__).resolve().parent
HOOK = HERE / "catch_renew_firstcover_native.php"

SETUP = """
require __DIR__.'/firstcover.php';
if (in_array($op, ['cover','covered','adjust'], true)) {
    $op='basket';
    $input['slots']=[];
}
if ($op==='basket') fc_install(($input['keep_cache']??false)===true);
"""

EDIT = """
    if ($input['op']==='adjust') {
        if (isset($input['postcode'])) {
            $address=['country'=>'KR','postcode'=>$input['postcode'],'state'=>''];
            $cart=$request('/update-customer',['shipping_address'=>$address,'billing_address'=>$address]);
        } elseif (isset($input['qty'])) {
            $cart=$request('/update-item',['key'=>$cart['items'][0]['key'],'quantity'=>$input['qty']]);
        } elseif (isset($input['extra'])) {
            $cart=$request('/add-item',['id'=>$ids[$input['extra']],'quantity'=>1]);
        } elseif (isset($input['coupon'])) {
            $cart=$request('/apply-coupon',['code'=>'lab3000']);
        } else ib_ok(false);
    }
"""


def prepare(folder):
    """Patch the temporary store before setting runtime.HERE to folder.

    Keep all FirstBasket ops. cover(key,ttl_ms,deadline_ms=optional) issues once.
    covered(key) reports support and a fresh current cart. As with basket, raw=True
    appends the private Store API response to the trace. Do not save this raw body.
    """
    previous.prepare(folder)
    path = Path(folder) / "store.php"
    src = path.read_text()
    marker = "$op=$input['op'];"
    rows = "    $rows=[];\n    foreach ($cart['items'] as $item)"
    final = "    if (($input['raw']??false)===true) $result[]=$body;\n    ow_reply($result);"
    for old, new in [
        (marker, marker + SETUP),
        (rows, EDIT + rows),
        (
            final,
            final.replace(
                "    ow_reply($result);",
                "    if ($input['op']!=='basket') fc_reply($input,$result,$cart);\n    ow_reply($result);",
            ),
        ),
    ]:
        if src.count(old) != 1:
            raise ValueError("Unexpected temporary store source")
        src = src.replace(old, new)
    (Path(folder) / "firstcover.php").write_bytes(HOOK.read_bytes())
    path.write_text(src)
