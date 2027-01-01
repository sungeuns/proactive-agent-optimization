<?php
/**
 * Local seller pilot. Run once per snapshot with a fresh WP-CLI process.
 * wp eval-file tools/meter.php 10,11,12
 * The operator vets the installation, audience, shipping scope and product IDs.
 */
if (PHP_SAPI !== 'cli' || !defined('ABSPATH')) {
    exit(1);
}

function offerwatch_meter_check($condition): void {
    if (!$condition) {
        throw new RuntimeException('Cannot establish a supported guest price and shipping policy.');
    }
}

function offerwatch_meter_won($value): int {
    offerwatch_meter_check(is_string($value) && preg_match('/^(0|[1-9][0-9]{0,11})(?:\.0+)?$/D', $value));
    return (int) $value;
}

function offerwatch_meter_store(): void {
    global $wp_filter;
    offerwatch_meter_check(defined('WC_ABSPATH') && did_action('wp_loaded') && get_current_user_id() === 0
        && !is_multisite() && get_option('active_plugins') === ['woocommerce/woocommerce.php']
        && !wp_get_mu_plugins() && get_woocommerce_currency() === 'KRW' && wc_get_price_decimals() === 0
        && wc_shipping_enabled() && isset(WC()->countries->get_shipping_countries()['KR'])
        && get_option('woocommerce_shipping_hide_rates_when_free') === 'yes');
    // Known extension points. The operator still needs to confirm a stock store.
    foreach (['woocommerce_before_calculate_totals', 'woocommerce_cart_calculate_fees',
        'woocommerce_package_rates', 'woocommerce_shipping_free_shipping_is_available',
        'woocommerce_shipping_flat_rate_is_available', 'woocommerce_product_get_price',
        'woocommerce_evaluate_shipping_cost_args', 'woocommerce_cart_shipping_packages'] as $tag) {
        foreach (($wp_filter[$tag]->callbacks ?? []) as $priority) {
            foreach ($priority as $entry) {
                $fn = new ReflectionFunction(Closure::fromCallable($entry['function']));
                $file = $fn->getFileName();
                offerwatch_meter_check($file && (str_starts_with($file, rtrim(WC_ABSPATH, '/').'/')
                    || str_starts_with($file, ABSPATH.WPINC.'/')));
            }
        }
    }
}

function offerwatch_meter_rules(): array {
    offerwatch_meter_store();
    $zones = array_values(WC_Shipping_Zones::get_zones());
    offerwatch_meter_check(count($zones) === 1);
    $zone = new WC_Shipping_Zone($zones[0]['zone_id']);
    $places = array_values($zone->get_zone_locations());
    offerwatch_meter_check(count($places) === 1 && $places[0]->type === 'country' && $places[0]->code === 'KR');
    return offerwatch_meter_rates($zone);
}

function offerwatch_meter_rates(WC_Shipping_Zone $zone): array {
    $methods = $zone->get_shipping_methods(true);
    offerwatch_meter_check(count($methods) === 2);
    $fee = $threshold = null;
    foreach ($methods as $method) {
        $config = get_option($method->get_instance_option_key());
        offerwatch_meter_check(is_array($config));
        if ($method->id === 'flat_rate' && get_class($method) === 'WC_Shipping_Flat_Rate') {
            offerwatch_meter_check(($config['type'] ?? '') === 'order' && ($config['tax_status'] ?? '') === 'none');
            foreach ($config as $k => $v) {
                if (in_array($k, ['title','type','tax_status','cost'], true)) continue;
                offerwatch_meter_check(($k === 'no_class_cost' || preg_match('/^class_cost_[0-9]+$/D', $k)) && $v === '');
            }
            $fee = offerwatch_meter_won($config['cost'] ?? null);
        } elseif ($method->id === 'free_shipping' && get_class($method) === 'WC_Shipping_Free_Shipping') {
            offerwatch_meter_check(($config['requires'] ?? '') === 'min_amount'
                && in_array($config['ignore_discounts'] ?? null, ['yes','no'], true)
                && !array_diff(array_keys($config), ['title','requires','ignore_discounts','min_amount']));
            $threshold = offerwatch_meter_won($config['min_amount'] ?? null);
        } else {
            offerwatch_meter_check(false);
        }
    }
    offerwatch_meter_check($fee !== null && $threshold !== null);
    return ['fee' => $fee, 'threshold' => $threshold];
}

function offerwatch_meter_ids(array $ids): void {
    offerwatch_meter_check(count($ids) >= 1 && count($ids) <= 100 && array_values($ids) === $ids);
    $prev = 0;
    foreach ($ids as $id) {
        offerwatch_meter_check(is_int($id) && $id > $prev && $id <= 9007199254740991);
        $prev = $id;
    }
}

function offerwatch_meter_products(array $ids, int $maxFee): array {
    $fields = ['id','type','sku','on_sale','prices','has_options','is_purchasable','is_in_stock','is_on_backorder'];
    $prices = ['price','regular_price','sale_price','price_range','currency_code','currency_symbol',
        'currency_minor_unit','currency_decimal_separator','currency_thousand_separator','currency_prefix','currency_suffix'];
    $req = new WP_REST_Request('GET', '/wc/store/v1/products');
    $req->set_query_params(['per_page' => 100, 'include' => $ids, 'orderby' => 'include', '_fields' => implode(',', $fields)]);
    $reply = rest_do_request($req);
    offerwatch_meter_check($reply->get_status() === 200);
    $rows = json_decode(wp_json_encode($reply->get_data()), true, 64, JSON_THROW_ON_ERROR);
    offerwatch_meter_check(is_array($rows) && count($rows) === count($ids));
    $seen = [];
    $products = [];
    foreach ($ids as $i => $id) {
        $p = wc_get_product($id);
        offerwatch_meter_check($p && get_class($p) === 'WC_Product_Simple' && $p->get_status() === 'publish'
            && $p->get_catalog_visibility() === 'visible' && get_post_field('post_password', $id, 'raw') === ''
            && !$p->get_shipping_class_id() && $p->needs_shipping() && !$p->is_virtual() && !$p->is_downloadable()
            && $p->get_tax_status() === 'none' && $p->get_backorders() === 'no' && !$p->has_options());
        $sku = $p->get_sku();
        offerwatch_meter_check(is_string($sku) && preg_match('/^[A-Za-z0-9][A-Za-z0-9._-]{0,49}$/D', $sku)
            && !isset($seen[strtolower($sku)]));
        $seen[strtolower($sku)] = true;
        $row = array_intersect_key($rows[$i], array_flip($fields));
        offerwatch_meter_check(count($row) === count($fields) && $row['id'] === $id && $row['sku'] === $sku
            && $row['type'] === 'simple' && $row['has_options'] === false && $row['is_on_backorder'] === false
            && $row['is_in_stock'] === $p->is_in_stock() && $row['is_purchasable'] === true
            && $row['on_sale'] === $p->is_on_sale() && is_array($row['prices']));
        $money = $row['prices'] = array_intersect_key($row['prices'], array_flip($prices));
        offerwatch_meter_check(count($money) === count($prices) && $money['currency_code'] === 'KRW'
            && $money['currency_minor_unit'] === 0 && $money['price_range'] === null
            && offerwatch_meter_won($money['price']) > 0
            && (string)offerwatch_meter_won($p->get_price()) === $money['price']
            && (int)$money['price'] + $maxFee < 1000000000000);
        $products[] = $row;
    }
    return $products;
}

function offerwatch_meter_read(array $ids): array {
    offerwatch_meter_ids($ids);
    $policy = offerwatch_meter_rules();
    return $policy + ['products' => offerwatch_meter_products($ids, $policy['fee'])];
}

if (defined('WP_CLI') && WP_CLI && isset($args)) {
    try {
        offerwatch_meter_check(is_array($args) && count($args) === 1 && is_string($args[0])
            && preg_match('/^[1-9][0-9]{0,15}(?:,[1-9][0-9]{0,15}){0,99}$/D', $args[0]));
        $meterResult = offerwatch_meter_read(array_map('intval', explode(',', $args[0])));
        echo wp_json_encode($meterResult, JSON_THROW_ON_ERROR), "\n";
    } catch (Throwable $error) {
        WP_CLI::error('Review the approved IDs, products and Korean guest shipping settings.');
    }
}
