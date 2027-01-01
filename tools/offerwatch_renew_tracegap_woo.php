<?php
// Local clone only. A notification asks the caller to check its own approved row.
// No order payload, session, price or site identifier is forwarded to the caller.
if (!defined('ABSPATH') || PHP_SAPI !== 'cli' || !defined('WP_HTTP_BLOCK_EXTERNAL')
    || !WP_HTTP_BLOCK_EXTERNAL || !defined('DISABLE_WP_CRON') || !DISABLE_WP_CRON
    || !function_exists('wp_get_environment_type') || wp_get_environment_type() !== 'local'
    || !defined('WC_VERSION') || WC_VERSION !== '11.4.1') {
    throw new RuntimeException('Use only in a supported offline WooCommerce clone.');
}

final class OfferWatchTraceGap {
    private bool $busy = false;
    private bool $missed = false;

    public function __construct(int $id, string $tariff, private Closure $check) {
        if ($id < 1 || !preg_match('/^woocommerce_flat_rate_[1-9][0-9]*_settings$/D', $tariff)) {
            throw new InvalidArgumentException('Check the approved product and flat rate.');
        }
        // A stock operation can issue multiple callbacks. A callback is not a price change.
        foreach (['woocommerce_update_product' => 'product',
                  'woocommerce_product_set_stock' => 'stock',
                  'woocommerce_product_set_stock_status' => 'status',
                  'woocommerce_updated_product_stock' => 'quantity'] as $tag => $signal) {
            add_action($tag, function ($item) use ($id, $signal) {
                if (is_object($item) && $item instanceof WC_Product) {
                    $item = $item->get_id();
                }
                if (is_numeric($item) && (int)$item === $id) $this->mark($signal);
            }, 1000, 1);
        }
        add_action('updated_option', function ($key) use ($tariff) {
            if ($key === $tariff) $this->mark('rate');
        }, 1000, 1);
        // Global hints, no order argument. Stock helpers can also be invoked directly.
        foreach (['woocommerce_checkout_order_created' => 'checkout',
                  'woocommerce_checkout_order_exception' => 'exception',
                  'woocommerce_payment_complete' => 'payment',
                  'woocommerce_order_status_cancelled' => 'cancelled',
                  'woocommerce_order_status_failed' => 'failed',
                  'woocommerce_order_status_completed' => 'completed',
                  'woocommerce_order_status_processing' => 'processing',
                  'woocommerce_order_status_on-hold' => 'on-hold',
                  'shutdown' => 'end'] as $tag => $signal) {
            add_action($tag, function () use ($signal) {
                $this->mark($signal);
            }, PHP_INT_MAX, 0);
        }
    }

    // Call explicitly after an uncovered successful stock reservation or release.
    public function afterReservationChange(): void {
        $this->mark('explicit');
    }

    public function incomplete(): bool {
        return $this->missed;
    }

    private function mark(string $signal): void {
        if ($this->busy) {
            $this->missed = true;
            return;
        }
        $this->busy = true;
        try {
            if (($this->check)($signal) !== true) $this->missed = true;
        } catch (Throwable $e) {
            $this->missed = true;
        } finally {
            $this->busy = false;
        }
    }
}
