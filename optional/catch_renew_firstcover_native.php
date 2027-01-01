<?php
// Private, synthetic guest carts only. Loaded after the disposable FirstInbox guard.
if (PHP_SAPI !== 'cli' || !defined('ABSPATH') || getcwd() !== getenv('OW_LAB')
    || !WP_HTTP_BLOCK_EXTERNAL || !DISABLE_WP_CRON || wp_get_environment_type() !== 'local'
    || get_current_user_id() || WC_VERSION !== '11.4.1' || !function_exists('ib_ok')) exit(1);

function fc_now(): int {
    return (int)floor(microtime(true)*1000);
}

// Use WooCommerce's verified session identity. The local harness slot is never a grant.
function fc_name(): string {
    $id = WC()->session->get_customer_id();
    ib_ok(is_string($id) && $id !== '' && $id !== '0' && !get_current_user_id());
    return 'firstcover_'.hash('sha256', $id);
}

function fc_product(int $id, string $sku, int $price, int $qty, bool $issue): bool {
    $ids = get_option('ow_ib_ids');
    $slot = array_search($id, $ids, true);
    if (!in_array($slot, [0,1], true) || $qty !== 1 || $sku !== "INBOX-$slot") return false;
    $max = [60000,50000][$slot];
    $p = wc_get_product($id);
    return $price > 0 && ($issue ? $price === $max : $price <= $max)
        && $p && $p->get_sku() === $sku && $p->get_price() === (string)$price
        && $p->is_type('simple') && $p->is_purchasable() && $p->is_in_stock()
        && !$p->backorders_allowed() && $p->get_status() === 'publish'
        && $p->get_date_on_sale_to() && $p->get_date_on_sale_to()->getTimestamp()*1000 > fc_now();
}

function fc_exact(array $cart, bool $issue): bool {
    $items = $cart['items'];
    $addr = $cart['shipping_address'];
    $t = $cart['totals'];
    if (count($items) !== 2 || count(array_unique(array_column($items, 'id'))) !== 2
        || $addr['country'] !== 'KR' || $addr['postcode'] !== '04524'
        || !$cart['needs_shipping'] || !$cart['has_calculated_shipping']
        || $cart['coupons'] || $cart['errors'] || $cart['fees']
        || count($cart['shipping_rates']) !== 1 || $t['currency_code'] !== 'KRW'
        || $t['currency_minor_unit'] !== 0 || (int)$t['total_shipping'] !== 0
        || (int)$t['total_tax'] || (int)$t['total_discount'] || (int)$t['total_fees']) return false;
    $methods = $cart['shipping_rates'][0]['shipping_rates'];
    if (count($methods) !== 1 || !$methods[0]['selected'] || $methods[0]['method_id'] !== 'free_shipping'
        || (int)$methods[0]['price'] !== 0) return false;
    $sum = 0;
    foreach ($items as $row) {
        $price = (int)$row['prices']['price'];
        if (!fc_product($row['id'], $row['sku'], $price, $row['quantity'], $issue)
            || $price !== (int)$row['totals']['line_total'] || $price !== (int)$row['totals']['line_subtotal']) return false;
        $sum += $price;
    }
    return $sum <= 110000 && $sum === (int)$t['total_price'] && $sum === (int)$t['total_items'];
}

function fc_grant(array $cart, int $ttl, int $deadline): array {
    ib_ok($ttl > 0 && $ttl <= 60000);
    $key = fc_name();
    $prev = get_option($key);
    $ok = false;
    if (!$prev && fc_exact($cart, true)) {
        $issued_ms = fc_now();
        $until_ms = min($issued_ms + $ttl, $deadline);
        foreach ($cart['items'] as $row) {
            $p = wc_get_product($row['id']);
            $until_ms = min($until_ms, $p->get_date_on_sale_to()->getTimestamp()*1000);
        }
        if ($until_ms > $issued_ms) {
            $ok = add_option($key, compact('issued_ms', 'until_ms'), '', false);
        }
    }
    $grant = get_option($key) ?: ['issued_ms'=>0, 'until_ms'=>0];
    return $grant + ['ok'=>$ok];
}

function fc_active($grant, int $at): bool {
    return $grant && $grant['issued_ms'] <= $at && $at < $grant['until_ms'];
}

function fc_install(bool $keep_cache): void {
    // Variation is private to each PHP invocation. It is not part of the public product feed.
    if (!$keep_cache) {
        $tick = wp_generate_uuid4();
        add_filter('woocommerce_cart_shipping_packages', static function ($packages) use ($tick) {
            foreach ($packages as &$package) $package['firstcover_check'] = $tick;
            return $packages;
        });
    }
    add_filter('woocommerce_package_rates', static function ($rates, $package) {
        $GLOBALS['fc_saved'] = 0;
        if (count($rates) !== 1 || count($package['contents']) !== 2
            || $package['destination']['country'] !== 'KR' || $package['destination']['postcode'] !== '04524'
            || $package['applied_coupons'] || WC()->cart->get_fees() || get_woocommerce_currency() !== 'KRW'
            || wc_tax_enabled() || count(WC()->cart->get_cart()) !== 2) return $rates;
        [$flat,$free] = get_option('ow_ib_methods');
        $rate = reset($rates);
        $cost = (int)$rate->get_cost();
        if ($rate->get_id() !== "flat_rate:$flat" || $cost <= 0 || $cost > 5000
            || (float)$rate->get_cost() !== (float)$cost || array_sum($rate->get_taxes())) return $rates;
        $grant = get_option(fc_name());
        if (!$grant) return $rates;
        $seen = [];
        foreach ($package['contents'] as $row) {
            $id = $row['product_id'];
            $price = (int)$row['data']->get_price();
            if (isset($seen[$id]) || !fc_product($id, $row['data']->get_sku(), $price, $row['quantity'], false)
                || (int)$row['line_total'] !== $price) return $rates;
            $seen[$id] = true;
        }
        if (!fc_active($grant, fc_now())) return $rates;
        $GLOBALS['fc_saved'] = $cost;
        $id = "free_shipping:$free";
        return [$id=>new WC_Shipping_Rate($id, 'FirstCover', 0, [], 'free_shipping', $free, 'none')];
    }, 99, 2);
}

function fc_reply(array $in, array $result, array $cart): void {
    if ($in['op'] === 'cover') {
        $data = fc_grant($cart, $in['ttl_ms'], $in['deadline_ms'] ?? PHP_INT_MAX);
        ow_reply($data + ['cart'=>$result]);
    }
    $grant = get_option(fc_name());
    $exact = fc_exact($cart, false);
    $at_ms = fc_now();
    $ok = $exact && fc_active($grant, $at_ms);
    $saved = $GLOBALS['fc_saved'] ?? 0;
    $period = $grant ?: ['issued_ms'=>0,'until_ms'=>0];
    ow_reply($period + compact('ok','at_ms','saved') + ['cart'=>$result]);
}
