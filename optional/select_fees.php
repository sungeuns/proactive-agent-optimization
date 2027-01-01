<?php
// Same synthetic amounts in the independent CLI cart and the local HTTP store.
if (!defined('ABSPATH') || !WP_HTTP_BLOCK_EXTERNAL || !DISABLE_WP_CRON ||
    !in_array(PHP_SAPI,['cli','cli-server'],true) || !getenv('OW_LAB') ||
    ABSPATH !== getenv('OW_LAB').'/wordpress/' || wp_get_environment_type() !== 'local') exit(1);
function ow_lab_packing_cost($id) {
    $values = get_option('ow_lab_packing');
    return is_array($values) ? ($values[$id - 10] ?? null) : null;
}
add_filter('offerwatch_packing_krw',static function($value,$p) {
    return ow_lab_packing_cost($p->get_id());
},10,2);
add_action('woocommerce_cart_calculate_fees',static function($cart) {
    if (count($cart->get_cart()) !== 1) return;
    foreach ($cart->get_cart() as $line) {
        $fee = ow_lab_packing_cost($line['product_id']);
        if (1===$line['quantity'] && $fee>0) $cart->add_fee('Guest packing',$fee,false);
    }
});
