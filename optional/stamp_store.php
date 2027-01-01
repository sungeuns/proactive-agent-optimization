<?php
// Only the eight test items and a single unrelated control are mutable.
// Loaded through the private patrol lab bootstrap, never a site endpoint.
if (PHP_SAPI !== 'cli' || !defined('ABSPATH') || !isset($role, $input)
    || !function_exists('sparse_ids') || !function_exists('zone_methods')
    || $role !== 'stamp_edit' || !WP_HTTP_BLOCK_EXTERNAL || !DISABLE_WP_CRON
    || get_current_user_id() || $_COOKIE || wp_get_environment_type() !== 'local') exit(1);
offerwatch_patch_guard();
offerwatch_meter_store();
offerwatch_meter_check(array_keys($input) === ['codes','members','missing','special','minimum','outside']
    && is_string($input['codes']) && preg_match('/^[A-DL]{8}$/D', $input['codes'])
    && is_string($input['members']) && preg_match('/^[01]{8}$/D', $input['members'])
    && in_array($input['missing'], [-1,4,5], true) && in_array($input['special'], [0,301], true)
    && in_array($input['minimum'], [9701,20000], true) && is_bool($input['outside']));
$catalog = sparse_ids();
$class = get_term_by('slug', 'ow-exempt', 'product_shipping_class');
offerwatch_meter_check($class && count(WC()->shipping()->get_shipping_classes()) === 1);

$flat = zone_methods('63122')['flat_rate']->get_instance_option_key();
$free = zone_methods('04524')['free_shipping']->get_instance_option_key();
$extra = 'class_cost_'.$class->term_id;
foreach ([[$flat, $extra, (string)$input['special']], [$free, 'min_amount', (string)$input['minimum']]] as [$key,$name,$amount]) {
    $settings = get_option($key);
    offerwatch_meter_check(is_array($settings) && isset($settings[$name]));
    if ($settings[$name] !== $amount) {
        $settings[$name] = $amount;
        offerwatch_meter_check(update_option($key, $settings) && get_option($key) === $settings);
    }
}

$prices = ['A'=>'9700','B'=>'9701','C'=>'9702','D'=>'9703','L'=>'9699'];
foreach ([34,35,36,37,38,39,40,41,90] as $i) {
    $sku = 'X'.$i;
    $id = $catalog[$sku];
    $index = $i - 34;
    $p = wc_get_product($id);
    offerwatch_meter_check($p && get_class($p) === 'WC_Product_Simple' && $p->get_sku() === $sku
        && $p->get_regular_price('edit') === '11000' && $p->get_status() === 'publish');
    $price = $i === 90 ? ($input['outside'] ? '9400' : '9790') : $prices[$input['codes'][$index]];
    $group = ($i !== 90 && $input['members'][$index] === '1') ? $class->term_id : 0;
    $stock = $input['missing'] === $index ? 'outofstock' : 'instock';
    if ($p->get_price('edit') !== $price || $p->get_stock_status('edit') !== $stock
        || (int)$p->get_shipping_class_id('edit') !== $group) {
        $p->set_sale_price($price);
        $p->set_price($price);
        $p->set_shipping_class_id($group);
        $p->set_stock_status($stock);
        offerwatch_meter_check($p->save() === $id);
    }
    $saved = new WC_Product_Simple($id);
    offerwatch_meter_check($saved->get_price('edit') === $price && $saved->get_sale_price('edit') === $price
        && $saved->is_on_sale() && $saved->get_stock_status('edit') === $stock
        && (int)$saved->get_shipping_class_id('edit') === $group);
}
ow_reply(['applied'=>true]);
