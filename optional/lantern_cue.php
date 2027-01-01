<?php
// Observation only within the CLI fixture. Do not attach this to a real checkout.
require_once __DIR__.'/lantern_check.php';
offerwatch_patch_guard();
if (PHP_SAPI!=='cli' || WC_VERSION!=='11.4.1' || wp_get_environment_type()!=='local') exit(1);

final class OW_Trial_Store extends WC_Coupon_Data_Store_CPT {
    public function check_and_hold_coupon($coupon) {
        $value=parent::check_and_hold_coupon($coupon);
        if (is_string($value) && str_starts_with($value,'_coupon_held_')) {
            do_action('ow_lab_hold_ok',$coupon->get_id());
        }
        return $value;
    }
}

function ow_cue(array $m): array {
    $target=ow_timed_coupon()->get_id();
    $pid=wc_get_product_id_by_sku('L-BULK006');
    $extra=[];
    add_action('woocommerce_update_product', static function($id) use ($pid,&$extra) {
        if ($id===$pid) $extra[]='product';
    });
    add_action('ow_lab_hold_ok', static function($id) use ($target,&$extra) {
        if ($id===$target) $extra[]='held';
    });
    add_filter('woocommerce_coupon_data_store',static function($store) {
        lt_assert($store==='WC_Coupon_Data_Store_CPT');
        return OW_Trial_Store::class;
    });
    if ($m['event']==='probe') {
        $one=ow_time_fixture(['op'=>'hold','index'=>0]);
        $two=ow_time_fixture(['op'=>'hold','index'=>1]);
        return ['ok'=>[$one['ok'],$two['ok']],'observed'=>$extra];
    }
    return ow_check_change($m['event'])+['extra'=>$extra];
}
