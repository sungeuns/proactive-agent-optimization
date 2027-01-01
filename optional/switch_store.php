<?php
// Only in the local lab bootstrap. Reuse its existing isolated item and cart readers.
if (PHP_SAPI !== 'cli' || !defined('ABSPATH') || !isset($role, $input)
    || !function_exists('sparse_quote') || !WP_HTTP_BLOCK_EXTERNAL || !DISABLE_WP_CRON) exit(1);
offerwatch_patch_guard();
$ids = sparse_ids();
if ($role === 'switch_ids' && !$input) ow_reply(array_values($ids));
if (in_array($role, ['switch_schedule','switch_finish'], true)) {
    offerwatch_meter_check(array_keys($input) === ['until'] && is_int($input['until']) && !($input['until'] % 1000));
    $start = $role === 'switch_schedule';
    $until = intdiv($input['until'], 1000);
    $now = time();
    // Woo includes the final whole second. The public upper bound is exclusive.
    $through = $until - 1;
    $p = wc_get_product($ids['X38']);
    offerwatch_meter_check($p && get_class($p) === 'WC_Product_Simple' && $p->get_sku() === 'X38'
        && $p->get_regular_price() === '11000' && $p->get_status() === 'publish' && $p->is_in_stock());
    if ($start) {
        offerwatch_meter_check($until > $now + 1 && $until <= $now + 86400
            && in_array($p->get_price('edit'), ['9738','11000'], true));
        $p->set_sale_price('9738');
        $p->set_price('9738');
        $p->set_date_on_sale_from($now);
        $p->set_date_on_sale_to($through);
        $p->save();
    } else {
        offerwatch_meter_check($now >= $until && $p->get_date_on_sale_to()?->getTimestamp() === $through
            && $p->get_sale_price('edit') === '9738' && !$p->is_on_sale());
        wc_scheduled_sales();
    }
    wp_cache_flush();
    $fresh = new WC_Product_Simple($ids['X38']);
    offerwatch_meter_check($fresh->get_sku() === 'X38' && $fresh->is_on_sale() === $start
        && $fresh->get_price('edit') === ($start ? '9738' : '11000')
        && $fresh->get_date_on_sale_to()?->getTimestamp() === $through);
    ow_reply(['price'=>(int)$fresh->get_price('edit'), 'until'=>$input['until']]);
}
$term = get_term_by('slug', 'ow-exempt', 'product_shipping_class');
offerwatch_meter_check($term && count(WC()->shipping()->get_shipping_classes()) === 1);
$class = $term->term_id;
$key = zone_methods('63122')['flat_rate']->get_instance_option_key();
$extra = 'class_cost_'.$class;
$flat = get_option($key);
offerwatch_meter_check(in_array($flat['no_class_cost'], ['0','301'], true)
    && in_array($flat[$extra], ['0','301'], true)
    && $flat === ['title'=>'Fixed','cost'=>'0','tax_status'=>'none','type'=>'order',
        'no_class_cost'=>$flat['no_class_cost'], $extra=>$flat[$extra]]);
if ($role === 'switch_fees' && array_keys($input) === ['normal','special']) {
    foreach ($input as $value) offerwatch_meter_check(in_array($value, [0,301], true));
    $flat['no_class_cost'] = (string)$input['normal'];
    $flat[$extra] = (string)$input['special'];
    update_option($key, $flat);
    WC_Cache_Helper::get_transient_version('shipping', true);
    wp_cache_flush();
    $saved = get_option($key);
    offerwatch_meter_check($saved === $flat);
    ow_reply([(int)$saved['no_class_cost'], (int)$saved[$extra]]);
}
if ($role === 'switch_set' && array_keys($input) === ['indices']) {
    sparse_set($ids, $class, $input['indices']);
    ow_reply(['saved'=>count($input['indices'])]);
}
if ($role === 'switch_quote' && array_keys($input) === ['skus','postcode'] && is_string($input['postcode'])) {
    ow_reply(sparse_quote($ids, $class, $input['skus'], $input['postcode']));
}
if ($role === 'switch_check' && !$input) {
    require_once dirname(__DIR__).'/tools/switch.php';
    $writes = [];
    add_filter('query', static function($query) use (&$writes) {
        if (preg_match('/^\s*(UPDATE|INSERT|DELETE|TRUNCATE|CREATE|ALTER|DROP|REPLACE|RENAME)\b/i',$query,$match))
            $writes[] = strtoupper($match[1]);
        return $query;
    });
    $view = offerwatch_switch_read(array_values($ids));
    ow_reply(compact('view','writes'));
}
exit(1);
