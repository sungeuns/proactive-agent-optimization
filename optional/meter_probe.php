<?php
// All mutations in this file apply only to the private, disposable fixture.
require_once __DIR__.'/woo/patch.php';
offerwatch_patch_guard();
if (!WP_HTTP_BLOCK_EXTERNAL || wp_get_environment_type() !== 'local'
    || get_current_user_id() !== 0 || $role !== 'meter_probe') exit(1);
$methods = get_option('ow_methods');
if (!is_array($methods) || count($methods)!==2) exit(1);
$flat = 'woocommerce_flat_rate_'.$methods['flat_rate'].'_settings';
$free = 'woocommerce_free_shipping_'.$methods['free_shipping'].'_settings';
function meter_probe_option(string $key, array $delta): void {
    $settings = get_option($key);
    if (!is_array($settings) || !update_option($key, array_replace($settings, $delta))) exit(1);
}
$op = $input['op'] ?? '';
switch ($op) {
case 'observe':
    require_once dirname(__DIR__).'/tools/meter.php';
    $writes = [];
    add_filter('query', static function($query) use (&$writes){
        if (preg_match('/^\s*(UPDATE|INSERT|DELETE|TRUNCATE|CREATE|ALTER|DROP|REPLACE|RENAME)\b/i',$query,$m))
            $writes[] = strtoupper($m[1]);
        return $query;
    });
    $data = offerwatch_meter_read([10,11,12,13,14]);
    ow_reply(['data'=>$data,'writes'=>$writes]);
case 'formula': meter_probe_option($flat, ['cost'=>'3000 * [qty]']); break;
case 'fraction': meter_probe_option($flat, ['cost'=>'2999.50']); break;
case 'classCost': meter_probe_option($flat, ['no_class_cost'=>'2000']); break;
case 'rateTax': meter_probe_option($flat, ['tax_status'=>'taxable']); break;
case 'coupon': meter_probe_option($free, ['requires'=>'either']); break;
case 'badLimit': meter_probe_option($free, ['min_amount'=>'-50']); break;
case 'freeVisible':
    if (!update_option('woocommerce_shipping_hide_rates_when_free', 'no')) exit(1);
    break;
case 'freeHidden':
    if (!update_option('woocommerce_shipping_hide_rates_when_free', 'yes')) exit(1);
    break;
case 'products':
    foreach (['tax','virtual','hidden','backorder','password'] as $i=>$case) {
        $p = wc_get_product(15+$i);
        if (!$p || $p->get_sku() !== 'B'.$i) exit(1);
        if ($case==='tax') $p->set_tax_status('taxable');
        if ($case==='virtual') $p->set_virtual(true);
        if ($case==='hidden') $p->set_catalog_visibility('hidden');
        if ($case==='backorder') {
            $p->set_manage_stock(true);
            $p->set_stock_quantity(1);
            $p->set_backorders('yes');
        }
        if ($case==='password') wp_update_post(['ID'=>$p->get_id(),'post_password'=>'sample-only']);
        else $p->save();
        if ($case==='backorder' && wc_get_product(15+$i)->get_backorders('edit')!=='yes') exit(1);
    }
    break;
case 'regional':
    $zone = new WC_Shipping_Zone();
    $zone->set_zone_name('Lab regional');
    $zone->add_location('KR','country');
    $zone->add_location('03000','postcode');
    $zone->save();
    break;
default: exit(1);
}
WC_Cache_Helper::get_transient_version('shipping',true);
ow_reply(['applied'=>$op]);
