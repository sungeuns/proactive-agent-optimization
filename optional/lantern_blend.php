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

    $option = 'ow_blend_grant';
    $key = '_ow_blend_scope';
    $pages = static function () {
        $rows = get_option('ow_return_pages');
        if (!is_array($rows) || !array_is_list($rows) || count($rows) !== 2)
            throw new RuntimeException('Expected the two fixture pages');
        $ids = [];
        foreach (['ow-return', 'ow-copy'] as $index => $slug) {
            $id = $rows[$index]['page'] ?? null;
            $post = is_int($id) && $id > 0 ? get_post($id) : null;
            if (!$post || $post->ID !== $id || $post->post_type !== 'page'
                || $post->post_name !== $slug || $post->post_status !== 'publish'
                || $post->post_password !== '' || $post->post_content !== '공개 쿠폰 목록은 지정된 페이지 API에서 확인하세요.'
                || $rows[$index]['slug'] !== $slug || $rows[$index]['merchant'] !== 'local'
                || $rows[$index]['link'] !== WP_HOME.'/?page_id='.$id || get_permalink($id) !== $rows[$index]['link'])
                throw new RuntimeException('Changed fixture page');
            $ids[] = $id;
        }
        return $ids;
    };

    $catalog = static function ($seed = false) {
        $state = get_option('ow_window');
        $ids = $state['ids'] ?? [];
        if (get_current_user_id() !== 0 || !is_array($ids) || !array_is_list($ids)
            || count($ids) !== 442 || count(array_unique($ids)) !== 442
            || $ids[220] !== $state['pid'] || wc_get_product($ids[220])?->get_sku() !== 'BEAM-17'
            || get_woocommerce_currency() !== 'KRW' || wc_get_price_decimals() !== 0
            || wc_prices_include_tax() || !wc_coupons_enabled()) throw new RuntimeException('Wrong shop');

        $items = [];
        $previous = 0;
        foreach (range(51, 70) as $number) {
            $price = $seed ? 104200 : 104200 + ($number - 51) * 100;
            $id = $ids[$number - 1];
            $product = wc_get_product($id);
            $post = get_post($id);
            if (!is_int($id) || $id <= $previous || !$post || $post->post_type !== 'product' || $post->post_password !== ''
                || !$product || $product->get_id() !== $id || !$product->is_type('simple')
                || $product->get_sku() !== "TEA-$number" || $product->get_status() !== 'publish'
                || $product->get_catalog_visibility() !== 'visible' || !$product->is_visible()
                || !$product->is_purchasable() || !$product->is_in_stock() || $product->backorders_allowed()
                || $product->is_virtual() || !$product->needs_shipping() || $product->get_shipping_class_id()
                || $product->get_tax_status() !== 'none' || $product->is_on_sale()
                || $product->get_sale_price() !== '' || $product->get_date_on_sale_from()
                || $product->get_date_on_sale_to() || (string)$product->get_regular_price() !== (string)$price
                || (string)$product->get_price() !== (string)$price) throw new RuntimeException('Unexpected product');
            $previous = $id;
            $items[] = [$id, $product->get_sku(), (int)$product->get_price()];
        }
        return $items;
    };

    // Only the product subset and the discount cap may change after publication.
    $inspect = static function ($code, $items, $restricted = false) use ($key) {
        $targets = array_column($items, 0);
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
            || $post->post_title !== strtolower($code) || $meta !== ['pool'])
            throw new RuntimeException('Unknown or ambiguous Blend coupon');
        $c = new WC_Coupon($cid);
        $scope = $meta[0];
        $end = $c->get_date_expires()?->getTimestamp();
        $limit = $c->get_limit_usage_to_x_items() ?? 0;
        $members = $c->get_product_ids();
        if ($c->get_id() !== $cid || $c->get_code() !== strtolower($code) || $c->get_status() !== 'publish'
            || $c->get_discount_type() !== 'fixed_product' || (string)$c->get_amount() !== '5000'
            || !$c->get_individual_use() || !$end || $end <= time() || $c->get_free_shipping()
            || $c->get_virtual() || $c->get_maximum_amount()
            || $c->get_exclude_sale_items() || $c->get_usage_limit() || $c->get_usage_limit_per_user()
            || !in_array($limit, [0, 2], true) || $c->get_email_restrictions()
            || $c->get_excluded_product_ids() || $c->get_product_categories()
            || $c->get_excluded_product_categories() || get_post_meta($cid, 'product_brands', true)
            || get_post_meta($cid, 'exclude_product_brands', true)
            || !$members || $members !== array_values(array_intersect($targets, $members))
            || get_post_meta($cid, 'product_ids', false) !== [implode(',', $members)])
            throw new RuntimeException('Coupon outside fixture');
        $minimum = (string)$c->get_minimum_amount();
        if (($restricted ? $minimum !== '999999' : !in_array($minimum, ['', '0'], true))
            || $c->get_meta($key, true) !== $scope)
            throw new RuntimeException('Unavailable Blend conditions');

        // For the minimum basket of two units, the discounted subtotal already
        // exceeds the free shipping threshold, regardless of coupon timing.
        $zone = WC_Shipping_Zones::get_zone_matching_package([
            'destination' => ['country'=>'KR', 'state'=>'', 'postcode'=>'04524'],
        ]);
        $locations = array_values($zone->get_zone_locations());
        $methods = $zone->get_shipping_methods(true);
        $by = [];
        foreach ($methods as $method) $by[$method->id] = $method;
        if (!$zone->get_id() || count($locations) !== 1 || $locations[0]->type !== 'country'
            || $locations[0]->code !== 'KR' || count($methods) !== 2
            || !isset($by['free_shipping'], $by['flat_rate'])
            || get_option('woocommerce_shipping_hide_rates_when_free') !== 'yes')
            throw new RuntimeException('Unexpected shipping fixture');
        $free = get_option($by['free_shipping']->get_instance_option_key());
        if (($free['requires'] ?? null) !== 'min_amount' || ($free['min_amount'] ?? null) !== '100000'
            || !in_array($free['ignore_discounts'] ?? null, ['yes','no'], true))
            throw new RuntimeException('Unexpected free shipping rule');
        return [$c, compact('cid', 'code', 'end', 'items'), $members, $limit];
    };

    if (PHP_SAPI === 'cli') {
        if (getcwd() !== $dir || ($GLOBALS['role'] ?? null) !== 'versions'
            || !isset($GLOBALS['input']['blend'])) return;

        add_action('wp_loaded', static function () use ($option, $key, $catalog, $inspect, $pages) {
            $clock = static fn() => (int)floor(microtime(true) * 1000);
            $start = $clock();
            $r = $GLOBALS['input']['blend'];
            $op = $r['op'] ?? null;
            if (get_current_user_id() !== 0 || !is_array($r)
                || count($r) !== match ($op) {
                    'create', 'edit' => 4,
                    'audit', 'restrict', 'restore' => 2,
                    'vary', 'drop' => 1,
                    default => -1,
                }) throw new RuntimeException('Invalid Blend control');

            $result = [];
            if ($op === 'drop') {
                delete_option($option);
                if (get_option($option, false) !== false) throw new RuntimeException('Drop failed');
            } elseif ($op === 'vary') {
                // Check the entire fresh seed before changing any product.
                $seed = $catalog(true);
                foreach ($seed as $i => [$id]) {
                    if (!$i) continue;
                    $product = wc_get_product($id);
                    $product->set_regular_price((string)(104200 + $i * 100));
                    if ($product->save() !== $id) throw new RuntimeException('Price update failed');
                }
                $catalog();
            } else {
                $items = $catalog();
                $scope = 'pool';
                $discount = 5000;
                if ($op === 'create' || $op === 'edit') {
                    $limit = $r['limit'] ?? null;
                    $numbers = $r['members'] ?? null;
                    if (!in_array($limit, [0, 2], true) || !is_array($numbers)
                        || !array_is_list($numbers) || !$numbers || count($numbers) > 20)
                        throw new RuntimeException('Invalid Blend terms');
                    $members = [];
                    $previous = 50;
                    foreach ($numbers as $number) {
                        if (!is_int($number) || $number <= $previous || $number > 70)
                            throw new RuntimeException('Invalid member order');
                        $members[] = $items[$number - 51][0];
                        $previous = $number;
                    }
                }

                if ($op === 'create') {
                    $seconds = $r['seconds'] ?? null;
                    if (!in_array($seconds, [30, 120, 600], true))
                        throw new RuntimeException('Invalid lifetime');
                    $pageIds = $pages();
                    $code = '';
                    for ($i = 0; $i < 4; ++$i) $code .= chr(random_int(65, 90));
                    $code .= sprintf('%04d', random_int(0, 9999));
                    if (wc_get_coupon_id_by_code($code)) throw new RuntimeException('Repeated code');
                    $end = time() + $seconds;
                    $coupon = new WC_Coupon();
                    $coupon->set_code(strtolower($code));
                    $coupon->set_discount_type('fixed_product');
                    $coupon->set_amount($discount);
                    $coupon->set_individual_use(true);
                    $coupon->set_date_expires($end);
                    $coupon->add_meta_data($key, $scope, true);
                } else {
                    $code = $r['code'] ?? null;
                    [$coupon, $identity, $existing, $cap] = $inspect($code, $items, $op === 'restore');
                    $end = $identity['end'];
                    if ($op !== 'edit') {
                        $members = $existing;
                        $limit = $cap;
                    }
                }

                if ($op === 'create' || $op === 'edit') {
                    $coupon->set_product_ids($members);
                    $coupon->set_limit_usage_to_x_items($limit);
                } elseif ($op === 'restrict' || $op === 'restore') {
                    $coupon->set_minimum_amount($op === 'restrict' ? 999999 : 0);
                }
                if ($op !== 'audit' && !$coupon->save()) throw new RuntimeException('Coupon write failed');
                $cid = $coupon->get_id();
                [, $readback, $actual, $maximum] = $inspect($code, $items, $op === 'restrict');
                if ($readback !== compact('cid', 'code', 'end', 'items')
                    || $actual !== $members || $maximum !== $limit)
                    throw new RuntimeException('Coupon readback mismatch');
                if ($op === 'create') {
                    $grant = ['pages'=>$pageIds, 'identity'=>$readback];
                    update_option($option, $grant, false);
                    if (get_option($option) !== $grant) throw new RuntimeException('Approval failed');
                }
                if (in_array($op, ['create', 'edit', 'audit'], true))
                    $result = compact('scope', 'limit', 'items', 'code', 'discount', 'end', 'members');
            }
            $finish = $clock();
            if ($finish < $start || (isset($end) && $finish >= $end * 1000))
                throw new RuntimeException('Invalid control timing');
            $body = json_encode(compact('op', 'start', 'finish') + $result, JSON_THROW_ON_ERROR);
            if (file_put_contents(getcwd().'/blend.json', $body) !== strlen($body))
                throw new RuntimeException('Missing Blend receipt');
        }, 35);
        return;
    }

    if (($_SERVER['REMOTE_ADDR'] ?? '') !== '127.0.0.1' || !getenv('OW_LAB_KEY')
        || !hash_equals(getenv('OW_LAB_KEY'), $_SERVER['HTTP_X_OW_LAB'] ?? '')) return;

    // Only Blend fixtures require the whole basket to be eligible. WooCommerce
    // allocates the fixed product discount and its cap across the approved lines.
    add_filter('woocommerce_coupon_is_valid', static function ($valid, $coupon, $discounts) use ($key) {
        if (!$valid || !$coupon->get_id()) return $valid;
        $meta = get_post_meta($coupon->get_id(), $key, false);
        if ($meta === []) return $valid;
        if ($meta !== ['pool'] || get_current_user_id() !== 0
            || $coupon->get_discount_type() !== 'fixed_product'
            || (string)$coupon->get_amount() !== '5000'
            || !in_array($coupon->get_limit_usage_to_x_items() ?? 0, [0, 2], true)) return false;
        $members = $coupon->get_product_ids();
        $ids = get_option('ow_window')['ids'] ?? [];
        if (!is_array($ids) || count($ids) !== 442 || !$members
            || $members !== array_values(array_intersect(array_slice($ids, 50, 20), $members))) return false;
        $units = 0;
        foreach ($discounts->get_items() as $line) {
            $product = $line->product;
            $n = $line->quantity;
            if (!$product || !$product->is_type('simple')
                || !in_array($product->get_id(), $members, true)
                || $product->get_sku() !== 'TEA-'.(array_search($product->get_id(), $ids, true) + 1)
                || (!is_int($n) && !is_float($n)) || $n < 1 || $n != (int)$n) return false;
            $units += $n;
        }
        return $units >= 2;
    }, 10, 3);

    $render = static function ($identity, $members, $limit, $json) {
        ['code'=>$code, 'end'=>$end, 'items'=>$items] = $identity;
        $head = "<h2>공개 쿠폰 안내</h2>\n";
        if ($json) {
            $object = [
                'code'=>$code, 'country'=>'KR', 'discount'=>5000, 'end'=>$end,
                'items'=>array_map(static fn($row) => [...$row, in_array($row[0], $members, true)], $items),
                'limit'=>$limit, 'minimum'=>2, 'profile'=>'fixed-product-krw-v1', 'scope'=>'pool', 'shipping'=>0,
            ];
            return $head.'<pre>'.json_encode($object, JSON_THROW_ON_ERROR)."</pre>\n";
        }
        $lines = [
            "<p>코드 $code · 개당 5000원 할인 · 종료 $end"."초 (Unix)</p>",
            '<p>최소 2개 · 한국 무료배송</p>',
            '<p>대상끼리 혼합 가능</p>',
            $limit === 2 ? '<p>할인 적용은 최대 2개</p>' : '<p>대상 전부 할인</p>',
            '<ul>',
        ];
        foreach ($items as [$id, $sku, $price]) {
            $flag = in_array($id, $members, true) ? '대상' : '제외';
            $lines[] = "<li>$id $sku {$price}원 $flag</li>";
        }
        return $head.implode("\n", $lines)."\n</ul>\n";
    };

    add_filter('rest_prepare_page', static function ($response, $post, $request) use ($option, $pages, $catalog, $inspect, $render) {
        $grant = get_option($option, false);
        if (!is_array($grant) || !is_array($grant['pages'] ?? null)
            || !($response instanceof WP_REST_Response) || !($post instanceof WP_Post)
            || !in_array($post->ID, $grant['pages'], true) || $response->get_status() !== 200)
            return $response;
        $response->header('Cache-Control', 'private, no-store, max-age=0');
        $data = $response->get_data();
        $html = "<p>공개 쿠폰 확인 보류</p>\n";
        try {
            $fields = 'id,slug,status,link,content';
            $route = '/wp/v2/pages/'.$post->ID;
            if (!($request instanceof WP_REST_Request) || !defined('REST_REQUEST') || !REST_REQUEST
                || get_current_user_id() !== 0 || !empty($_COOKIE) || isset($_SERVER['PHP_AUTH_USER'])
                || isset($_SERVER['REDIRECT_HTTP_AUTHORIZATION'])
                || ($_SERVER['REQUEST_METHOD'] ?? null) !== 'GET'
                || ($_SERVER['REQUEST_URI'] ?? null) !== '/wp-json'.$route.'?_fields='.$fields
                || $_GET !== ['_fields'=>$fields] || $request->get_query_params() !== $_GET
                || $request->get_method() !== 'GET' || $request->get_route() !== $route
                || (string)$request->get_body() !== '' || ($data['content']['protected'] ?? null) !== false
                || ($data['id'] ?? null) !== $post->ID || ($data['slug'] ?? null) !== $post->post_name
                || ($data['status'] ?? null) !== 'publish' || ($data['link'] ?? null) !== WP_HOME.'/?page_id='.$post->ID
                || $grant['pages'] !== $pages())
                throw new RuntimeException('Unexpected page request');
            foreach (['Authorization','Cookie','Nonce','X-WP-Nonce','Cart-Token','X-HTTP-Method-Override'] as $name) {
                if ($request->get_header($name) !== null || isset($_SERVER['HTTP_'.strtoupper(str_replace('-', '_', $name))]))
                    throw new RuntimeException('Unexpected request header');
            }
            [, $current, $members, $limit] = $inspect($grant['identity']['code'] ?? null, $catalog());
            if ($current !== $grant['identity']
                || $current['end'] <= time() || get_option($option) !== $grant)
                throw new RuntimeException('Changed grant');
            $html = $render($current, $members, $limit, $post->ID === $grant['pages'][1]);
        } catch (Throwable $ignored) {
            // Bound pages always return the same neutral fragment on failure.
        }
        $data['content']['rendered'] = $html;
        $response->set_data($data);
        return $response;
    }, 20, 3);
})();
