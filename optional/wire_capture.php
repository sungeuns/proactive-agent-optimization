<?php
// Only in the disposable shop's CLI process. Return a local hint in the fixture reply.
if (PHP_SAPI !== 'cli' || $role !== 'nativewatch' || !defined('ABSPATH') ||
    !WP_HTTP_BLOCK_EXTERNAL || !DISABLE_WP_CRON || wp_get_environment_type() !== 'local' ||
    get_current_user_id() || home_url() !== 'http://offerwatch.invalid') exit(1);
$GLOBALS['wire_capture']=[];
add_action('woocommerce_update_product', static function ($id,$object) {
    if ((int)$id !== 11) return;
    $GLOBALS['wire_updates'][]=[
        'at'=>(int)floor(microtime(true)*1000),
        'object'=>(int)$object->get_price('edit'),
        'stored'=>(int)(new WC_Product_Simple(11))->get_price('edit'),
    ];
},100,2);
// Scheduled starts persist _price only after the product save hook has returned.
add_action('shutdown',static function () {
    if (empty($GLOBALS['wire_updates'])) return;
    $p=new WC_Product_Simple(11);
    if ($p->get_sku('edit') !== 'LEAD-B' || $p->get_status('edit') !== 'publish' ||
        $p->get_catalog_visibility('edit') !== 'visible' || get_post_field('post_password',11,'raw') !== '' ||
        !$p->is_in_stock() || $p->backorders_allowed() || !$p->is_purchasable() ||
        get_woocommerce_currency() !== 'KRW' || !$p->is_on_sale()) return;
    $unit=$p->get_sale_price('edit');
    $start=$p->get_date_on_sale_from('edit')?->getTimestamp();
    $end=$p->get_date_on_sale_to('edit')?->getTimestamp();
    $modified=$p->get_date_modified('edit')?->getTimestamp();
    $now=(int)floor(microtime(true)*1000);
    if (!$start || !$end || !$modified || $start*1000 > $now || $end*1000 <= $now ||
        $end-$start>30*DAY_IN_SECONDS || $modified*1000 > $now || $now-$modified*1000>=60000 ||
        !preg_match('/^[1-9][0-9]{0,10}$/D',(string)$unit) || $p->get_price('edit') !== $unit) return;
    $GLOBALS['wire_capture'][]=['at'=>$now,'event'=>['product'=>$p->get_id(),'sku'=>$p->get_sku('edit'),
        'origin'=>'https://offerwatch.invalid','kind'=>'active','modified'=>$modified,
        'start'=>$start,'end'=>$end,'unit'=>(int)$unit]];
},100);
