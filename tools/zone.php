<?php
/**
 * Local seller pilot for one exact Korean postcode ahead of a country-wide zone.
 * wp --skip-packages eval-file tools/zone.php 10,11,12
 * Use only with vetted public product IDs and a stock single-store installation.
 */
if (PHP_SAPI !== 'cli' || !defined('ABSPATH')) exit(1);
(static function () {
    // Keep WP-CLI's arguments away from the single-zone command.
    require_once __DIR__.'/meter.php';
})();

function offerwatch_zone_rules(): array {
    offerwatch_meter_store();
    // An extra routing filter could treat an untested postcode differently.
    foreach (['woocommerce_get_zone_criteria', 'woocommerce_shipping_zone_shipping_methods',
        'woocommerce_shipping_zone_get_zone_locations', 'woocommerce_shipping_zone_get_zone_order'] as $tag) {
        offerwatch_meter_check(!has_filter($tag));
    }
    $zones = WC_Shipping_Zones::get_zones();
    offerwatch_meter_check(count($zones) === 2);
    $fallback = $exception = $postcode = null;
    foreach ($zones as $record) {
        $zone = new WC_Shipping_Zone($record['zone_id']);
        $locations = [];
        foreach ($zone->get_zone_locations() as $location) {
            offerwatch_meter_check(!isset($locations[$location->type]));
            $locations[$location->type] = $location->code;
        }
        offerwatch_meter_check(($locations['country'] ?? null) === 'KR');
        if (count($locations) === 1) {
            $fallback = $zone;
        } else {
            $postcode = $locations['postcode'] ?? null;
            offerwatch_meter_check(count($locations) === 2 && is_string($postcode)
                && preg_match('/^[0-9]{5}$/D', $postcode));
            $exception = $zone;
        }
    }
    offerwatch_meter_check($fallback && $exception
        && $exception->get_zone_order() < $fallback->get_zone_order());
    // Verify first-match behavior with the configured exception and one other
    // sample. The customer never supplies an address to this command.
    $other = $postcode === '04524' ? '63122' : '04524';
    foreach ([[$postcode, $exception], [$other, $fallback]] as [$sample, $expected]) {
        $zone = WC_Shipping_Zones::get_zone_matching_package([
            'destination'=>['country'=>'KR','state'=>'','postcode'=>$sample],
        ]);
        offerwatch_meter_check($zone->get_id() === $expected->get_id());
    }
    return [
        'default' => offerwatch_meter_rates($fallback),
        $postcode => offerwatch_meter_rates($exception),
    ];
}

function offerwatch_zone_read(array $ids): array {
    offerwatch_meter_ids($ids);
    $zones = offerwatch_zone_rules();
    $products = offerwatch_meter_products($ids, max(array_column($zones, 'fee')));
    return compact('products', 'zones');
}

if (defined('WP_CLI') && WP_CLI && isset($args)) {
    try {
        offerwatch_meter_check(is_array($args) && count($args) === 1 && is_string($args[0])
            && preg_match('/^[1-9][0-9]{0,15}(?:,[1-9][0-9]{0,15}){0,99}$/D', $args[0]));
        $view = offerwatch_zone_read(array_map('intval', explode(',', $args[0])));
        echo wp_json_encode($view, JSON_THROW_ON_ERROR), "\n";
    } catch (Throwable $error) {
        WP_CLI::error('Review the approved IDs, products and Korean guest shipping settings.');
    }
}
