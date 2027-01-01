<?php
// Synthetic local shops only. Run wp eval-file from an anonymous process.
// OFFERWATCH_CHANGES is a separate time-limited approval for this private export.
if (PHP_SAPI !== 'cli' || !defined('WP_CLI') || WP_CLI !== true || !defined('ABSPATH')) {
    exit(2);
}

function ow_changes_need($ok): void {
    if (!$ok) throw new RuntimeException('Hold this export');
}

function ow_changes_stamp(int $when): string {
    $value = gmdate('Y-m-d\TH:i:s\Z', $when);
    ow_changes_need(str_starts_with($value, '20') && strlen($value) === 20);
    return $value;
}

function ow_changes_row(int $id, string $sku, array $tariff, int $at, int &$limit): string {
    $item = wc_get_product($id);
    $post = get_post($id);
    ow_changes_need($post && $post->post_type === 'product' && $post->post_status === 'publish'
        && $post->post_password === '' && $item instanceof WC_Product_Simple
        && $item->is_type('simple') && $item->get_id() === $id
        && $item->get_sku() === $sku && wc_get_product_id_by_sku($sku) === $id
        && $item->get_catalog_visibility() === 'visible' && $item->is_visible()
        && $item->needs_shipping() && !$item->get_shipping_class_id()
        && $item->get_tax_status() === 'none' && $item->is_purchasable()
        && $item->is_in_stock() && $item->has_enough_stock(1) && !$item->is_on_backorder(1));
    $base = $item->get_regular_price();
    $price = $item->get_price();
    ow_changes_need(OfferWatch\Tag\won($base) && (int)$base > 0
        && OfferWatch\Tag\won($price) && (int)$price > 0);
    [$flat, $free] = $tariff;
    $fee = $free !== null && (int)$price >= $free ? 0 : $flat;
    ow_changes_need(is_int($fee) && $fee >= 0 && $fee + (int)$price < 1000000000000);

    $sale = $period = '';
    $start = $item->get_date_on_sale_from('edit')?->getTimestamp();
    $end = $item->get_date_on_sale_to('edit')?->getTimestamp();
    if ($item->is_on_sale()) {
        ow_changes_need($price === $item->get_sale_price() && (int)$price < (int)$base
            && ($start === null || $start <= $at));
        $sale = $price . ' KRW';
        if ($end !== null) {
            // Use the start of this observation if Woo has no start date.
            ow_changes_need($at < $end);
            $period = ow_changes_stamp($start ?? $at) . '/' . ow_changes_stamp($end);
            $limit = min($limit, $end);
        }
    } else {
        ow_changes_need($price === $base);
        if ($start !== null && $start > $at) $limit = min($limit, $start);
    }
    // All values are restricted ASCII tokens or checked integer amounts. The
    // local product ID binds SKU identity across updates, not in the public feed.
    return implode(',', [$sku, 'WC-' . $id, $base . ' KRW', $sale, $period,
        'KR:::' . $fee . ' KRW', 'in_stock', ow_changes_stamp($at)]) . "\n";
}

function ow_changes_export(): string {
    ow_changes_need(wp_get_environment_type() === 'local' && !is_multisite()
        && WP_HTTP_BLOCK_EXTERNAL === true && DISABLE_WP_CRON === true
        && did_action('wp_loaded') && !get_current_user_id() && !$_COOKIE && !$_POST && !$_GET
        && ($_SERVER['REQUEST_METHOD'] ?? 'GET') === 'GET'
        && !WC()->session->has_session() && WC()->customer->get_id() === 0 && WC()->cart->is_empty()
        && get_option('woocommerce_coming_soon') !== 'yes'
        && get_woocommerce_currency() === 'KRW' && wc_get_price_decimals() === 0);
    foreach (['HTTP_AUTHORIZATION','REDIRECT_HTTP_AUTHORIZATION','PHP_AUTH_USER','HTTP_COOKIE',
        'HTTP_CART_TOKEN','HTTP_NONCE','HTTP_X_WP_NONCE'] as $header) {
        ow_changes_need(!isset($_SERVER[$header]));
    }
    $plugins = get_option('active_plugins');
    sort($plugins, SORT_STRING);
    ow_changes_need($plugins === ['offerwatch-tag/offerwatch-tag.php','woocommerce/woocommerce.php']
        && !wp_get_mu_plugins() && defined('OFFERWATCH_CHANGES') && is_array(OFFERWATCH_CHANGES));
    $grant = OFFERWATCH_CHANGES;
    $limit = $grant['until'] ?? null;
    $items = $grant['items'] ?? null;
    ow_changes_need(count($grant) === 3 && ($grant['profile'] ?? null) === 'KR-single-no-extras-v1'
        && is_int($limit) && $limit > time() && $limit <= time() + DAY_IN_SECONDS
        && is_array($items) && $items && count($items) <= 2000);
    $seen = [];
    foreach ($items as $id => $sku) {
        ow_changes_need(is_int($id) && $id > 0 && is_string($sku) && $sku !== '0'
            && preg_match('/^[A-Za-z0-9][A-Za-z0-9_.-]{0,49}$/D', $sku)
            && !isset($seen[strtolower($sku)]));
        $seen[strtolower($sku)] = true;
    }
    // Reuse the active Tag companion's strict KR rate checks. Never activate
    // Tag's optional public feed or override its independently approved items.
    $tariff = OfferWatch\Tag\tariff();
    ow_changes_need(is_array($tariff) && count($tariff) === 2);
    asort($items, SORT_STRING);
    _prime_post_caches(array_keys($items));
    $at = time();
    $csv = "id,mpn,price,sale_price,sale_price_effective_date,shipping,availability,observed_at\n";
    foreach ($items as $id => $sku) {
        $csv .= ow_changes_row($id, $sku, $tariff, $at, $limit);
    }
    $done = time();
    ow_changes_need($done >= $at && $done < $limit && strlen($csv) <= 4194304);
    return $csv;
}

ob_start();
try {
    ow_changes_need(isset($args) && $args === []);
    add_filter('pre_http_request', static fn() => new WP_Error('offline'), PHP_INT_MAX);
    add_filter('pre_wp_mail', '__return_true', PHP_INT_MAX);
    $csv = ow_changes_export();
    ow_changes_need(ob_get_contents() === '');
    ob_end_clean();
    echo $csv;
} catch (Throwable $e) {
    ob_end_clean();
    fwrite(STDERR, "Hold. Check local guest scope, approval, complete stock, rates and sale dates.\n");
    exit(2);
}
