<?php
/**
 * Plugin Name: OfferWatch public coupon beacon (experimental)
 * Description: Read a merchant-approved single-product promotion and its revision.
 * Version: 0.1.0
 * Requires PHP: 8.1
 * Requires Plugins: woocommerce
 */
defined('ABSPATH') || exit;

final class OfferWatch_Public_Beacon {
    private const STATE = 'ow_beacon_scope_v1';
    private const MAX = 9007199254740991;

    private static function check($test): void {
        if (!$test) {
            throw new RuntimeException('No verified public promotion.');
        }
    }

    private static function code($text): string {
        self::check(is_string($text) && preg_match('/^[A-Za-z0-9_.-]{1,64}$/D', $text));
        return $text;
    }

    private static function money($number): int {
        self::check(preg_match('/^(0|[1-9][0-9]{0,12})(?:\.0+)?$/D', (string) $number));
        return (int) $number;
    }

    // This private option is used as a single compare-and-swap cell. All reads
    // bypass the WP options cache. No customer information or checkout secrets.
    private static function raw(): ?string {
        global $wpdb;
        $raw = $wpdb->get_var($wpdb->prepare(
            "SELECT option_value FROM {$wpdb->options} WHERE option_name = %s",
            self::STATE
        ));
        self::check(!$wpdb->last_error);
        return $raw;
    }

    private static function scope(array $spec): array {
        return [
            'store' => self::code($spec['store'] ?? null), 'channel' => 'web',
            'currency' => 'KRW', 'sku' => self::code($spec['sku'] ?? null),
        ];
    }

    private static function projection(array $s): array {
        self::check(($s['consent'] ?? null) === true && is_bool($s['active'] ?? null));
        if (!$s['active']) {
            self::check(count($s) === 4);
            return ['active' => false];
        }
        $keys = ['consent','active','sku','store','coupon_id','product_id','flat_rate_id','code','campaign','end_ms'];
        self::check(count($s) === count($keys) && !array_diff($keys, array_keys($s)));
        foreach (['coupon_id','product_id','flat_rate_id','end_ms'] as $key) {
            self::check(is_int($s[$key]) && $s[$key] > 0 && $s[$key] <= self::MAX);
        }
        self::check($s['end_ms'] > (int) floor(microtime(true)*1000)
            && function_exists('wc_get_product') && get_woocommerce_currency() === 'KRW'
            && wc_get_price_decimals() === 0 && wc_coupons_enabled());
        $p = wc_get_product($s['product_id']);
        self::check($p instanceof WC_Product_Simple && $p->get_status() === 'publish'
            && $p->get_sku() === $s['sku'] && get_post_field('post_password', $p->get_id(), 'raw') === ''
            && $p->get_catalog_visibility() === 'visible' && !$p->is_virtual()
            && !$p->is_sold_individually() && !$p->get_shipping_class_id()
            && !$p->get_manage_stock() && !$p->backorders_allowed()
            && $p->get_tax_status() === 'none' && $p->is_purchasable());
        $unit = self::money($p->get_price());
        self::check($unit > 0 && !$p->get_date_on_sale_from() && !$p->get_date_on_sale_to());
        $c = new WC_Coupon($s['coupon_id']);
        $kind = $c->get_discount_type();
        $amount = self::money($c->get_amount());
        $expires = $c->get_date_expires();
        self::check($c->get_id() === $s['coupon_id'] && $c->get_status() === 'publish'
            && $c->get_code() === self::code($s['code'])
            && (int) wc_get_coupon_id_by_code($s['code']) === $s['coupon_id']
            && array_map('intval', $c->get_product_ids()) === [$p->get_id()]
            && (!$expires || $s['end_ms'] <= $expires->getTimestamp()*1000)
            && !$c->get_email_restrictions() && !$c->get_usage_limit() && !$c->get_usage_limit_per_user()
            && !$c->get_free_shipping() && !$c->get_exclude_sale_items()
            && !$c->get_product_categories() && !$c->get_excluded_product_categories()
            && !$c->get_excluded_product_ids() && !$c->get_maximum_amount()
            && in_array($kind, ['fixed_cart','fixed_product','percent'], true)
            && $amount > 0 && $amount <= ($kind === 'percent' ? 100 : $unit));
        $minimum = self::money($c->get_minimum_amount() ?: 0);
        $limit = (int) $c->get_limit_usage_to_x_items();
        self::check($limit >= 0 && $limit <= self::MAX && (!$limit || $kind === 'fixed_product'));
        $method = WC_Shipping_Zones::get_shipping_method($s['flat_rate_id']);
        self::check($method instanceof WC_Shipping_Flat_Rate && $method->is_enabled());
        $settings = get_option($method->get_instance_option_key());
        self::check(($settings['tax_status'] ?? null) === 'none'
            && ($settings['type'] ?? null) === 'order'
            && empty($settings['no_class_cost']) && isset($settings['cost']));
        return [
            'active' => true, 'stock' => $p->is_in_stock(), 'unit' => $unit,
            'campaign' => self::code($s['campaign']), 'code' => $s['code'],
            'kind' => $kind, 'amount' => $amount, 'minimum' => $minimum,
            'limit' => $limit, 'fee' => self::money($settings['cost']), 'end_ms' => $s['end_ms'],
        ];
    }

    // Called by a local merchant-side publishing job after the edits have settled.
    // No REST mutation, request-selected SKU or automatic coupon discovery.
    public static function publish(array $spec): int {
        global $wpdb;
        self::check(current_user_can('manage_woocommerce'));
        $scope = self::scope($spec);
        $old = self::raw();
        $n = 1;
        if ($old !== null) {
            $previous = json_decode($old, true, 8, JSON_THROW_ON_ERROR);
            self::check(self::scope($previous['spec']) === $scope
                && is_int($previous['revision']) && $previous['revision'] > 0);
            $n = $previous['revision'] + 1;
        }
        self::check($n <= self::MAX);
        $new = json_encode(['spec'=>$spec,'revision'=>$n,'terms'=>self::projection($spec)], JSON_THROW_ON_ERROR);
        if ($old === null) {
            $sql = $wpdb->prepare(
                "INSERT INTO {$wpdb->options} (option_name,option_value,autoload) VALUES (%s,%s,'no')",
                self::STATE, $new
            );
        } else {
            $sql = $wpdb->prepare(
                "UPDATE {$wpdb->options} SET option_value=%s WHERE option_name=%s AND BINARY option_value=%s",
                $new, self::STATE, $old
            );
        }
        self::check($wpdb->query($sql) === 1);
        return $n;
    }

    private static function respond(bool $detail, WP_REST_Request $request): WP_REST_Response {
        $status = 409;
        $data = ['active'=>false];
        try {
            self::check(!get_current_user_id() && !$request->get_query_params());
            $raw = self::raw();
            if ($raw === null) {
                $status = 404;
            } else {
                $state = json_decode($raw, true, 8, JSON_THROW_ON_ERROR);
                $spec = $state['spec'];
                $n = $state['revision'];
                self::check(is_int($n) && $n > 0 && $n <= self::MAX);
                $terms = self::projection($spec);
                self::check($state['terms'] === $terms && self::raw() === $raw);
                $data = self::scope($spec) + ['revision'=>$n] + ($detail ? $terms : []);
                $status = 200;
            }
        } catch (Throwable $e) {
            // Do not echo errors, private configuration or stale terms.
        }
        return new WP_REST_Response($data, $status, [
            'Cache-Control'=>'private, no-store, max-age=0, must-revalidate',
            'X-Robots-Tag'=>'noindex',
        ]);
    }

    public static function routes(): void {
        foreach (['head','offer'] as $key) {
            register_rest_route('offerwatch-beacon/v1', '/'.$key, [
                'methods'=>WP_REST_Server::READABLE,
                'permission_callback'=>'__return_true',
                'callback'=>static fn($r) => self::respond($key==='offer', $r),
            ]);
        }
    }
}
add_action('rest_api_init', [OfferWatch_Public_Beacon::class, 'routes']);
