<?php
// Two synthetic, mutually exclusive coupons in a private CLI store.
require_once __DIR__.'/woo/patch.php';
require_once __DIR__.'/woo/fixture.php';
offerwatch_patch_guard();
if (!WP_HTTP_BLOCK_EXTERNAL || get_current_user_id() !== 0 || !get_option('ow_methods')
    || get_woocommerce_currency() !== 'KRW' || wc_get_price_decimals() !== 0
    || wc_get_product_id_by_sku('UTC') !== $input['id']
    || !in_array($input['scenario'], ['early','loss','restricted'], true)) {
    throw new RuntimeException('Unexpected store');
}
$rules=ow_terms(['cost'=>3000,'threshold'=>100000,'before_coupon'=>false]);
$start=time();
$offers=[];
foreach (['save10','one'] as $index=>$name) {
    $c=new WC_Coupon($name);
    if (!$c->get_id() || $c->get_discount_type()!=='fixed_cart') {
        throw new RuntimeException('Missing fixed coupon');
    }
    $exclusive=$start+($index===0?5:10);
    // This Woo version rejects only when time() > stored seconds.
    $c->set_date_expires($exclusive-1);
    $c->set_individual_use(true);
    $c->set_amount($index===1?1000:($input['scenario']==='loss'?2000:5000));
    $c->set_email_restrictions($index===0 && $input['scenario']==='restricted'?['test@example.invalid']:[]);
    $c->save();
    $saved=new WC_Coupon($c->get_id());
    if (!$saved->get_individual_use() || !$saved->get_date_expires()) throw new RuntimeException('Bad coupon');
    $offers[]=['id'=>$index===0?'A':'B','start'=>$start,
        'end'=>$saved->get_date_expires()->getTimestamp()+1,'amount'=>(string)$saved->get_amount()];
}
ow_reply(['offers'=>$offers,'rules'=>$rules,'registered'=>$start]);
