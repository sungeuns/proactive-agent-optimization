<?php
/**
 * Request-local observation for WooCommerce staging experiments.
 * Import once, call observe() once, then read reasons() at the end of the request.
 * No customer values, addresses, IDs, option contents or HTTP requests are stored.
 */
defined('ABSPATH') || exit;

final class OfferWatchRateShiftHooks {
    private array $seen = [];

    public function observe(): void {
        foreach ([
            'woocommerce_update_product' => 'product',
            'woocommerce_update_product_variation' => 'variation',
            'woocommerce_after_shipping_zone_object_save' => 'zoneSaved',
            'woocommerce_delete_shipping_zone' => 'zoneDeleted',
            'woocommerce_shipping_zone_method_status_toggled' => 'methodEnabled',
            'woocommerce_shipping_zone_method_added' => 'methodAdded',
            'woocommerce_shipping_zone_method_deleted' => 'methodDeleted',
        ] as $hook => $name) {
            add_action($hook, function () use ($name) {
                $this->seen[$name] = true;
            }, 10, 0);
        }
        foreach (['added_option', 'updated_option', 'deleted_option'] as $hook) {
            add_action($hook, function ($key) use ($hook) {
                if (preg_match('/^woocommerce_(free_shipping|flat_rate)_\d+_settings$/D', $key)) {
                    $this->seen[$hook] = true;
                }
                if ($key === 'woocommerce_shipping_hide_rates_when_free') {
                    $this->seen['hidePaid'] = true;
                }
            }, 10, 1);
        }
        add_action('woocommerce_update_non_option_setting', function ($setting) {
            if (($setting['id'] ?? '') === 'zone_methods_order') {
                $this->seen['orderHint'] = true;
            }
        }, 10, 1);
        add_filter('rest_request_after_callbacks', function ($response, $handler, $request) {
            if ($response instanceof WP_REST_Response &&
                $response->get_status() >= 200 && $response->get_status() < 300 &&
                in_array($request->get_method(), ['PUT','PATCH','POST','DELETE'], true) &&
                preg_match('~^/wc/v[23]/shipping/zones/[0-9]+/methods(?:/[0-9]+)?/?$~D', $request->get_route())) {
                $this->seen['restMethodWrite'] = true;
            }
            return $response;
        }, 10, 3);
    }

    /** A hint to re-read settings after commit, never an instruction to send a notification. */
    public function reasons(): array {
        $events = array_keys($this->seen);
        sort($events, SORT_STRING);
        return $events;
    }
}
