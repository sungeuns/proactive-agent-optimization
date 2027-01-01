<?php
/** Only two synthetic country-wide shipping zones in the CLI store. */
require_once __DIR__ . '/patch.php';
offerwatch_patch_guard();

function ow_zone_methods(string $country): array {
    if (!in_array($country, ['KR', 'JP'], true)) {
        throw new RuntimeException('Unknown test zone');
    }
    $zone = WC_Shipping_Zones::get_zone_matching_package([
        'destination' => ['country' => $country, 'state' => '', 'postcode' => ''],
    ]);
    $locations = array_values($zone->get_zone_locations());
    if (!$zone->get_id() || count($locations) !== 1 || $locations[0]->type !== 'country'
        || $locations[0]->code !== $country) {
        throw new RuntimeException('Expected a country-wide test zone');
    }
    $freight = $zone->get_shipping_methods(true);
    $keys = [];
    foreach ($freight as $method) {
        $keys[$method->id] = $method->get_instance_option_key();
    }
    if (count($freight) !== 2 || !isset($keys['free_shipping'], $keys['flat_rate'])) {
        throw new RuntimeException('Unexpected test methods');
    }
    return $keys;
}

function ow_zone_rules(string $country): array {
    $keys = ow_zone_methods($country);
    $free = get_option($keys['free_shipping']);
    $flat = get_option($keys['flat_rate']);
    if (($free['requires'] ?? null) !== 'min_amount'
        || !in_array($free['ignore_discounts'] ?? null, ['yes', 'no'], true)
        || ($flat['tax_status'] ?? null) !== 'none' || ($flat['type'] ?? null) !== 'order'
        || !preg_match('/^[1-9][0-9]{0,7}$/D', $free['min_amount'] ?? '')
        || !preg_match('/^[1-9][0-9]{0,7}$/D', $flat['cost'] ?? '')) {
        throw new RuntimeException('Unexpected fixture terms');
    }
    return [
        'minimum' => (int)$free['min_amount'],
        'fee' => (int)$flat['cost'],
        'before_coupon' => $free['ignore_discounts'] === 'yes',
    ];
}

function ow_zones(array $in): array {
    if (!WP_HTTP_BLOCK_EXTERNAL || get_current_user_id() !== 0 || !get_option('ow_methods')
        || get_woocommerce_currency() !== 'KRW' || wc_get_price_decimals() !== 0
        || get_option('woocommerce_shipping_hide_rates_when_free') !== 'yes') {
        throw new RuntimeException('Expected seeded fixture');
    }
    if ($in === ['op' => 'setup'] && count(WC_Shipping_Zones::get_zones()) === 1) {
        $source = ow_zone_methods('KR');
        $zone = new WC_Shipping_Zone();
        $zone->set_zone_name('Synthetic Japan');
        $zone->add_location('JP', 'country');
        $zone->save();
        foreach (['free_shipping', 'flat_rate'] as $method) {
            $id = $zone->add_shipping_method($method);
            if (!$id) throw new RuntimeException('Could not add shipping method');
            update_option("woocommerce_{$method}_{$id}_settings", get_option($source[$method]));
        }
        WC_Cache_Helper::get_transient_version('shipping', true);
        return ['created' => true];
    }
    if (($in['op'] ?? '') === 'set' && count($in) === 3
        && is_string($in['country'] ?? null) && is_bool($in['before_coupon'] ?? null)) {
        $keys = ow_zone_methods($in['country']);
        $free = get_option($keys['free_shipping']);
        $free['ignore_discounts'] = $in['before_coupon'] ? 'yes' : 'no';
        update_option($keys['free_shipping'], $free);
        WC_Cache_Helper::get_transient_version('shipping', true);
        return ow_zone_rules($in['country']);
    }
    if (($in['op'] ?? '') !== 'read' || count($in) !== 2 || !is_int($in['id'] ?? null)
        || $in['id'] < 1) {
        throw new RuntimeException('Unsupported test operation');
    }
    $item = wc_get_product($in['id']);
    if (!$item || !$item->is_type('simple') || $item->get_sku() !== 'UTC'
        || $item->get_status() !== 'publish' || !$item->needs_shipping()
        || $item->get_tax_status() !== 'none' || $item->backorders_allowed()
        || !preg_match('/^[1-9][0-9]{0,7}$/D', $item->get_price())) {
        throw new RuntimeException('Unexpected test item');
    }
    return [
        'sku' => $item->get_sku(), 'price' => (int)$item->get_price(),
        'stock' => $item->is_in_stock() && $item->is_purchasable(),
        'zones' => ['KR' => ow_zone_rules('KR'), 'JP' => ow_zone_rules('JP')],
    ];
}
