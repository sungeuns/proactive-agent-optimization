<?php
// Activated by a CLI-only hook inside the temporary WooCommerce installation.
if (PHP_SAPI !== 'cli' || !defined('ABSPATH') || !WP_HTTP_BLOCK_EXTERNAL ||
    !DISABLE_WP_CRON || get_current_user_id() || $_COOKIE ||
    wp_get_environment_type() !== 'local' || WC_VERSION!=='11.4.1') exit(1);
require_once __DIR__.'/woo/patch.php';
offerwatch_patch_guard();

function rh_configure(string $stage): array {
    if ($stage==='prices') {
        $ids=[];
        for ($n=1;$n<=100;$n++) {
            $id=wc_get_product_id_by_sku(sprintf('L-BULK%03d',$n));
            $p=wc_get_product($id);
            if (!$id || !$p || !$p->is_type('simple') || $p->is_taxable() ||
                !$p->needs_shipping() || $p->get_price()!=='97000') exit(1);
            $price=(string)(100000+intdiv(9000*($n-1),99));
            $p->set_regular_price($price);
            $p->set_price($price);
            if ($p->save()!==$id) exit(1);
            $ids[]=$id;
        }
        return ['updated'=>count(array_unique($ids))];
    }
    $nums=match($stage) {
        'first'=>[1],
        'last'=>[100],
        'twentieth'=>[20],
        'cluster'=>range(91,100),
        'none'=>[0],
        default=>throw new RuntimeException('Unexpected condition'),
    };
    $allow=[];
    foreach ($nums as $n) {
        $sku=$n ? sprintf('L-BULK%03d',$n) : 'L-ASCII';
        $id=wc_get_product_id_by_sku($sku);
        if (!$id) exit(1);
        $allow[]=$id;
    }
    $key=wc_get_coupon_id_by_code('save10');
    $coupon=new WC_Coupon($key);
    if (!$key || $coupon->get_discount_type()!=='fixed_cart' ||
        (int)$coupon->get_amount()!==10000 || $coupon->get_free_shipping()) exit(1);
    $coupon->set_product_ids($allow);
    if ($coupon->save()!==$key || array_map('intval',(new WC_Coupon($key))->get_product_ids())!==$allow) exit(1);
    return ['stage'=>$stage];
}
