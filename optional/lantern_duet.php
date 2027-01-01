<?php
// Private disposable WooCommerce fixture. No new HTTP endpoint or public metadata.
(static function () {
    $dir = getenv('OW_LAB');
    if (!in_array(PHP_SAPI, ['cli', 'cli-server'], true) || !$dir
        || !preg_match('~^/tmp/ow-wc-[a-zA-Z0-9_\-]+$~D', $dir)
        || !defined('ABSPATH') || ABSPATH !== "$dir/wordpress/"
        || !defined('WP_HTTP_BLOCK_EXTERNAL') || !WP_HTTP_BLOCK_EXTERNAL
        || WP_ENVIRONMENT_TYPE !== 'local' || WP_HOME !== 'http://offerwatch.invalid'
        || DB_HOST !== "localhost:$dir/store.sock") return;

    $key = '_ow_duet_scope';
    if (PHP_SAPI === 'cli-server') {
        if (($_SERVER['REMOTE_ADDR'] ?? '') !== '127.0.0.1' || !getenv('OW_LAB_KEY')
            || !hash_equals(getenv('OW_LAB_KEY'), $_SERVER['HTTP_X_OW_LAB'] ?? '')) return;

        // Validate the quantity of the actual basket. WooCommerce remains responsible
        // for discount allocation, including limit_usage_to_x_items across lines.
        add_filter('woocommerce_coupon_is_valid', static function ($valid, $coupon, $discounts) use ($key) {
            if (!$valid || !$coupon->get_id()) return $valid;
            $meta = get_post_meta($coupon->get_id(), $key, false);
            if ($meta === []) return $valid;
            if (($meta !== ['same'] && $meta !== ['pool']) || get_current_user_id() !== 0
                || $coupon->get_discount_type() !== 'fixed_product'
                || (string)$coupon->get_amount() !== '5000'
                || !in_array($coupon->get_limit_usage_to_x_items() ?? 0, [0, 2], true)) return false;
            $members = $coupon->get_product_ids();
            $units = 0;
            $skus = [];
            foreach ($discounts->get_items() as $line) {
                $product = $line->product;
                $n = $line->quantity;
                if (!$product || !$product->is_type('simple')
                    || !in_array($product->get_id(), $members, true)
                    || !in_array($product->get_sku(), ['TEA-1', 'TEA-51', 'TEA-52'], true)
                    || (!is_int($n) && !is_float($n)) || $n < 1 || $n != (int)$n) return false;
                $units += $n;
                $skus[$product->get_sku()] = true;
            }
            return $units >= 2 && ($meta === ['pool'] || count($skus) === 1);
        }, 10, 3);
        return;
    }

    if (getcwd() !== $dir || ($GLOBALS['role'] ?? null) !== 'versions'
        || !isset($GLOBALS['input']['duet'])) return;

    add_action('wp_loaded', static function () use ($key) {
        $clock = static fn() => (int)floor(microtime(true) * 1000);
        $start = $clock();
        $input = $GLOBALS['input']['duet'];
        $op = $input['op'] ?? null;
        if (!is_array($input) || !in_array($op, ['create', 'expand', 'change', 'audit'], true)
            || count($input) !== ($op === 'create' ? 3 : 2)) throw new RuntimeException('Invalid operation');
        $state = get_option('ow_window');
        $ids = $state['ids'] ?? [];
        if (get_current_user_id() !== 0 || !is_array($ids) || !array_is_list($ids)
            || count($ids) !== 442 || count(array_unique($ids)) !== 442
            || $ids[220] !== $state['pid'] || wc_get_product($ids[220])?->get_sku() !== 'BEAM-17'
            || get_woocommerce_currency() !== 'KRW' || wc_get_price_decimals() !== 0
            || wc_prices_include_tax() || !wc_coupons_enabled()) throw new RuntimeException('Wrong shop');

        $items = [];
        foreach ([1, 51, 52] as $number) {
            $id = $ids[$number - 1];
            $product = wc_get_product($id);
            $post = get_post($id);
            if (!is_int($id) || !$post || $post->post_type !== 'product' || $post->post_password !== ''
                || !$product || $product->get_id() !== $id || !$product->is_type('simple')
                || $product->get_sku() !== "TEA-$number" || $product->get_status() !== 'publish'
                || $product->get_catalog_visibility() !== 'visible' || !$product->is_visible()
                || !$product->is_purchasable() || !$product->is_in_stock() || $product->backorders_allowed()
                || $product->is_virtual() || !$product->needs_shipping() || $product->get_shipping_class_id()
                || $product->get_tax_status() !== 'none' || $product->is_on_sale()
                || $product->get_sale_price() !== '' || $product->get_date_on_sale_from()
                || $product->get_date_on_sale_to() || (string)$product->get_regular_price() !== '104200'
                || (string)$product->get_price() !== '104200') throw new RuntimeException('Unexpected product');
            $items[] = [$id, $product->get_sku(), (int)$product->get_price()];
        }
        $targets = array_column($items, 0);

        // Always reload a uniquely identified published coupon, including after writes.
        $read = static function ($code) use ($targets, $key) {
            global $wpdb;
            if (!is_string($code) || !preg_match('/^[A-Z]{4}[0-9]{4}$/D', $code))
                throw new RuntimeException('Wrong public code');
            $cid = (int)wc_get_coupon_id_by_code($code);
            $matches = $wpdb->get_col($wpdb->prepare(
                "SELECT ID FROM $wpdb->posts WHERE post_type='shop_coupon' AND post_status='publish' AND LOWER(post_title)=LOWER(%s) LIMIT 2",
                $code
            ));
            $post = $cid ? get_post($cid) : null;
            $meta = get_post_meta($cid, $key, false);
            if (!$post || $matches !== [(string)$cid] || $post->post_password !== ''
                || $post->post_title !== strtolower($code) || ($meta !== ['same'] && $meta !== ['pool']))
                throw new RuntimeException('Unknown or ambiguous Duet coupon');
            $c = new WC_Coupon($cid);
            $scope = $meta[0];
            $end = $c->get_date_expires()?->getTimestamp();
            $limit = $c->get_limit_usage_to_x_items() ?? 0;
            $members = $c->get_product_ids();
            if ($c->get_id() !== $cid || $c->get_code() !== strtolower($code) || $c->get_status() !== 'publish'
                || $c->get_discount_type() !== 'fixed_product' || (string)$c->get_amount() !== '5000'
                || !$c->get_individual_use() || !$end || $end <= time() || $c->get_free_shipping()
                || $c->get_virtual() || $c->get_minimum_amount() || $c->get_maximum_amount()
                || $c->get_exclude_sale_items() || $c->get_usage_limit() || $c->get_usage_limit_per_user()
                || !in_array($limit, [0, 2], true) || $c->get_email_restrictions()
                || $c->get_excluded_product_ids() || $c->get_product_categories()
                || $c->get_excluded_product_categories() || get_post_meta($cid, 'product_brands', true)
                || get_post_meta($cid, 'exclude_product_brands', true)
                || ($members !== [$targets[0]] && $members !== $targets)
                || get_post_meta($cid, 'product_ids', false) !== [implode(',', $members)])
                throw new RuntimeException('Coupon outside fixture');
            $discount = (int)$c->get_amount();
            return [$c, compact('code', 'end', 'scope', 'limit', 'members', 'discount')];
        };

        if ($op === 'create') {
            $scope = $input['scope'] ?? null;
            $limit = $input['limit'] ?? null;
            if (!in_array($scope, ['same', 'pool'], true) || !in_array($limit, [0, 2], true))
                throw new RuntimeException('Invalid coupon policy');
            $code = '';
            for ($i = 0; $i < 4; ++$i) $code .= chr(random_int(65, 90));
            $code .= sprintf('%04d', random_int(0, 9999));
            if (wc_get_coupon_id_by_code($code)) throw new RuntimeException('Repeated code');
            $end = time() + 24;
            $members = [$targets[0]];
            $discount = 5000;
            $coupon = new WC_Coupon();
            $coupon->set_code(strtolower($code));
            $coupon->set_discount_type('fixed_product');
            $coupon->set_amount($discount);
            $coupon->set_individual_use(true);
            $coupon->set_date_expires($end);
            $coupon->set_product_ids($members);
            $coupon->set_limit_usage_to_x_items($limit);
            $coupon->add_meta_data($key, $scope, true);
            if (!$coupon->save()) throw new RuntimeException('Create failed');
            $expected = compact('code', 'end', 'scope', 'limit', 'members', 'discount');
        } else {
            $code = $input['code'] ?? null;
            [$coupon, $expected] = $read($code);
            if ($op === 'expand') {
                $expected['members'] = $targets;
                $coupon->set_product_ids($targets);
            } elseif ($op === 'change') {
                $expected['scope'] = $expected['scope'] === 'same' ? 'pool' : 'same';
                $coupon->update_meta_data($key, $expected['scope']);
            }
            if ($op !== 'audit' && !$coupon->save()) throw new RuntimeException('Update failed');
        }
        [, $actual] = $read($code);
        $finish = $clock();
        if ($actual !== $expected || $finish < $start || $finish >= $actual['end'] * 1000)
            throw new RuntimeException('Coupon drift or expiry');
        $out = compact('op', 'start', 'finish', 'items') + $actual;
        $body = json_encode($out, JSON_THROW_ON_ERROR);
        if (file_put_contents(getcwd().'/duet.json', $body) !== strlen($body))
            throw new RuntimeException('Missing Duet receipt');
    }, 35);
})();
