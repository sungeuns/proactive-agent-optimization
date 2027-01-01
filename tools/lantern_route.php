<?php
/** One vetted local guest item. Run in a fresh process with wp eval-file lantern_route.php 10 LOC01. */
if (PHP_SAPI !== 'cli' || !defined('WP_CLI') || WP_CLI !== true || !defined('ABSPATH')) exit(2);

function ow_route_check($ok): void {
    if (!$ok) throw new RuntimeException('Unsupported guest delivery policy');
}

function ow_route_pattern(string $code): bool {
    if (preg_match('/^(?:[0-9]{5}|[0-9]{1,4}\*)$/D', $code)) return true;
    return preg_match('/^([0-9]{5})\.\.\.([0-9]{5})$/D', $code, $m)
        && strcmp($m[1], $m[2]) <= 0;
}

/** Preserve even completely shadowed zones. Consumers use the first match. */
function ow_route_zone(WC_Shipping_Zone $zone, int $unit): array {
    $id = $zone->get_id();
    $order = $zone->get_zone_order();
    ow_route_check(is_int($id) && $id > 0 && is_int($order) && $order >= 0);
    $country = false;
    $patterns = [];
    foreach ($zone->get_zone_locations() as $place) {
        if ($place->type === 'country') {
            ow_route_check(!$country && $place->code === 'KR');
            $country = true;
        } else {
            ow_route_check($place->type === 'postcode' && is_string($place->code)
                && ow_route_pattern($place->code) && count($patterns) < 32
                && !in_array($place->code, $patterns, true));
            $patterns[] = $place->code;
        }
    }
    ow_route_check($country);
    sort($patterns, SORT_STRING);
    $flat = $free = null;
    foreach ($zone->get_shipping_methods(true) as $item) {
        $settings = get_option($item->get_instance_option_key());
        $instance = $item->get_instance_id();
        ow_route_check(is_int($instance) && $instance > 0 && is_array($settings) && $item->enabled === 'yes');
        if (get_class($item) === 'WC_Shipping_Flat_Rate' && $flat === null) {
            ow_route_check(OfferWatch\Tag\won($settings['cost'] ?? null)
                && ($settings['tax_status'] ?? null) === 'none'
                && in_array($settings['type'] ?? 'class', ['order', 'class'], true));
            foreach ($settings as $key => $value) {
                if (!in_array($key, ['cost', 'tax_status', 'type', 'title'], true)) {
                    ow_route_check($value === '');
                }
            }
            $flat = $instance;
            $cost = (int) $settings['cost'];
        } elseif (get_class($item) === 'WC_Shipping_Free_Shipping' && $free === null) {
            $requires = $settings['requires'] ?? null;
            ow_route_check($requires === '' ||
                ($requires === 'min_amount' && OfferWatch\Tag\won($settings['min_amount'] ?? null)));
            $free = $instance;
            $minimum = $requires === '' ? 0 : (int) $settings['min_amount'];
        } else {
            ow_route_check(false);
        }
    }
    if ($free !== null && $unit >= $minimum) {
        $method = 'free_shipping:' . $free;
        $fee = 0;
    } else {
        ow_route_check($flat !== null);
        $method = 'flat_rate:' . $flat;
        $fee = $cost;
    }
    ow_route_check($unit + $fee <= 999999999999);
    return compact('id', 'order', 'patterns', 'fee', 'method');
}

function ow_route_read(int $id, string $sku): array {
    ow_route_check(wp_get_environment_type() === 'local' && WP_HTTP_BLOCK_EXTERNAL && DISABLE_WP_CRON
        && did_action('wp_loaded') && !get_current_user_id() && !$_COOKIE && !$_POST && !$_GET
        && ($_SERVER['REQUEST_METHOD'] ?? '') === 'GET' && !is_multisite()
        && $id > 0 && $id <= 999999999999 && $sku !== '0'
        && preg_match('/^[A-Za-z0-9][A-Za-z0-9_.-]{0,63}$/D', $sku));
    foreach (['HTTP_AUTHORIZATION','REDIRECT_HTTP_AUTHORIZATION','PHP_AUTH_USER','HTTP_COOKIE',
        'HTTP_CART_TOKEN','HTTP_NONCE','HTTP_X_WP_NONCE'] as $key) ow_route_check(!isset($_SERVER[$key]));
    $active = get_option('active_plugins');
    sort($active, SORT_STRING);
    $tag = 'offerwatch-tag/offerwatch-tag.php';
    ow_route_check($active === [$tag, 'woocommerce/woocommerce.php'] && !wp_get_mu_plugins()
        && get_file_data(WP_PLUGIN_DIR . '/' . $tag, ['v'=>'Version'])['v'] === '0.5.0'
        && defined('OFFERWATCH_TAG') && true === (OFFERWATCH_TAG['route'] ?? false));
    $scope = OfferWatch\Tag\tap_scope($id);
    ow_route_check($scope && $scope[1] === $sku && !OfferWatch\Tag\custom_rates()
        && get_option('woocommerce_coming_soon') !== 'yes'
        && get_woocommerce_currency() === 'KRW' && wc_get_price_decimals() === 0
        && wc_shipping_enabled() && isset(WC()->countries->get_shipping_countries()['KR'])
        && isset(WC()->countries->get_allowed_countries()['KR'])
        && get_option('woocommerce_shipping_hide_rates_when_free') === 'yes');
    foreach (['woocommerce_get_zone_criteria', 'woocommerce_shipping_zone_shipping_methods',
        'woocommerce_shipping_zone_get_zone_locations', 'woocommerce_shipping_zone_get_zone_order'] as $hook) {
        ow_route_check(!has_filter($hook));
    }
    [, , $series, $until] = $scope;
    $p = wc_get_product($id);
    $post = get_post($id);
    ow_route_check($p instanceof WC_Product_Simple && $p->get_id() === $id && $p->is_type('simple')
        && $p->get_sku() === $sku && $post && $post->post_type === 'product'
        && $post->post_status === 'publish' && $post->post_password === ''
        && $p->get_catalog_visibility() === 'visible' && $p->is_visible() && $p->needs_shipping()
        && $p->is_purchasable() && $p->is_in_stock() && $p->has_enough_stock(1)
        && !$p->is_on_backorder(1) && $p->get_tax_status() === 'none' && !$p->get_shipping_class_id());
    $price = $p->get_price();
    ow_route_check(OfferWatch\Tag\won($price) && $price !== '0');
    $unit = (int) $price;
    $start = $p->get_date_on_sale_from('edit')?->getTimestamp() ?? 0;
    if ($p->is_on_sale()) {
        ow_route_check($start <= time() && $price === $p->get_sale_price());
        $end = $p->get_date_on_sale_to('edit')?->getTimestamp() ?? 0;
        if ($end) $until = min($until, $end);
    } else {
        ow_route_check($price === $p->get_regular_price());
        if ($start > time()) $until = min($until, $start);
    }
    $zones = [];
    $fallbacks = 0;
    $configured = WC_Shipping_Zones::get_zones();
    ow_route_check(count($configured) >= 1 && count($configured) <= 12);
    foreach ($configured as $record) {
        $view = ow_route_zone(new WC_Shipping_Zone($record['zone_id']), $unit);
        if (!$view['patterns']) ++$fallbacks;
        $zones[] = $view;
    }
    usort($zones, static fn($a, $b) => [$a['order'], $a['id']] <=> [$b['order'], $b['id']]);
    ow_route_check($fallbacks === 1 && OfferWatch\Tag\tap_scope($id) === $scope && time() < $until);
    $signal = OfferWatch\Tag\tap_signal($id);
    ow_route_check($signal !== null);
    $queries = get_num_queries();
    return compact('id','sku','unit','until','series','zones','queries','signal');
}

if (isset($args)) {
    ob_start();
    try {
        ow_route_check(is_array($args) && array_is_list($args) && count($args) === 2
            && is_string($args[0]) && preg_match('/^[1-9][0-9]{0,11}$/D', $args[0]) && is_string($args[1]));
        $output = json_encode(ow_route_read((int) $args[0], $args[1]), JSON_THROW_ON_ERROR);
        ow_route_check(ob_get_contents() === '');
        ob_end_clean();
        echo $output, "\n";
    } catch (Throwable $e) {
        ob_end_clean();
        fwrite(STDERR, "Hold. Check the approved item and delivery policy.\n");
        exit(2);
    }
}
