<?php
/**
 * Read-only pilot for a trusted stock WooCommerce staging installation.
 * wp --skip-packages eval-file tools/switch.php 10,11,12
 * An operator vets the store, selected public SKUs and disclosure of the
 * class split. One guest item at a time, no coupons, no customer data.
 */
if (PHP_SAPI !== 'cli' || !defined('ABSPATH')) exit(1);
(static function () {
    // Keep this command's arguments out of the single-zone dispatcher.
    require_once __DIR__.'/meter.php';
})();

function offerwatch_switch_fees(WC_Shipping_Zone $zone, WP_Term $class): array {
    $methods = $zone->get_shipping_methods(false);
    offerwatch_meter_check(count($methods) === 2);
    $normal = $special = $minimum = null;
    foreach ($methods as $method) {
        offerwatch_meter_check($method->enabled === 'yes');
        $cfg = get_option($method->get_instance_option_key());
        offerwatch_meter_check(is_array($cfg));
        if ($method->id === 'free_shipping' && get_class($method) === 'WC_Shipping_Free_Shipping') {
            offerwatch_meter_check(($cfg['requires'] ?? '') === 'min_amount'
                && in_array($cfg['ignore_discounts'] ?? null, ['yes','no'], true)
                && !array_diff(array_keys($cfg), ['title','requires','ignore_discounts','min_amount']));
            $minimum = offerwatch_meter_won($cfg['min_amount'] ?? null);
        } else {
            // A single unit belongs to at most one class. Both calculation
            // modes therefore add exactly one surcharge to the base price.
            $key = 'class_cost_'.$class->term_id;
            offerwatch_meter_check($method->id === 'flat_rate' && get_class($method) === 'WC_Shipping_Flat_Rate'
                && in_array($cfg['type'] ?? null, ['order','class'], true)
                && ($cfg['tax_status'] ?? '') === 'none'
                && !array_diff(array_keys($cfg), ['title','type','tax_status','cost','no_class_cost',$key]));
            $base = offerwatch_meter_won($cfg['cost'] ?? null);
            // WooCommerce can fall back to legacy slug-based costs. Do not
            // silently interpret those or formulas as an absent surcharge.
            $legacy = 'class_cost_'.$class->slug;
            offerwatch_meter_check($legacy === $key || $method->get_option($legacy, '') === '');
            $fees = [];
            foreach (['no_class_cost', $key] as $field) {
                $value = array_key_exists($field, $cfg) ? $cfg[$field] : '';
                offerwatch_meter_check(is_string($value) && $method->get_option($field, '') === $value);
                $fees[] = $base + ($value === '' ? 0 : offerwatch_meter_won($value));
            }
            [$normal, $special] = $fees;
        }
        foreach ($cfg as $field=>$value) {
            if ($field !== 'title') offerwatch_meter_check($method->get_option($field) === $value);
        }
    }
    offerwatch_meter_check(isset($normal, $special, $minimum) && max($normal, $special) < 1000000000000);
    return [$normal, $special, $minimum];
}

function offerwatch_switch_zones(WP_Term $class): array {
    // The simpler zone export rejects all class charges. Verify the same
    // postcode precedence here and inspect the class-aware methods separately.
    $zones = WC_Shipping_Zones::get_zones();
    offerwatch_meter_check(count($zones) === 2 && !(new WC_Shipping_Zone(0))->get_shipping_methods(false));
    $base = $exception = $code = null;
    foreach ($zones as $record) {
        $zone = new WC_Shipping_Zone($record['zone_id']);
        $places = [];
        foreach ($zone->get_zone_locations() as $place) {
            offerwatch_meter_check(!isset($places[$place->type]));
            $places[$place->type] = $place->code;
        }
        offerwatch_meter_check(($places['country'] ?? '') === 'KR');
        if (count($places) === 1) {
            $base = $zone;
        } else {
            $code = $places['postcode'] ?? '';
            offerwatch_meter_check(count($places) === 2 && is_string($code) && preg_match('/^[0-9]{5}$/D', $code));
            $exception = $zone;
        }
    }
    offerwatch_meter_check($base && $exception && $exception->get_zone_order() < $base->get_zone_order());
    $other = $code === '04524' ? '63122' : '04524';
    foreach ([[$code, $exception], [$other, $base]] as [$postcode, $expected]) {
        $zone = WC_Shipping_Zones::get_zone_matching_package([
            'destination'=>['country'=>'KR','state'=>'','postcode'=>$postcode],
        ]);
        offerwatch_meter_check($zone->get_id() === $expected->get_id());
    }
    return ['default'=>offerwatch_switch_fees($base, $class), $code=>offerwatch_switch_fees($exception, $class)];
}

function offerwatch_switch_items(array $ids, WP_Term $class, int $maxFee): array {
    $req = new WP_REST_Request('GET', '/wc/store/v1/products');
    $req->set_query_params(['per_page'=>100, 'include'=>$ids, 'orderby'=>'include',
        '_fields'=>'id,type,sku,on_sale,prices,has_options,is_purchasable,is_in_stock,is_on_backorder']);
    $reply = rest_do_request($req);
    offerwatch_meter_check($reply->get_status() === 200);
    $rows = json_decode(wp_json_encode($reply->get_data()), true, 64, JSON_THROW_ON_ERROR);
    offerwatch_meter_check(is_array($rows) && array_is_list($rows) && count($rows) === count($ids));
    $items = $seen = [];
    foreach ($ids as $i=>$id) {
        $p = wc_get_product($id);
        offerwatch_meter_check($p && get_class($p) === 'WC_Product_Simple' && $p->get_status() === 'publish'
            && $p->get_catalog_visibility() === 'visible' && get_post_field('post_password', $id, 'raw') === ''
            && $p->needs_shipping() && !$p->is_virtual() && !$p->is_downloadable() && !$p->has_options()
            && $p->get_tax_status() === 'none' && $p->get_backorders() === 'no');
        $sku = $p->get_sku();
        offerwatch_meter_check(is_string($sku) && preg_match('/^[A-Za-z0-9][A-Za-z0-9._-]{0,49}$/D', $sku)
            && !isset($seen[strtolower($sku)]) && wc_get_product_id_by_sku($sku) === $id);
        $seen[strtolower($sku)] = true;
        $has = (int)$p->get_shipping_class_id() === $class->term_id;
        offerwatch_meter_check(($has || !$p->get_shipping_class_id())
            && $p->get_shipping_class() === ($has ? $class->slug : '')
            && wp_get_object_terms($id, 'product_shipping_class', ['fields'=>'ids']) === ($has ? [$class->term_id] : []));
        $row = $rows[$i];
        offerwatch_meter_check($row['id'] === $id && $row['sku'] === $sku && $row['type'] === 'simple'
            && $row['has_options'] === false && $row['is_on_backorder'] === false
            && $row['is_purchasable'] === true && $row['is_in_stock'] === $p->is_in_stock()
            && $row['on_sale'] === $p->is_on_sale() && is_array($row['prices']));
        $money = $row['prices'];
        $price = offerwatch_meter_won($p->get_price());
        $regular = offerwatch_meter_won($p->get_regular_price());
        offerwatch_meter_check($money['currency_code'] === 'KRW' && $money['currency_minor_unit'] === 0
            && array_key_exists('price_range', $money) && $money['price_range'] === null
            && $money['price'] === (string)$price && $money['regular_price'] === (string)$regular
            && $price > 0 && $price + $maxFee < 1000000000000);
        if ($row['on_sale']) {
            offerwatch_meter_check($price < $regular && $money['sale_price'] === (string)$price
                && offerwatch_meter_won($p->get_sale_price()) === $price);
        } else {
            offerwatch_meter_check($price === $regular);
        }
        $active = $row['on_sale'] && $row['is_in_stock'];
        $items[] = [$sku, $active ? (string)$price : null, $active ? (string)$regular : null, $has];
    }
    return $items;
}

function offerwatch_switch_read(array $ids): array {
    offerwatch_meter_ids($ids);
    offerwatch_meter_store();
    foreach (['woocommerce_get_zone_criteria', 'woocommerce_shipping_zone_shipping_methods',
        'woocommerce_shipping_zone_get_zone_locations', 'woocommerce_shipping_zone_get_zone_order',
        'woocommerce_get_shipping_classes', 'woocommerce_product_get_shipping_class_id',
        'woocommerce_flat_rate_shipping_add_rate','woocommerce_shipping_flat_rate_instance_option',
        'woocommerce_shipping_free_shipping_instance_option'] as $hook) offerwatch_meter_check(!has_filter($hook));
    $classes = WC()->shipping()->get_shipping_classes();
    offerwatch_meter_check(count($classes) === 1 && $classes[0] instanceof WP_Term
        && $classes[0]->taxonomy === 'product_shipping_class' && $classes[0]->term_id > 0);
    $zones = offerwatch_switch_zones($classes[0]);
    $limit = max(...array_merge(array_column($zones, 0), array_column($zones, 1)));
    $items = offerwatch_switch_items($ids, $classes[0], $limit);
    return compact('items', 'zones');
}

if (defined('WP_CLI') && WP_CLI && isset($args)) {
    try {
        offerwatch_meter_check(is_array($args) && count($args) === 1 && is_string($args[0])
            && preg_match('/^[1-9][0-9]{0,15}(?:,[1-9][0-9]{0,15}){0,99}$/D', $args[0]));
        $result = offerwatch_switch_read(array_map('intval', explode(',', $args[0])));
        echo wp_json_encode($result, JSON_THROW_ON_ERROR), "\n";
    } catch (Throwable $error) {
        WP_CLI::error('Review the approved IDs, products, shipping class and two Korean guest zones.');
    }
}
