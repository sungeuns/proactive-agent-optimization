<?php
/**
 * Plugin Name: OfferWatch Switchboard (research pilot)
 * Description: Replace a private local wake-up token after changes relevant to Bulletin.
 * Version: 0.1.0
 * Requires PHP: 8.1
 * Requires Plugins: woocommerce
 */

defined('ABSPATH') || exit;

// This is a hint only. Readers must also refresh on a timer and verify the current offer.
final class OfferWatch_Renew_Switchboard {
    private static array $allowed = [];
    private static bool $queued = false;

    public static function boot(): void {
        if (!defined('OFFERWATCH_SWITCHBOARD_DIR') || !is_string(OFFERWATCH_SWITCHBOARD_DIR)
            || !str_starts_with(OFFERWATCH_SWITCHBOARD_DIR, '/') || is_multisite()) {
            return;
        }
        $ids = defined('OFFERWATCH_BULLETIN_IDS') ? OFFERWATCH_BULLETIN_IDS : null;
        if (!is_array($ids) || !$ids || !array_is_list($ids) || count($ids) > 1000) {
            return;
        }
        $approved = [];
        foreach ($ids as $id) {
            if (!is_int($id) || $id < 1 || $id > 2147483647 || isset($approved[$id])) {
                return;
            }
            $approved[$id] = true;
        }
        self::$allowed = $approved;
        foreach (['added_post_meta', 'updated_post_meta', 'deleted_post_meta'] as $hook) {
            add_action($hook, static function ($meta, $id, $field) {
                if (isset(self::$allowed[$id]) && in_array($field, [
                    '_price', '_regular_price', '_sale_price', '_sale_price_dates_from',
                    '_sale_price_dates_to', '_sku', '_stock', '_stock_status', '_manage_stock',
                    '_backorders', '_tax_status', '_virtual',
                ], true)) {
                    self::queue();
                }
            }, 10, 3);
        }
        // Woo can write stock directly in SQL, without the post-meta actions.
        add_action('woocommerce_product_set_stock', static function ($product) {
            if ($product instanceof WC_Product) {
                self::product($product->get_id());
            }
        });
        add_action('woocommerce_product_set_stock_status', [self::class, 'product']);
        add_action('before_delete_post', [self::class, 'product']);
        add_action('post_updated', static function ($id, $after, $before) {
            if (isset(self::$allowed[$id])) {
                foreach (['post_type', 'post_status', 'post_password', 'post_parent'] as $field) {
                    if ($before->$field !== $after->$field) {
                        self::queue();
                        break;
                    }
                }
            }
        }, 10, 3);
        foreach (['added_term_relationship', 'deleted_term_relationships'] as $hook) {
            add_action($hook, static function ($id, $terms, $tax) {
                if (isset(self::$allowed[$id]) && in_array($tax, [
                    'product_type', 'product_shipping_class', 'product_visibility',
                ], true)) {
                    self::queue();
                }
            }, 10, 3);
        }
        foreach (['added_option', 'updated_option', 'deleted_option'] as $hook) {
            add_action($hook, static function ($key) {
                if (preg_match('/^woocommerce_(?:currency|price_num_decimals|calc_taxes|enable_coupons|'
                    . 'manage_stock|allowed_countries|specific_allowed_countries|all_except_countries|'
                    . 'ship_to_countries|specific_ship_to_countries|(?:pickup_location|flat_rate(?:_[0-9]+)?|'
                    . 'free_shipping|international_delivery|local_delivery|local_pickup)_settings)$/D', $key)) {
                    self::queue();
                }
            });
        }
        foreach (['shipping_zone_method_added', 'shipping_zone_method_deleted', 'shipping_zone_method_status_toggled',
            'after_shipping_zone_object_save', 'delete_shipping_zone', 'delete_shipping_zone_method'] as $hook) {
            add_action('woocommerce_' . $hook, [self::class, 'queue']);
        }
    }

    public static function product($id): void {
        if (isset(self::$allowed[$id])) {
            self::queue();
        }
    }

    public static function queue(): void {
        if (!self::$queued) {
            self::$queued = true;
            add_action('shutdown', [self::class, 'write'], PHP_INT_MAX);
        }
    }

    // Local POSIX filesystem. Provision a dedicated 0700 directory owned by the worker
    // outside public roots, with trusted parents and no aliases exposed by the web server.
    public static function write(): void {
        $fp = null;
        $cleanup = null;
        try {
            $dir = OFFERWATCH_SWITCHBOARD_DIR;
            clearstatcache(true);
            if ($dir === '/' || realpath($dir) !== $dir || !is_dir($dir)
                || (@fileperms($dir) & 07777) !== 0700) {
                return;
            }
            foreach ([ABSPATH, WP_CONTENT_DIR, $_SERVER['DOCUMENT_ROOT'] ?? ''] as $root) {
                if ($root === '') {
                    continue;
                }
                $path = realpath($root);
                if ($path === false || str_starts_with($dir . '/', rtrim($path, '/') . '/')) {
                    return;
                }
            }
            $owner = @fileowner($dir);
            $file = $dir . '/tick';
            $old = @lstat($file);
            if ($owner === false || ($old && (($old['mode'] & 0177777) !== 0100600
                || $old['uid'] !== $owner || $old['nlink'] !== 1 || $old['size'] !== 33
                || !preg_match('/^[a-f0-9]{32}\n$/D', (string) @file_get_contents($file, false, null, 0, 34))))) {
                return;
            }
            $tmp = $dir . '/.ow-' . bin2hex(random_bytes(16));
            $fp = @fopen($tmp, 'xb');
            if (!$fp) {
                return;
            }
            $cleanup = $tmp;
            if (fstat($fp)['uid'] !== $owner || !@chmod($tmp, 0600)
                || @fwrite($fp, bin2hex(random_bytes(16)) . "\n") !== 33 || !@fflush($fp)) {
                return;
            }
            if (@fclose($fp) && @rename($tmp, $file)) {
                $cleanup = null;
            }
        } catch (Throwable $e) {
            // A failed hint must not interrupt a purchase or product save.
        } finally {
            if (is_resource($fp)) {
                @fclose($fp);
            }
            if ($cleanup !== null) {
                @unlink($cleanup);
            }
        }
    }
}

OfferWatch_Renew_Switchboard::boot();
