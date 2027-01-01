<?php
// CLI fixture only. Never load testing operations as a plugin.
if (PHP_SAPI !== 'cli' || !defined('ABSPATH') || ABSPATH !== getenv('OW_LAB').'/wordpress/'
    || DB_HOST !== 'localhost:'.getenv('OW_LAB').'/store.sock' || get_current_user_id()
    || WP_HOME !== 'http://offerwatch.invalid' || !DISABLE_WP_CRON || !WP_HTTP_BLOCK_EXTERNAL
    || wp_get_environment_type() !== 'local' || WC_VERSION !== '11.4.1') exit(1);

function wl_need($ok) {
    if (!$ok) throw new RuntimeException('Unexpected isolated store state');
}

function wl_probe(array $query=[]): array {
    $at = (int) floor(microtime(true)*1000);
    $request = new WP_REST_Request('GET', '/offerwatch/v1/watchlist');
    $request->set_query_params($query);
    $reads = 0;
    $observe = static function ($sql) use (&$reads) {
        if (preg_match('/ow_(?:woocommerce_sessions|wc_orders|wc_order_addresses|woocommerce_order_items|wc_customer_lookup)\b/i', $sql)) {
            $reads++;
        }
        return $sql;
    };
    add_filter('query', $observe);
    $result = apply_filters('rest_post_dispatch', rest_do_request($request), rest_get_server(), $request);
    remove_filter('query', $observe);
    $body = $result->get_status() === 200 ? $result->get_data() : null;
    return [
        'at'=>$at, 'done'=>(int)floor(microtime(true)*1000), 'status'=>$result->get_status(),
        'cache'=>array_change_key_case($result->get_headers())['cache-control'] ?? null, 'body'=>$body,
        'customerTableQueries'=>$reads,
    ];
}

function wl_seed(): array {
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
    wl_need($method > 0);
    $key = "woocommerce_flat_rate_{$method}_settings";
    update_option($key, ['title'=>'Delivery','tax_status'=>'none','cost'=>'5000','type'=>'order']);
    update_option('wl_key', $key);
    $ids = [];
    for ($i=1; $i<=100; $i++) {
        $p = new WC_Product_Simple();
        $sku = sprintf('WL-%03d', $i);
        $p->set_sku($sku);
        $p->set_name('Example '.$sku);
        $p->set_status('publish');
        $p->set_virtual($i === 2);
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
    if ($op === 'seed') return wl_seed();
    if ($op === 'activate') {
        require_once ABSPATH.'wp-admin/includes/plugin.php';
        $name = 'offerwatch_renew_watchlist_woo.php';
        wl_need(activate_plugin($name) === null && is_plugin_active($name));
        return ['digest'=>hash_file('sha256', WP_PLUGIN_DIR.'/'.$name)];
    }
    $id = $input['id'];
    $key = get_option('wl_key');
    $p = wc_get_product($id);
    wl_need($p && $p->is_type('simple'));
    if ($op === 'write') {
        foreach ($input['values'] as $k=>$value) {
            $setter = 'set_'.$k;
            $p->$setter($value);
        }
        wl_need($p->save() === $id);
    }
    if ($op === 'fire') {
        $action = $input['action'];
        wl_need(in_array($action,['start','end'],true));
        do_action("wc_product_{$action}_scheduled_sale", $id);
    }
    if ($op === 'setting') update_option('woocommerce_'.$input['name_key'], $input['value']);
    if ($op === 'method') update_option($key, array_merge(get_option($key), $input['values']));
    if ($op === 'rate' && isset($input['fee'])) {
        update_option($key, array_merge(get_option($key), ['cost'=>$input['fee']]));
    }
    if ($op === 'filter') add_filter($input['name_key'], fn()=>$input['value']);
    if ($op === 'duplicate') {
        wl_need(update_post_meta($input['other'], '_sku', 'wl-001'));
        wl_need(wc_get_product($input['other'])->get_sku('edit') === 'wl-001');
    }
    if ($op === 'zone') {
        $zones = WC_Shipping_Zones::get_shipping_zones();
        $zone = reset($zones);
        switch ($input['change']) {
            case 'free':
                $instance = $zone->add_shipping_method('free_shipping');
                wl_need($instance > 0);
                update_option("woocommerce_free_shipping_{$instance}_settings",
                    ['requires'=>'min_amount','min_amount'=>'100000']);
                break;
            case 'default':
                $other = new WC_Shipping_Zone(0);
                $instance = $other->add_shipping_method('flat_rate');
                wl_need($instance > 0);
                break;
            case 'country':
                $zone->clear_locations();
                $zone->add_location('JP', 'country');
                $zone->save();
                break;
            case 'postcode':
                $zone->add_location('01000', 'postcode');
                $zone->save();
                break;
            case 'extra':
                $other = new WC_Shipping_Zone();
                $other->set_zone_name('Another fixture');
                $other->add_location('JP','country');
                $other->save();
                break;
        }
    }
    $probe = wl_probe($input['query'] ?? []);
    if ($op === 'zone') {
        switch ($input['change']) {
            case 'free': $zone->delete_shipping_method($instance); break;
            case 'country':
            case 'postcode':
                $zone->clear_locations();
                $zone->add_location('KR', 'country');
                $zone->save();
                break;
            case 'default': $other->delete_shipping_method($instance); break;
            case 'extra': $other->delete(); break;
        }
    }
    if ($op === 'rate') {
        // Independent reference calculation on a synthetic one-item package.
        $cost = (int)$p->get_price();
        $package = [
            'destination'=>['country'=>'KR','state'=>'','postcode'=>''],
            'contents'=>[['data'=>$p,'quantity'=>1,'line_total'=>$cost]],
            'contents_cost'=>$cost,
        ];
        $zone = WC_Shipping_Zones::get_zone_matching_package($package);
        $methods = $zone->get_shipping_methods(true);
        wl_need(count($methods) === 1);
        $rates = reset($methods)->get_rates_for_package($package);
        wl_need(count($rates) === 1);
        $probe['nativeFee'] = (int)reset($rates)->get_cost();
    }
    $current = wc_get_product($id);
    $probe['record'] = [
        'price'=>$current->get_price(), 'stored'=>$current->get_price('edit'),
        'stock'=>$current->get_stock_status(), 'isInStock'=>$current->is_in_stock(),
        'sale'=>$current->get_sale_price('edit'),
        'from'=>$current->get_date_on_sale_from('edit')?->getTimestamp(),
        'to'=>$current->get_date_on_sale_to('edit')?->getTimestamp(),
        'cost'=>get_option($key)['cost'],
    ];
    return $probe;
}
