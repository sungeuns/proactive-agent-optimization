<?php
// Allow only this synthetic rule, isolated Woo store and fixed test SKUs.
if (PHP_SAPI !== 'cli' || !defined('ABSPATH') || !WP_HTTP_BLOCK_EXTERNAL ||
    !DISABLE_WP_CRON || get_current_user_id() || $_COOKIE ||
    wp_get_environment_type() !== 'local' || WC_VERSION!=='11.4.1') exit(1);
require_once __DIR__.'/woo/patch.php';
offerwatch_patch_guard();
function rc_fixture_coupon(string $stage): array {
    $id=wc_get_coupon_id_by_code('save10');
    $coupon=new WC_Coupon($id);
    if (!$id || $coupon->get_discount_type()!=='fixed_cart' ||
        (int)$coupon->get_amount()!==10000 || $coupon->get_free_shipping()) exit(1);
    if ($stage==='describe') {
        $fields=['status','amount','discount_type','usage_limit','usage_count','usage_limit_per_user',
            'limit_usage_to_x_items','individual_use','free_shipping','exclude_sale_items','virtual',
            'date_expires','minimum_amount','maximum_amount','product_ids','excluded_product_ids',
            'product_categories','excluded_product_categories','email_restrictions'];
        $values=[];
        foreach ($fields as $name) {
            $v=$coupon->{'get_'.$name}();
            if ((is_array($v) && count($v)>0) || is_object($v)) exit(1);
            $values[$name]=$v;
        }
        return $values;
    }
    $items=[];
    foreach ([6,7,12] as $n) {
        $items[$n]=wc_get_product_id_by_sku(sprintf('L-BULK%03d',$n));
        if (!$items[$n]) exit(1);
    }
    [$allow,$block]=match($stage) {
        'block6'=>[[],[$items[6]]],
        'block67'=>[[],[$items[6],$items[7]]],
        'last'=>[[$items[12]],[]],
        'both'=>[[$items[6],$items[12]],[]],
        'again','expired','restricted','restored'=>[[],[]],
        default=>throw new RuntimeException('Unexpected stage'),
    };
    $coupon->set_product_ids($allow);
    $coupon->set_excluded_product_ids($block);
    $coupon->set_date_expires($stage==='expired' ? '2021-01-01' : null);
    $coupon->set_email_restrictions($stage==='restricted' ? ['synthetic@example.invalid'] : []);
    if ($coupon->save()!==$id) exit(1);
    $read=new WC_Coupon($id);
    if (array_map('intval',$read->get_product_ids())!==$allow ||
        array_map('intval',$read->get_excluded_product_ids())!==$block ||
        (bool)$read->get_date_expires()!==($stage==='expired') ||
        (bool)$read->get_email_restrictions()!==($stage==='restricted')) exit(1);
    return ['stage'=>$stage];
}
