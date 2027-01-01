<?php
// Included exclusively from a throwaway CLI bootstrap in /tmp.
require_once __DIR__.'/patch.php';
require_once __DIR__.'/fixture.php';
offerwatch_patch_guard();
if (!WP_HTTP_BLOCK_EXTERNAL || get_current_user_id() !== 0 || !get_option('ow_methods')
    || get_woocommerce_currency() !== 'KRW' || wc_get_price_decimals() !== 0
    || wc_get_product_id_by_sku('UTC') !== $input['id']) {
    throw new RuntimeException('Expected isolated fixture');
}
$c = new WC_Coupon('save10');
if (!$c->get_id() || $c->get_discount_type() !== 'fixed_cart') {
    throw new RuntimeException('No test coupon');
}
if ($input['close']) {
    $c->set_date_expires(time()-86400);
    $c->save();
    ow_reply(['expired'=>true]);
}
if (!is_int($input['amount']) || $input['amount'] < 1 || $input['amount'] > 10000
    || !is_int($input['threshold']) || $input['threshold'] < 90000 || $input['threshold'] > 100000
    || !is_bool($input['before_coupon'])) {
    throw new RuntimeException('Unsupported test');
}
$c->set_date_expires(null);
$c->set_amount($input['amount']);
$c->save();
$terms = ow_terms($input + ['cost'=>3000]);
$stored = new WC_Coupon($c->get_id());
$ids = get_option('ow_methods');
$free = get_option('woocommerce_free_shipping_'.$ids['free_shipping'].'_settings');
$flat = get_option('woocommerce_flat_rate_'.$ids['flat_rate'].'_settings');
if ($stored->get_date_expires() || $free['requires'] !== 'min_amount'
    || $flat['type'] !== 'order' || $flat['tax_status'] !== 'none') {
    throw new RuntimeException('Unverified conditions');
}
ow_reply(['amount'=>(int)$stored->get_amount(),'minimum'=>(int)$free['min_amount'],
    'fee'=>(int)$flat['cost'],'before'=>$free['ignore_discounts']==='yes']);
