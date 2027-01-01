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


    $option = 'ow_turn_grant';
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

    // Read the approved products and the actual WooCommerce coupon on each request.
    $inspect = static function ($code, $restricted = false) {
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

        global $wpdb;
        $key = '_ow_duet_scope';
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
            || $c->get_virtual() || $c->get_maximum_amount()
            || $c->get_exclude_sale_items() || $c->get_usage_limit() || $c->get_usage_limit_per_user()
            || !in_array($limit, [0, 2], true) || $c->get_email_restrictions()
            || $c->get_excluded_product_ids() || $c->get_product_categories()
            || $c->get_excluded_product_categories() || get_post_meta($cid, 'product_brands', true)
            || get_post_meta($cid, 'exclude_product_brands', true)
            || ($members !== [$targets[0]] && $members !== $targets)
            || get_post_meta($cid, 'product_ids', false) !== [implode(',', $members)])
            throw new RuntimeException('Coupon outside fixture');
        $minimum = (string)$c->get_minimum_amount();
        if (($restricted ? $minimum !== '999999' : !in_array($minimum, ['', '0'], true))
            || $c->get_meta($key, true) !== $scope
            || !is_file(WPMU_PLUGIN_DIR.'/lantern_duet.php'))
            throw new RuntimeException('Unavailable Duet conditions');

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
        return [$c, compact('cid', 'code', 'end', 'items', 'members'), $scope, $limit];
    };

    if (PHP_SAPI === 'cli') {
        if (getcwd() !== $dir || ($GLOBALS['role'] ?? null) !== 'versions'
            || !isset($GLOBALS['input']['turn'])) return;
        add_action('wp_loaded', static function () use ($option, $inspect, $pages) {
            $clock = static fn() => (int)floor(microtime(true) * 1000);
            $start = $clock();
            $r = $GLOBALS['input']['turn'];
            $op = $r['op'] ?? null;
            if (get_current_user_id() !== 0 || !is_array($r)
                || !in_array($op, ['bind', 'drop', 'limit', 'restrict', 'restore'], true)
                || count($r) !== match ($op) { 'bind' => 3, 'drop' => 1, default => 2 })
                throw new RuntimeException('Invalid control');
            $code = $mode = null;
            if ($op === 'drop') {
                delete_option($option);
                if (get_option($option, false) !== false) throw new RuntimeException('Drop failed');
            } else {
                $code = $r['code'] ?? null;
                [$coupon, $identity, $scope, $limit] = $inspect($code, $op === 'restore');
                if ($op === 'bind') {
                    $mode = $r['mode'] ?? null;
                    if ($mode !== 'both' || count($identity['members']) !== 3)
                        throw new RuntimeException('Expected expanded Duet publication');
                    $grant = ['pages'=>$pages(), 'identity'=>$identity];
                    update_option($option, $grant, false);
                    if (get_option($option) !== $grant) throw new RuntimeException('Bind failed');
                } else {
                    if ($op === 'limit') {
                        $limit = $limit === 2 ? 0 : 2;
                        $coupon->set_limit_usage_to_x_items($limit);
                    } else {
                        $coupon->set_minimum_amount($op === 'restrict' ? 999999 : 0);
                    }
                    if (!$coupon->save()) throw new RuntimeException('Update failed');
                    [, $new, $newScope, $newLimit] = $inspect($code, $op === 'restrict');
                    if ($new !== $identity || $newScope !== $scope || $newLimit !== $limit)
                        throw new RuntimeException('Unexpected coupon mutation');
                }
            }
            $finish = $clock();
            if ($finish < $start || ($code !== null && $finish >= $identity['end'] * 1000))
                throw new RuntimeException('Invalid control timing');
            $body = json_encode(compact('op','start','finish','code','mode'), JSON_THROW_ON_ERROR);
            if (file_put_contents(getcwd().'/turn.json', $body) !== strlen($body))
                throw new RuntimeException('Missing Turn receipt');
        }, 35);
        return;
    }

    if (($_SERVER['REMOTE_ADDR'] ?? '') !== '127.0.0.1' || !getenv('OW_LAB_KEY')
        || !hash_equals(getenv('OW_LAB_KEY'), $_SERVER['HTTP_X_OW_LAB'] ?? '')) return;

    $render = static function ($identity, $scope, $limit, $json) {
        ['code'=>$code, 'end'=>$end, 'items'=>$items] = $identity;
        $head = "<h2>공개 쿠폰 안내</h2>\n";
        if ($json) {
            $object = [
                'code'=>$code, 'country'=>'KR', 'discount'=>5000, 'end'=>$end,
                'items'=>array_map(static fn($row) => [...$row, true], $items),
                'limit'=>$limit, 'minimum'=>2, 'profile'=>'fixed-product-krw-v1', 'scope'=>$scope, 'shipping'=>0,
            ];
            return $head.'<pre>'.json_encode($object, JSON_THROW_ON_ERROR)."</pre>\n";
        }
        $lines = [
            "<p>코드 $code · 개당 5000원 할인 · 종료 $end"."초 (Unix)</p>",
            '<p>최소 2개 · 한국 무료배송</p>',
            $scope === 'pool' ? '<p>대상끼리 혼합 가능</p>' : '<p>한 종류만 허용</p>',
            $limit === 2 ? '<p>할인 적용은 최대 2개</p>' : '<p>대상 전부 할인</p>',
            '<ul>',
        ];
        foreach ($items as [$id, $sku, $price]) $lines[] = "<li>$id $sku {$price}원 대상</li>";
        return $head.implode("\n", $lines)."\n</ul>\n";
    };

    add_filter('rest_prepare_page', static function ($response, $post, $request) use ($option, $pages, $inspect, $render) {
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
            [, $current, $scope, $limit] = $inspect($grant['identity']['code'] ?? null);
            if ($current !== $grant['identity'] || count($current['members']) !== 3
                || $current['end'] <= time() || get_option($option) !== $grant)
                throw new RuntimeException('Changed grant');
            $html = $render($current, $scope, $limit, $post->ID === $grant['pages'][1]);
        } catch (Throwable $ignored) {
            // Bound pages always return the same neutral fragment on failure.
        }
        $data['content']['rendered'] = $html;
        $response->set_data($data);
        return $response;
    }, 20, 3);
})();
