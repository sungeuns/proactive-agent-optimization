<?php
/** Only fixture mutations. Never loaded by the HTTP server. */
require_once __DIR__.'/patch.php';
offerwatch_patch_guard();
if (!WP_HTTP_BLOCK_EXTERNAL || get_current_user_id()!==0) throw new RuntimeException('Expected offline store');
function qr_change($op) {
    $coupon=new WC_Coupon('save10');
    if (!$coupon->get_id()) throw new RuntimeException('Fixture coupon missing');
    switch ($op) {
        case 'more': $coupon->set_amount(15000); break;
        case 'raise': $coupon->set_minimum_amount(100001); break;
        case 'lower': $coupon->set_minimum_amount(100000); break;
        case 'spent': $coupon->set_usage_limit(1); $coupon->set_usage_count(1); break;
        case 'return': $coupon->set_usage_count(0); break;
        case 'restrict': $coupon->set_email_restrictions(['allowed@example.invalid']); break;
        case 'open': $coupon->set_email_restrictions([]); break;
        case 'expire': $coupon->set_date_expires('2021-01-01'); break;
        case 'renew': $coupon->set_date_expires(null); break;
        default: throw new RuntimeException('Unknown fixture edit');
    }
    if (!$coupon->save()) throw new RuntimeException('Coupon not saved');
    return ['ok'=>true];
}
