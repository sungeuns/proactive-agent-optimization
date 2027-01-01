<?php
// Local fixture only. The surrounding disposable bootstrap supplies the IDs.
if (PHP_SAPI !== 'cli' || !defined('ABSPATH') || !isset($role, $input)
    || !function_exists('sparse_ids') || !function_exists('zone_methods')
    || $role !== 'rung_edit' || !defined('WP_HTTP_BLOCK_EXTERNAL')
    || !WP_HTTP_BLOCK_EXTERNAL || !DISABLE_WP_CRON || get_current_user_id()
    || $_COOKIE || wp_get_environment_type() !== 'local') exit(1);
offerwatch_patch_guard();
offerwatch_meter_store();
offerwatch_meter_check(array_keys($input) === ['special','base','prices','members','missing']
    && in_array($input['special'], [0,200,249,250,275,276,299,300,301], true)
    && in_array($input['base'], [275,276,299,300,301], true)
    && in_array($input['missing'], [-1,4,5], true));
foreach (['prices','members'] as $field) {
    offerwatch_meter_check(is_array($input[$field]) && array_is_list($input[$field]) && count($input[$field]) === 8);
}
$allowed = [8699,8999,9000,9001,9199,9449,9499,9500,9501,9698,9699,9700,9701,9725,9750,9999];
foreach ($input['prices'] as $j=>$price) {
    offerwatch_meter_check(in_array($price, $allowed, true) && is_bool($input['members'][$j]));
}
$class = get_term_by('slug', 'ow-exempt', 'product_shipping_class');
offerwatch_meter_check($class && count(WC()->shipping()->get_shipping_classes()) === 1);
$ids = array_slice(sparse_ids(), 34, 8, true);
foreach (['63122'=>'special','04524'=>'base'] as $code=>$fee) {
    $key = zone_methods((string)$code)['flat_rate']->get_instance_option_key();
    $field = $fee === 'special' ? 'class_cost_'.$class->term_id : 'cost';
    $settings = get_option($key);
    offerwatch_meter_check(is_array($settings) && isset($settings[$field]));
    if ($settings[$field] !== (string)$input[$fee]) {
        $settings[$field] = (string)$input[$fee];
        offerwatch_meter_check(update_option($key, $settings) && get_option($key) === $settings);
    }
}
foreach ($ids as $sku=>$id) {
    $index = (int)substr($sku, 1) - 34;
    $p = wc_get_product($id);
    offerwatch_meter_check($p && get_class($p) === 'WC_Product_Simple' && $p->get_sku() === $sku
        && $p->get_regular_price('edit') === '11000' && $p->get_status() === 'publish');
    $price = (string)$input['prices'][$index];
    $member = $input['members'][$index] ? $class->term_id : 0;
    $stock = $index === $input['missing'] ? 'outofstock' : 'instock';
    if ($p->get_price('edit') !== $price || $p->get_stock_status('edit') !== $stock
        || (int)$p->get_shipping_class_id('edit') !== $member) {
        $p->set_sale_price($price);
        $p->set_price($price);
        $p->set_shipping_class_id($member);
        $p->set_stock_status($stock);
        offerwatch_meter_check($p->save() === $id);
    }
    $saved = new WC_Product_Simple($id);
    offerwatch_meter_check($saved->get_price('edit') === $price && $saved->get_sale_price('edit') === $price
        && $saved->is_on_sale() && $saved->get_stock_status('edit') === $stock
        && (int)$saved->get_shipping_class_id('edit') === $member);
}
ow_reply(['applied'=>true]);
