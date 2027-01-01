<?php
// Internal timers for a disposable, offline clone. No HTTP route or order identifiers.
if (!defined('ABSPATH') || PHP_SAPI !== 'cli' || !defined('WP_HTTP_BLOCK_EXTERNAL')
    || !WP_HTTP_BLOCK_EXTERNAL || !defined('DISABLE_WP_CRON') || !DISABLE_WP_CRON
    || !function_exists('wp_get_environment_type') || wp_get_environment_type() !== 'local'
    || !defined('WC_VERSION') || WC_VERSION !== '11.4.1') {
    throw new RuntimeException('Use only in a supported offline WooCommerce clone.');
}

final class OfferWatchRecheckTime {
    // Returns a list in request order. 0 = check now, null = no defensible timer.
    // Keep all delays private. A timer never authorizes a notification or purchase.
    public static function plan(int $productId, array $quantities): array {
        global $wpdb;
        if ($productId < 1 || !array_is_list($quantities) || !$quantities || count($quantities)>32) {
            throw new InvalidArgumentException('Use one product and 1 to 32 quantities.');
        }
        foreach ($quantities as $q) {
            if (!is_int($q) || $q<1 || $q>999999) throw new InvalidArgumentException('Invalid quantity.');
        }
        $none=array_fill(0,count($quantities),null);
        $p=wc_get_product($productId);
        if (!$p || get_current_user_id() || !$p->is_type('simple') || !$p->is_purchasable()
            || !$p->is_in_stock() || !$p->managing_stock() || $p->backorders_allowed()
            || $p->is_sold_individually() || (int)$p->get_stock_managed_by_id()!==$productId) return $none;
        $stock=$p->get_stock_quantity();
        if (!is_int($stock) || $stock<1 || $stock>999999) return $none;
        // Group by database expiry time, never by buyer. If Woo counts a different
        // set of orders, a timer based on these buckets would be unreliable.
        $before=wc_get_held_stock_quantity($p);
        if ($wpdb->last_error || !is_int($before) || $before<0 || $before>$stock) return $none;
        $groups=$wpdb->get_results($wpdb->prepare(
            "SELECT TIMESTAMPDIFF(SECOND,NOW(),expires) AS delay_s, SUM(stock_quantity) AS units
             FROM {$wpdb->wc_reserved_stock} WHERE product_id=%d AND expires>NOW()
             GROUP BY expires ORDER BY expires LIMIT 129", $productId),ARRAY_A);
        if ($wpdb->last_error || !is_array($groups) || count($groups)>128) return $none;
        $after=wc_get_held_stock_quantity($p);
        if ($wpdb->last_error || $after!==$before) return $none;
        $free=$stock-$before;
        $steps=[0=>$free];
        foreach ($groups as $group) {
            $wait=filter_var($group['delay_s'],FILTER_VALIDATE_INT);
            $qty=filter_var($group['units'],FILTER_VALIDATE_INT);
            if (!$wait || $wait<1 || $wait<=array_key_last($steps) || !$qty || $qty<1 || $qty>$stock) return $none;
            $free+=$qty;
            $steps[$wait]=$free;
        }
        if ($free!==$stock) return $none;
        $result=$none;
        foreach ($quantities as $index=>$need) {
            foreach ($steps as $delay=>$remaining) {
                if ($remaining>=$need) {
                    $result[$index]=$delay;
                    break;
                }
            }
        }
        return $result;
    }
}
