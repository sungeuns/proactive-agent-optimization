<?php
/**
 * Additional request-local hints for a staging shop, alongside the RateShift observer.
 * On a successful fee rule change, the extension names public scopes, never customers.
 * Example: do_action('offerwatch_guest_fee_changed', 'RS-B', 'north');
 * Use '*' for every item or every public area. Moving a rule requires both scopes.
 * Compare saved rules or carts in a fresh request before publishing any totals.
 */
defined('ABSPATH') || exit;

final class OfferWatchRepriceEvents {
    private bool $active = false;
    private array $events = [];
    private array $pending = [];

    public function observe(): void {
        if ($this->active) return;
        $this->active = true;
        add_action('offerwatch_guest_fee_changed', function ($sku = null, $area = null) {
            $this->events['fee'] = true;
            if (!self::token($sku) || !self::token($area)) {
                $this->events['unknownScope'] = true;
                $this->all();
                return;
            }
            if (isset($this->pending['*:*'])) return;
            $this->pending[$sku.':'.$area] = [$sku, $area];
            if (count($this->pending) > 256 || ($sku === '*' && $area === '*')) {
                $this->all();
            }
        }, 10, 2);
        add_action('set_transient_shipping-transient-version', function () {
            $this->events['shippingVersion'] = true;
            $this->all();
        }, 10, 0);
    }

    private static function token($value): bool {
        return is_string($value) && ($value === '*' || preg_match('/^[A-Za-z0-9][A-Za-z0-9_.-]{0,47}$/D', $value));
    }

    private function all(): void {
        $this->pending = ['*:*' => ['*', '*']];
    }

    public function scopes(): array {
        $out = $this->pending;
        ksort($out, SORT_STRING);
        return array_values($out);
    }

    public function reasons(): array {
        $out = array_keys($this->events);
        sort($out, SORT_STRING);
        return $out;
    }
}
