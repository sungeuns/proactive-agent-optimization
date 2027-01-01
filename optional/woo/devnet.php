<?php
/** Invoked from a copy of the checked CLI-only bootstrap. Never include in a live site. */
require_once __DIR__ . '/patch.php';
offerwatch_patch_guard();
if (!$role || $role !== 'devnet' || !WP_HTTP_BLOCK_EXTERNAL || !DISABLE_WP_CRON ||
    ini_get('sendmail_path') !== '/bin/false' || !has_filter('pre_wp_mail') ||
    !has_filter('pre_http_request') || get_current_user_id() !== 0) {
    throw new RuntimeException('Expected the offline disposable lab');
}

function ow_dn_check($value, string $message): void {
    if (!$value) throw new RuntimeException($message);
}

function ow_dn_api(string $op, array $data = []): array {
    ow_dn_check(in_array($op, ['subscribe', 'notify', 'data'], true), 'Unexpected route');
    $r = new WP_REST_Request($op === 'data' ? 'GET' : 'POST', '/price-alerts/v1/' . $op);
    if ($data) $r->set_body_params($data);
    $res = rest_do_request($r);
    ow_dn_check($res->get_status() === 200, 'Unexpected REST status for ' . $op . ': ' . $res->get_status());
    return $res->get_data();
}

function ow_dn_mapping(): array {
    $map = [];
    $skus = ['WAIT', 'LATE', 'STOCK', 'CHANGE', 'SHIP'];
    foreach (['D', 'S'] as $type) {
        for ($i = 0; $i < 8; $i++) $skus[] = $type . $i;
    }
    foreach ($skus as $sku) {
        foreach (['KR', 'JP'] as $zone) {
            foreach ([100000, 110000] as $threshold) {
                $label = "$sku-$zone-$threshold";
                $map[strtolower($label) . '@example.invalid'] = [$label, $sku, $threshold];
            }
        }
    }
    return $map;
}

function ow_dn_admin(): void {
    $u = get_user_by('login', 'local-operator');
    ow_dn_check($u && $u->user_email === 'owner@example.invalid', 'Unexpected operator');
    wp_set_current_user($u->ID);
    ow_dn_check(current_user_can('manage_woocommerce'), 'Missing admin rights');
}

function ow_dn_product(string $sku): WC_Product {
    $p = wc_get_product(wc_get_product_id_by_sku($sku));
    ow_dn_check($p && $p->get_sku() === $sku && $p->is_type('simple'), 'Missing product');
    return $p;
}

function ow_dn_action(array $in, array $map): array {
    $op = $in['op'];
    if ($op === 'activate') {
        ow_dn_admin();
        require_once ABSPATH . 'wp-admin/includes/plugin.php';
        $plugin = 'price-alerts/price-alerts.php';
        $error = activate_plugin($plugin);
        ow_dn_check(!is_wp_error($error) && is_plugin_active($plugin), 'Activation failed');
        $form = get_option('devnet_price_alerts_form', []);
        $form['enable'] = 1;
        update_option('devnet_price_alerts_form', $form);
        return ['version' => DEVNET_PRICE_ALERTS_VERSION];
    }
    ow_dn_check(DEVNET_PRICE_ALERTS_VERSION === '1.2.0' && get_woocommerce_currency() === 'KRW'
        && wc_get_price_decimals() === 0 && DEVNET_PRICE_ALERTS_OPTIONS['form']['enable']
        && !devnet_pa_fs()->can_use_premium_code(), 'Expected the free release');
    $skus = array_unique(array_column($map, 1));
    if ($op === 'boundary') {
        $start = time() + 4;
        foreach (['D','S'] as $kind) {
            for ($i = 0; $i < 8; $i++) {
                $p = ow_dn_product($kind . $i);
                $p->set_sale_price('100000');
                $p->set_date_on_sale_from($start);
                $p->set_date_on_sale_to($start + 59);
                $p->save();
            }
        }
        $ms = static fn() => (int)floor((microtime(true) - $start) * 1000);
        $wait = 100 - $ms();
        ow_dn_check($wait > 0, 'Unable to reach a clean boundary');
        usleep(1000 * $wait);
        $before = $ms();
        wc_scheduled_sales();
        $after = $ms();
        $specific = [];
        for ($i = 0; $i < 4; $i++) {
            $id = wc_get_product_id_by_sku('D' . $i);
            $specific[] = $ms();
            do_action('wc_product_start_scheduled_sale', $id);
        }
        return compact('start', 'before', 'after', 'specific');
    }
    if ($op === 'close') {
        for ($i = 4; $i < 8; $i++) {
            do_action('wc_product_end_scheduled_sale', wc_get_product_id_by_sku('S' . $i));
        }
        return ['events' => did_action('wc_product_end_scheduled_sale')];
    }
    if ($op === 'compare') {
        $prices = [];
        foreach (['D','S'] as $kind) {
            for ($i = 0; $i < 8; $i++) {
                $sku = $kind . $i;
                $p = ow_dn_product($sku);
                $prices[$sku] = [(int)$p->get_price('view'), (int)$p->get_price('edit'),
                    (int)get_post_meta($p->get_id(), '_price', true)];
            }
        }
        return $prices;
    }
    if ($op === 'register') {
        $ids = [];
        foreach ($map as $email => [$label, $sku, $target]) {
            $product = ow_dn_product($sku);
            ow_dn_check((int)$product->get_price() === 150000 && $product->is_in_stock(), 'Baseline');
            $row = ow_dn_api('subscribe', [
                'product_id' => $product->get_id(), 'email' => $email,
                'target_price' => $target, 'currency' => 'KRW',
            ]);
            ow_dn_check(!empty($row['id']) && empty($row['pending_confirmation']), 'Unconfirmed entry');
            $ids[] = (int)$row['id'];
        }
        return ['count' => count(array_unique($ids))];
    }
    if ($op === 'update') {
        foreach ($in['changes'] as $sku => $price) {
            ow_dn_check(in_array($sku, $skus, true) && is_int($price) && $price > 0, 'Unexpected sale');
            $p = ow_dn_product($sku);
            if (isset($in['duration'])) {
                if (!isset($start)) {
                    $start = time() + 15;
                    $end = $start + (int)$in['duration'];
                }
                $p->set_sale_price((string)$price);
                $p->set_date_on_sale_from($start);
                $p->set_date_on_sale_to($end);
            } else {
                $p->set_regular_price((string)$price);
                $p->set_price((string)$price);
                $p->set_sale_price('');
                $p->set_date_on_sale_from(null);
                $p->set_date_on_sale_to(null);
            }
            if ($sku === 'STOCK' && isset($in['stock'])) $p->set_stock_status($in['stock'] ? 'instock' : 'outofstock');
            $p->save();
        }
        return isset($start) ? ['start' => $start, 'end' => $end] : [];
    }
    if ($op === 'run') {
        ow_dn_admin();
        $name = 'price_alerts_price_alerts_bgp';
        $action = 'wp_ajax_' . $name;
        ow_dn_check(has_action($action), 'Expected the original background queue');
        $_REQUEST['action'] = $name;
        $_REQUEST['nonce'] = wp_create_nonce($name);
        add_filter($name . '_wp_die', '__return_false');
        do_action($action);
        return ['runs' => did_action($action)];
    }
    ow_dn_check(in_array($op, ['inspect','notify'], true), 'Unknown action');
    ow_dn_admin();
    $selected = [];
    $statuses = [];
    $products = [];
    foreach (ow_dn_api('data') as $row) {
        ow_dn_check(isset($map[$row->email]), 'Unexpected subscriber');
        [$label,$sku,$target] = $map[$row->email];
        $p = ow_dn_product($sku);
        ow_dn_check((int)$row->target_price === $target && $row->currency === 'KRW' &&
            $p->get_id() === (int)$row->product_id && $row->alert_mode === 'target', 'Alert mismatch');
        $statuses[$label] = $row->status;
        $products[$sku] = [(int)$p->get_price(), $p->is_in_stock()];
        if ($op === 'notify' && in_array($sku, $in['skus'], true)) {
            $selected[$row->email] = [['entryId' => (int)$row->id, 'productId' => $p->get_id(),
                'targetPrice' => $target, 'currency' => 'KRW']];
        }
    }
    ow_dn_check(count($statuses) === count($map), 'Subscription count mismatch');
    if ($op === 'inspect') return compact('products','statuses');
    $out = ow_dn_api('notify', ['emailsAndProducts' => wp_json_encode($selected)]);
    ow_dn_check($out['status'] === 'success', 'Manual request failed');
    return ['selected' => count($selected), 'queued' => (int)$out['queued_count']];
}

$map = ow_dn_mapping();
$messages = [];
$misread = 0;
add_filter('pre_wp_mail', static function($unused, $letter) use ($map, &$messages, &$misread) {
    $to = (array)$letter['to'];
    $dest = reset($to);
    $text = preg_replace('/\s+/u',' ',html_entity_decode(wp_strip_all_tags($letter['message']), ENT_QUOTES | ENT_HTML5, 'UTF-8'));
    if (count($to) === 1 && isset($map[$dest])
        && preg_match('~Example ([A-Z0-9]+) is now ([0-9,]+)\s*₩.*?Price you were waiting for:\s*([0-9,]+)\s*₩~u', $text, $parts)
        && $map[$dest][1] === $parts[1] && $map[$dest][2] === (int)str_replace(',', '', $parts[3])) {
        $messages[] = [$map[$dest][0], (int)str_replace(',', '', $parts[2])];
    } else {
        $misread++;
    }
    return true;
}, 10, 2);
$answer = ow_dn_action($input, $map);
ow_reply(['result' => $answer, 'messages' => $messages, 'unclassified' => $misread]);
