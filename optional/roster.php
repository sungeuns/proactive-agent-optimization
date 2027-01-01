<?php
// The temporary, CLI-only WooCommerce store is guarded by roster_native.php.
require_once __DIR__.'/roster_native.php';
offerwatch_patch_guard();
function roster_select(int $position,string $policy): array {
    roster_require($position>=0 && $position<=12 && in_array($policy,['normal','email','expired'],true));
    $id=(int)wc_get_coupon_id_by_code('save10');
    $coupon=new WC_Coupon($id);
    roster_require($id>0 && $coupon->get_code()==='save10' && $coupon->get_discount_type()==='fixed_cart' &&
        (string)$coupon->get_amount()==='10000' && !$coupon->get_free_shipping());
    $sku=$position?sprintf('L-BULK%03d',$position):'L-ASCII';
    $pid=wc_get_product_id_by_sku($sku);
    roster_require((bool)$pid);
    $coupon->set_product_ids([$pid]);
    $coupon->set_excluded_product_ids([]);
    $coupon->set_date_created(strtotime('2026-12-01T10:02:03Z'));
    $coupon->set_date_expires(strtotime($policy==='expired'?'2026-12-02T10:02:03Z':'2030-01-02T10:02:03Z'));
    $coupon->set_email_restrictions($policy==='email'?['lab@example.invalid']:[]);
    $coupon->set_individual_use(true);
    roster_require($coupon->save()===$id);
    return ['applied'=>$position];
}
