<?php
// Synthetic CLI actions in the private WooCommerce fixture. No web entrypoint.
if (PHP_SAPI !== 'cli' || !defined('ABSPATH') || !isset($role, $input)
    || !function_exists('zone_cart') || !function_exists('sparse_ids')
    || !WP_HTTP_BLOCK_EXTERNAL || !DISABLE_WP_CRON || get_current_user_id() || $_COOKIE
    || !in_array($role, ['patrol_edit','patrol_cart'], true)) exit(1);
offerwatch_patch_guard();
offerwatch_meter_store();
$catalog = sparse_ids();
$approved = array_slice($catalog, 34, 8, true);

function patrol_edit(array $ids, array $input): void {
    $allowed = [
        'member'=>[37,38], 'special'=>[0,262,263,301], 'base'=>[262,263,301],
        'price'=>[9698,9699,9700,9740], 'missing'=>[0,38,40],
        'localMin'=>[9740,20000], 'remoteMin'=>[9739,9740,20000],
        'outside'=>[false,true],
    ];
    offerwatch_meter_check(count($input) === count($allowed));
    foreach ($allowed as $field=>$choices) {
        offerwatch_meter_check(isset($input[$field]) && in_array($input[$field], $choices, true));
    }
    $class = get_term_by('slug', 'ow-exempt', 'product_shipping_class');
    offerwatch_meter_check($class && count(WC()->shipping()->get_shipping_classes()) === 1);
    foreach (['04524','63122'] as $postcode) {
        $methods = zone_methods($postcode);
        $remote = $postcode === '63122';
        $flat = ['title'=>'Fixed','cost'=>$remote ? '0' : (string)$input['base'],
            'tax_status'=>'none','type'=>'order'];
        if ($remote) $flat += ['no_class_cost'=>'301','class_cost_'.$class->term_id=>(string)$input['special']];
        $free = ['title'=>'Minimum','requires'=>'min_amount',
            'min_amount'=>(string)$input[$remote ? 'remoteMin' : 'localMin'],'ignore_discounts'=>'no'];
        foreach (['flat_rate'=>$flat, 'free_shipping'=>$free] as $kind=>$value) {
            $key = $methods[$kind]->get_instance_option_key();
            if (get_option($key) !== $value) {
                offerwatch_meter_check(update_option($key, $value) && get_option($key) === $value);
            }
        }
    }
    // X90 is an unrelated edit outside the collector's approved slice.
    foreach ([37,38,40,90] as $i) {
        $sku = 'X'.$i;
        $id = $ids[$sku];
        $p = wc_get_product($id);
        offerwatch_meter_check($p && get_class($p) === 'WC_Product_Simple' && $p->get_sku() === $sku
            && $p->get_regular_price() === '11000' && $p->get_status() === 'publish');
        $price = (string)($i === 40 ? $input['price'] : ($i === 90 && $input['outside'] ? 9400 : 9700+$i));
        $member = $input['member'] === $i ? $class->term_id : 0;
        $stock = $input['missing'] === $i ? 'outofstock' : 'instock';
        if ($p->get_price() !== $price || (int)$p->get_shipping_class_id() !== $member || $p->get_stock_status() !== $stock) {
            $p->set_sale_price($price);
            $p->set_price($price);
            $p->set_shipping_class_id($member);
            $p->set_stock_status($stock);
            offerwatch_meter_check($p->save() === $id);
        }
        $saved = new WC_Product_Simple($id);
        offerwatch_meter_check($saved->get_price('edit') === $price && $saved->get_sale_price('edit') === $price
            && $saved->is_on_sale() && $saved->get_stock_status('edit') === $stock
            && (int)$saved->get_shipping_class_id('edit') === $member);
    }
}

// A null price is acceptable here only after a real add-item refusal for
// precisely the expected reason. Treat any transport or nonce error as fatal.
function patrol_refusal(string $postcode, int $id): array {
    $nonce = null;
    $call = static function (string $path, ?array $body = null) use (&$nonce) {
        $req = new WP_REST_Request($body === null ? 'GET' : 'POST', '/wc/store/v1/cart'.$path);
        if ($body !== null) {
            offerwatch_meter_check(is_string($nonce) && $nonce !== '');
            $req->set_header('Nonce', $nonce);
            $req->set_header('Content-Type', 'application/json');
            $req->set_body(wp_json_encode($body));
        }
        $response = rest_do_request($req);
        $nonce = $response->get_headers()['Nonce'] ?? null;
        return $response;
    };
    $empty = $call('');
    offerwatch_meter_check($empty->get_status() === 200 && $empty->get_data()['items'] === []);
    $address = ['country'=>'KR','state'=>'','postcode'=>$postcode];
    $set = $call('/update-customer', ['billing_address'=>$address, 'shipping_address'=>$address]);
    // Dispatch returns a nested stdClass for the address. Read the JSON
    // representation used by the Store API client, as in zone_cart().
    $destination = json_decode(wp_json_encode($set->get_data()), true, 64, JSON_THROW_ON_ERROR)['shipping_address'];
    offerwatch_meter_check($set->get_status() === 200 && $destination['country'] === 'KR'
        && str_replace('-', '', $destination['postcode']) === $postcode);
    $reply = $call('/add-item', ['id'=>$id,'quantity'=>1]);
    $status = $reply->get_status();
    $code = json_decode(wp_json_encode($reply->get_data()), true, 64, JSON_THROW_ON_ERROR)['code'] ?? null;
    offerwatch_meter_check($status === 400 && $code === 'woocommerce_rest_product_out_of_stock' && !WC()->cart->get_cart());
    return [$status, $code];
}

function patrol_cart(array $ids, string $postcode): array {
    offerwatch_meter_check(in_array($postcode,['04524','63122'],true));
    wc_load_cart();
    $wc = WC();
    remove_action('shutdown', [$wc->customer,'save'], 10);
    $seen = $rows = $rejected = [];
    try {
        foreach ($ids as $sku=>$id) {
            $wc->session->destroy_session();
            $wc->customer = new WC_Customer(0,true);
            $guest = $wc->session->get_customer_id();
            offerwatch_meter_check(is_string($guest) && $guest !== '' && !isset($seen[$guest])
                && !$wc->customer->get_id() && !$wc->customer->get_shipping_postcode()
                && !$wc->session->get('cart') && !$wc->session->get('shipping_for_package_0')
                && !$wc->cart->get_cart() && !$wc->cart->get_fees() && !$wc->cart->get_applied_coupons()
                && !$wc->shipping()->get_packages());
            $seen[$guest] = true;
            $p = wc_get_product($id);
            offerwatch_meter_check($p && $p->get_sku() === $sku && $p->is_on_sale());
            if ($p->is_in_stock()) {
                $rows[] = zone_cart($postcode,$id,$sku,$p->get_price());
            } else {
                $rejected[] = [$sku,...patrol_refusal($postcode,$id)];
                $rows[] = [$sku,null,null,null];
            }
            offerwatch_meter_check($wc->session->get_customer_id() === $guest
                && !get_current_user_id() && !$wc->customer->get_id());
        }
    } finally {
        $wc->session->destroy_session();
    }
    offerwatch_meter_check(!$wc->cart->get_cart());
    return compact('rows','rejected');
}

if ($role === 'patrol_edit') {
    patrol_edit($catalog,$input);
    ow_reply(['applied'=>true]);
}
offerwatch_meter_check(array_keys($input) === ['postcode'] && is_string($input['postcode']));
ow_reply(patrol_cart($approved, $input['postcode']));
