<?php
// Only an in-process WooCommerce test fixture. No request can select a mutation.
if (PHP_SAPI!=='cli' || !defined('ABSPATH') || !WP_HTTP_BLOCK_EXTERNAL ||
    !DISABLE_WP_CRON || get_current_user_id() || $role!=='pin') exit(1);
require_once __DIR__.'/woo/patch.php';
offerwatch_patch_guard();
if (!in_array($input['op'],['drop','withdraw','high','return'],true) || count($input['ids'])!==100) exit(1);
$changed=[];
foreach ($input['ids'] as $n=>$id){
    if ($input['op']!=='drop' && $n>=3 && $n!==50) continue;
    $p=wc_get_product($id);
    if (!$p || $p->get_regular_price()!=='97000' || !$p->is_type('simple') || !str_starts_with($p->get_sku(),'L-')) exit(1);
    switch($input['op']){
        case 'drop':
            if ($n<90) $p->set_sale_price('94000');
            if ($n>=80 && $n<90) $p->set_stock_status('outofstock');
            break;
        case 'withdraw':
            if ($n===0) $p->set_sale_price('');
            elseif ($n===1) $p->set_sku('L-OTHER');
            elseif ($n===2) $p->set_slug('different-product');
            else continue 2;
            break;
        case 'high':
        case 'return':
            if ($n!==50) continue 2;
            $p->set_sale_price($input['op']==='high'?'':'94000');
            break;
    }
    $p->save();
    $changed[]=$id;
}
ow_reply(['changed'=>$changed]);
