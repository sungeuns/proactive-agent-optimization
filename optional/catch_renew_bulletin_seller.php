<?php
// Disposable WooCommerce fixture. This file never goes in the plugin ZIP.
if (PHP_SAPI !== 'cli' || !defined('ABSPATH') || ABSPATH !== getenv('OW_LAB').'/wordpress/'
    || DB_HOST !== 'localhost:'.getenv('OW_LAB').'/store.sock' || get_current_user_id()
    || WP_HOME !== 'http://offerwatch.invalid' || !DISABLE_WP_CRON || !WP_HTTP_BLOCK_EXTERNAL
    || wp_get_environment_type() !== 'local' || WC_VERSION !== '11.4.1') exit(1);

function bu_need($ok) {
    if (!$ok) throw new RuntimeException('Unexpected isolated store state');
}

function bu_probe(string $route, array $query): array {
    $request = new WP_REST_Request('GET', '/offerwatch/v1/'.$route);
    $request->set_query_params($query);
    $reads = 0;
    $observe = static function ($sql) use (&$reads) {
        if (preg_match('/ow_(?:woocommerce_sessions|wc_orders|wc_order_addresses|woocommerce_order_items|wc_customer_lookup)\b/i', $sql)) {
            $reads++;
        }
        return $sql;
    };
    $at = (int) floor(microtime(true)*1000);
    add_filter('query', $observe);
    $result = apply_filters('rest_post_dispatch', rest_do_request($request), rest_get_server(), $request);
    remove_filter('query', $observe);
    return [
        'at'=>$at, 'done'=>(int)floor(microtime(true)*1000), 'status'=>$result->get_status(),
        'cache'=>array_change_key_case($result->get_headers())['cache-control'] ?? null,
        'body'=>$result->get_status() === 200 ? $result->get_data() : null,
        'customerTableQueries'=>$reads,
    ];
}

function bu_seed(): array {
    foreach (['currency'=>'KRW','price_num_decimals'=>'0','price_decimal_sep'=>'.',
        'price_thousand_sep'=>',','default_country'=>'KR','hide_out_of_stock_items'=>'no',
        'enable_coupons'=>'no','calc_taxes'=>'no','manage_stock'=>'yes'] as $k=>$v) {
        update_option('woocommerce_'.$k,$v);
    }
    $zone = new WC_Shipping_Zone();
    $zone->set_zone_name('Synthetic Korea');
    $zone->add_location('KR', 'country');
    $zone->save();
    $method = $zone->add_shipping_method('flat_rate');
    bu_need($method > 0);
    $key = "woocommerce_flat_rate_{$method}_settings";
    update_option($key, ['title'=>'Delivery','tax_status'=>'none','cost'=>'5000','type'=>'order']);
    update_option('bu_key', $key);
    $ids = [];
    for ($i=1; $i<=305; $i++) {
        $p = new WC_Product_Simple();
        $sku = sprintf('BU-%03d', $i);
        $p->set_sku($sku);
        $p->set_name('Example '.$sku);
        $p->set_status('publish');
        $p->set_virtual($i === 3);
        $p->set_tax_status('none');
        $p->set_regular_price('120000');
        $p->set_price('120000');
        $p->set_manage_stock(true);
        $p->set_stock_quantity(7);
        $p->set_stock_status('instock');
        $ids[] = $p->save();
    }
    return $ids;
}

function ow_native_feed(array $input): array {
    $op = $input['op'];
    if ($op === 'seed') return bu_seed();
    if ($op === 'activate') {
        require_once ABSPATH.'wp-admin/includes/plugin.php';
        $name = 'offerwatch_renew_bulletin_woo.php';
        bu_need(activate_plugin($name) === null && is_plugin_active($name));
        return ['digest'=>hash_file('sha256', WP_PLUGIN_DIR.'/'.$name)];
    }
    foreach ($input['set'] as [$ids, $changes]) {
        foreach ($ids as $id) {
            $p = wc_get_product($id);
            bu_need($p && $p->is_type('simple'));
            foreach ($changes as $key=>$value) {
                $setter = 'set_'.$key;
                $p->$setter($value);
            }
            bu_need($p->save() === $id);
        }
    }
    if (isset($input['setting'])) {
        [$k,$v] = $input['setting'];
        update_option('woocommerce_'.$k,$v);
    }
    if (isset($input['shipping'])) {
        $key = get_option('bu_key');
        update_option($key, array_merge(get_option($key),$input['shipping']));
    }
    if (isset($input['filter'])) {
        [$k,$v] = $input['filter'];
        add_filter($k, fn()=>$v);
    }
    $result = [];
    foreach (['bulletin','catalog'] as $path) {
        $result[$path] = bu_probe($path,$input['query'] ?? []);
    }
    $p = wc_get_product($input['first']);
    $result['price'] = [(int)$p->get_price('edit'),(int)$p->get_price()];
    return $result;
}
