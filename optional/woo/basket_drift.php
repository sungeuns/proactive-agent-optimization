<?php
/** A closed, synthetic WooCommerce CLI fixture. Only aggregates leave the process. */
if (PHP_SAPI !== 'cli' || !defined('ABSPATH') || ABSPATH !== getenv('OW_LAB').'/wordpress/'
    || !defined('WP_HTTP_BLOCK_EXTERNAL') || !WP_HTTP_BLOCK_EXTERNAL || get_current_user_id()) exit(1);
require_once __DIR__.'/patch.php';
require_once __DIR__.'/rest.php';
offerwatch_patch_guard();

function bd_edit(string $op): array {
    $coupon = new WC_Coupon('save10');
    if (!$coupon->get_id()) throw new RuntimeException('Missing lab coupon');
    switch ($op) {
        case 'reduce': $coupon->set_amount(3000); break;
        case 'restore': $coupon->set_amount(10000); break;
        case 'expire': $coupon->set_date_expires('2021-01-01'); break;
        case 'unexpire': $coupon->set_date_expires(null); break;
        default: throw new RuntimeException('Unknown coupon adjustment');
    }
    $coupon->save();
    return ['discount' => (int)$coupon->get_amount(), 'dated' => $coupon->get_date_expires() !== null];
}

function bd_view(array $data, int $queen, int $single): array {
    $items = $data['items'] ?? [];
    $line = count($items) === 1 ? $items[0] : [];
    $sku = match (true) {
        !$items => 'empty',
        ($line['id']??0) === $queen && $line['sku']==='BED-QUEEN' => 'queen',
        ($line['id']??0) === $single && $line['sku']==='BED-SINGLE' => 'single',
        default => 'other',
    };
    $rates = $data['shipping_rates'] ?? [];
    $dest = $data['shipping_address'] ?? [];
    $address = [$dest['country'] ?? '', str_replace('-', '', $dest['postcode'] ?? ''), $dest['state'] ?? ''];
    $money = $data['totals'] ?? [];
    $amounts = [];
    foreach (['total'=>'total_price','shipping'=>'total_shipping','discount'=>'total_discount',
              'tax'=>'total_tax','subtotal'=>'total_items'] as $key=>$field) {
        $value = $money[$field] ?? null;
        if ($value !== null && (!is_string($value) || !ctype_digit($value))) {
            throw new RuntimeException('Unexpected store amount');
        }
        $amounts[$key] = $value === null ? null : (int)$value;
    }
    return [
        'option'=>$sku,
        'units'=>$line['quantity'] ?? 0,
        'destination'=>match ($address) {
            ['KR','04524','']=>'home', ['JP','1000001','JP13']=>'away', default=>'other',
        },
        'coupon'=>array_column($data['coupons'] ?? [], 'code') === ['save10'],
        'errors'=>count($data['errors'] ?? []),
        'priced'=>($money['currency_code']??'')==='KRW' && ($money['currency_minor_unit']??null)===0,
        'shipping_ok'=>($data['needs_shipping']??false) && ($data['has_calculated_shipping']??false)
            && count($rates)===1 && count(array_filter($rates[0]['shipping_rates'],
                static fn($r)=>$r['selected']===true))===1,
        'available'=>($line['quantity_limits']['maximum']??0)>=1 && ($line['backorders_allowed']??null)===false,
    ] + $amounts;
}

function bd_run(string $op, int $slot): array {
    $queen = (int)wc_get_product_id_by_sku('BED-QUEEN');
    $single = (int)wc_get_product_id_by_sku('BED-SINGLE');
    if (!$queen || !$single || $slot < 0 || $slot > 9) {
        throw new RuntimeException('Unknown fixture');
    }
    if ($op==='edit') throw new RuntimeException('Missing edit option');
    $calls = 0;
    $issued = null;
    add_filter('rest_request_after_callbacks', static function ($result, $handler, $req)
        use (&$calls,&$issued,$op) {
        ++$calls;
        if ($op==='prime' && $req->get_route()==='/wc/store/v1/cart/apply-coupon') {
            $issued = $result->get_headers()['Cart-Token'] ?? null;
        }
        return $result;
    }, 500, 3);

    // The private store and all guest session handles are destroyed together.
    $file = getcwd().'/basket-local-'.$slot;
    if ($op === 'prime' || $op === 'fresh') {
        $data = offerwatch_rest($queen,['coupon'=>'save10']);
        if ($op==='prime') {
            if ($data['status']!=='ready' || !$issued || file_exists($file)
                || !file_put_contents($file,$issued)) throw new RuntimeException('Missing lab session');
            chmod($file,0600);
        }
        return ['calls'=>$calls,'quote'=>$data];
    }
    if (!is_file($file)) throw new RuntimeException('No lab slot');
    $handle = file_get_contents($file);
    $_SERVER['HTTP_CART_TOKEN'] = $handle;
    $call = static function ($path='cart', ?array $body=null) use ($handle): array {
        $request = new WP_REST_Request($body === null ? 'GET':'POST', '/wc/store/v1/'.$path);
        $request->set_header('Cart-Token', $handle);
        if ($body!==null) {
            $request->set_header('Content-Type','application/json');
            $request->set_body(wp_json_encode($body));
        }
        $response = rest_do_request($request);
        if (!in_array($response->get_status(),[200,201],true)) {
            throw new RuntimeException('Unsupported fixture change '.$path.' '.$response->get_status());
        }
        return json_decode(wp_json_encode($response->get_data()),true,64,JSON_THROW_ON_ERROR);
    };
    $data = $call();
    if ($op==='change') {
        if ($data['items'][0]['id']!==$queen || count($data['items'])!==1) {
            throw new RuntimeException('Missing original variant');
        }
        $key = $data['items'][0]['key'];
        switch ($slot) {
            case 1:
                $data = $call('cart/update-item',['key'=>$key,'quantity'=>2]);
                break;
            case 2:
                $call('cart/remove-item',['key'=>$key]);
                $data = $call('cart/add-item',['id'=>$single,'quantity'=>1]);
                if (empty($data['coupons'])) $data = $call('cart/apply-coupon',['code'=>'save10']);
                break;
            case 3:
                $address = ['country'=>'JP','state'=>'JP13','postcode'=>'1000001'];
                $data = $call('cart/update-customer',['billing_address'=>$address,'shipping_address'=>$address]);
                break;
            case 4:
                $data = $call('cart/remove-coupon',['code'=>'save10']);
                break;
            default: throw new RuntimeException('Unapproved cart change');
        }
    } elseif ($op!=='read') {
        throw new RuntimeException('Unknown local action');
    }
    return ['calls'=>$calls,'view'=>bd_view($data,$queen,$single)];
}

function bd_dispatch($input): array {
    try {
        return $input['op']==='edit' ? bd_edit($input['action']) : bd_run($input['op'],$input['slot']);
    } catch (Throwable $e) {
        throw new RuntimeException('Cart fixture failed at '.$e->getLine());
    }
}
