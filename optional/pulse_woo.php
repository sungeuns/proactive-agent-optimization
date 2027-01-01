<?php
if (PHP_SAPI!=='cli' || $role!=='pulse_woo' || !defined('ABSPATH') ||
    !WP_HTTP_BLOCK_EXTERNAL || !DISABLE_WP_CRON || get_current_user_id()) exit(1);
require_once __DIR__.'/woo/patch.php';
offerwatch_patch_guard();
$op=$input['op'];
$plugin='offerwatch-pulse/offerwatch-pulse.php';
require_once ABSPATH.'wp-admin/includes/plugin.php';
if ($op==='activate') {
    $status=activate_plugin($plugin);
    if (is_wp_error($status) || !is_plugin_active($plugin)) throw new RuntimeException('Missing Pulse activation');
    ow_reply(['active'=>true]);
}
if ($op==='deactivate') {
    deactivate_plugins($plugin);
    ow_reply(['active'=>is_plugin_active($plugin)]);
}

function pulse_item(int $id): WC_Product {
    if ($id<10 || $id>21) exit(1);
    $product=wc_get_product($id);
    if (!$product || !$product->is_type('simple') || !str_starts_with($product->get_sku(),'PARCEL-')) exit(1);
    return $product;
}
if ($op==='inspect') {
    ow_reply(['option'=>(bool)get_option('offerwatch_pulse_scope_v1')]);
}
if ($op==='method-off' || $op==='method-on') {
    $zones=WC_Shipping_Zones::get_zones();
    $zone=new WC_Shipping_Zone(reset($zones)['zone_id']);
    $ids=get_option('ow_methods');
    if ($op==='method-off') {
        $zone->delete_shipping_method($ids['flat_rate']);
    } else {
        $ids['flat_rate']=$zone->add_shipping_method('flat_rate');
        update_option('ow_methods',$ids);
    }
    ow_reply(['methods'=>count($zone->get_shipping_methods(true))]);
}
$p=pulse_item(12);
switch ($op) {
    case 'regular':
    case 'excluded':
    case 'production':
        if ($op==='excluded') $p=pulse_item(21);
        $p->set_regular_price($op==='production'?'101500':'96500');
        break;
    case 'batch':
        foreach (range(10,21) as $id) {
            $q=pulse_item($id);
            $q->set_regular_price((string)(91000+$id));
            $q->save();
        }
        ow_reply(['saves'=>12]);
    case 'private':
    case 'publish':
        if (wp_update_post(['ID'=>12,'post_status'=>$op])!==12) exit(1);
        ow_reply(['status'=>get_post_status(12)]);
    case 'no-stock':
    case 'in-stock':
        $p->set_stock_status($op==='no-stock'?'outofstock':'instock');
        break;
    case 'sku':
    case 'revert-sku':
        $p->set_sku($op==='sku'?'PARCEL-NEW':'PARCEL-03');
        break;
    case 'schedule':
        $start=time()+4;
        $end=$start+4;
        $p->set_sale_price('88000');
        $p->set_date_on_sale_from($start);
        $p->set_date_on_sale_to($end);
        $p->save();
        ow_reply(['start'=>$start,'end'=>$end]);
    case 'raw-restore':
    case 'raw-control':
        // Intentional bypass in this synthetic fixture. No WP or WC writes via hooks.
        foreach (['_regular_price','_price'] as $key) {
            $rows=$wpdb->update($wpdb->postmeta,['meta_value'=>($op==='raw-restore'?'97000':'95000')],['post_id'=>12,'meta_key'=>$key]);
            if (1!==$rows) exit(1);
        }
        ow_reply(['updated'=>2]);
    default:
        exit(1);
}
$p->save();
ow_reply(['saved'=>$p->get_id()]);
