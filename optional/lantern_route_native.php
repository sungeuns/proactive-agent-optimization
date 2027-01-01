<?php
/** Exhaustive WooCommerce postcode oracle for the isolated Korean delivery lab. */
if (PHP_SAPI !== 'cli' || !defined('WP_CLI') || WP_CLI !== true || !defined('ABSPATH')
    || !preg_match('~^/tmp/ow-wc-[a-zA-Z0-9_-]+$~D', (string) getenv('OW_LAB'))
    || ABSPATH !== getenv('OW_LAB') . '/wordpress/') exit(2);

// Keep the WP-CLI positional arguments out of the seller reader's main block.
(static function () {
    require_once dirname(__DIR__) . '/tools/lantern_route.php';
})();

function ow_route_native(array $args): array {
    global $wpdb;
    ow_route_check($args === ['10', 'LOC01'] && !wp_using_ext_object_cache());
    $view = ow_route_read(10, 'LOC01');
    $zones = $view['zones'];
    // The store matches the postcode rows in the location table before it
    // applies country criteria and picks the lowest (zone_order, zone_id).
    // The reader requires country KR in every zone and exactly one fallback.
    $locations = $wpdb->get_results(
        "SELECT zone_id, location_code FROM {$wpdb->prefix}woocommerce_shipping_zone_locations WHERE location_type = 'postcode'"
    );
    ow_route_check(!$wpdb->last_error && is_array($locations));
    $patterns = [];
    foreach ($locations as $location) {
        $patterns[(int) $location->zone_id][] = $location->location_code;
    }
    foreach ($zones as $zone) {
        $codes = $patterns[$zone['id']] ?? [];
        sort($codes, SORT_STRING);
        ow_route_check($codes === $zone['patterns']);
        unset($patterns[$zone['id']]);
    }
    ow_route_check(!$patterns);

    $runs = [];
    $last = -1;
    for ($n = 0; $n < 100000; ++$n) {
        $matches = wc_postcode_location_matcher(
            sprintf('%05d', $n), $locations, 'zone_id', 'location_code', 'KR'
        );
        $id = null;
        foreach ($zones as $zone) {
            if (!$zone['patterns'] || isset($matches[$zone['id']])) {
                $id = $zone['id'];
                break;
            }
        }
        ow_route_check($id !== null);
        if ($last < 0 || $id !== $runs[$last][2]) {
            $runs[++$last] = [$n, $n, $id];
        } else {
            $runs[$last][1] = $n;
        }
    }

    // Compare transitions and both sides of each edge with the full resolver,
    // including the SQL selection path. The two published examples are probes too.
    $samples = [4524 => true, 63122 => true];
    foreach ($runs as [$first, $end]) {
        foreach ([$first, $end] as $edge) {
            for ($n = max(0, $edge - 1); $n <= min(99999, $edge + 1); ++$n) {
                $samples[$n] = true;
            }
        }
    }
    ksort($samples, SORT_NUMERIC);
    $pairs = [];
    $index = 0;
    foreach ($samples as $n => $_) {
        while ($n > $runs[$index][1]) ++$index;
        $zone = WC_Shipping_Zones::get_zone_matching_package([
            'destination' => ['country' => 'KR', 'state' => '', 'postcode' => sprintf('%05d', $n)],
        ]);
        $resolved = $zone->get_id();
        ow_route_check($resolved === $runs[$index][2]);
        $pairs[] = [$n, $resolved];
    }
    ow_route_check(time() < $view['until']);
    return compact('runs', 'pairs');
}

ob_start();
try {
    $output = json_encode(ow_route_native($args), JSON_THROW_ON_ERROR);
    ow_route_check(ob_get_contents() === '');
    ob_end_clean();
    echo $output, "\n";
} catch (Throwable $error) {
    ob_end_clean();
    fwrite(STDERR, "Hold. Review the lab routing policy and native matches.\n");
    exit(2);
}
