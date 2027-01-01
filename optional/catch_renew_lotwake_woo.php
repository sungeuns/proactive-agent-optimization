<?php
// Disposable benchmark only. In-process Store API requests, no customer or checkout.
require_once __DIR__ . '/catch_renew_lotbell_policy.php';
lotbell_guard();
function lw_need($ok): void {
    if (!$ok) throw new RuntimeException('LotWake fixture rejected');
}
lw_need(getenv('OW_LAB') && DB_HOST==='localhost:'.getenv('OW_LAB').'/store.sock');
const LW_PLAN='_offerwatch_lotwake_plan';
const LW_SKUS=['OW-Q','OW-S'];
const LW_PAIRS=['11','12','21','22'];

function lw_ids(): array {
    $ids=[];
    foreach (['OW-BED',...LW_SKUS] as $sku) $ids[$sku]=wc_get_product_id_by_sku($sku);
    return lotbell_ids($ids);
}

// The trusted callback attaches a fresh local object to its own quantity refusal.
// An unrelated callback can use the same text code without this evidence.
function lw_rule(string $rule, array $ids, object $witness): Closure {
    return static function($errors,$cart) use ($rule,$ids,$witness) {
        $n=[0,0];
        $first=null;
        foreach ($cart->get_cart() as $line) {
            $i=array_search($line['variation_id'],[$ids['OW-Q'],$ids['OW-S']],true);
            lw_need($i!==false && $line['product_id']===$ids['OW-BED']);
            $first??=$i;
            $n[$i]+=$line['quantity'];
        }
        [$a,$b]=$n;
        $allowed=match ($rule) {
            'q1'=>$a<=1, 's1'=>$b<=1, 'not21'=>[$a,$b]!==[2,1],
            'order'=>$first!==0 || !$a || !$b,
            default=>lotbell_allows($rule,$a,$b),
        };
        if (!$allowed) $errors->add('lw_quantity','Blocked quantity',$witness);
    };
}

function lw_reset(): void {
    WC()->cart->empty_cart(false);
    wc_clear_notices();
    lw_need(WC()->cart->is_empty() && !get_current_user_id());
}

function lw_probe(array $ids, string $pair, bool $reverse, string $fault, object $witness): array {
    lw_reset();
    $start=hrtime(true);
    $adds=0;
    $cart=new Automattic\WooCommerce\StoreApi\Utilities\CartController();
    $raw=null;
    try {
        $target=[$ids['OW-Q'],$ids['OW-S']];
        $qty=[(int)$pair[0],(int)$pair[1]];
        if ($fault==='id') $target[0]=99999999;
        if ($fault==='wrong_line') $target[1]=$target[0];
        if ($fault==='oversize') $qty[0]=9;
        if ($fault==='wrong_qty') $qty[0]=3-$qty[0];
        foreach ($reverse ? [1,0] : [0,1] as $i) {
            if ($i===1 && $fault==='partial') continue;
            ++$adds;
            $cart->add_to_cart(['id'=>$target[$i],'quantity'=>$qty[$i]]);
        }
        WC()->cart->calculate_totals();
        $lines=[];
        foreach (WC()->cart->get_cart() as $line) {
            $i=array_search($line['variation_id'],[$ids['OW-Q'],$ids['OW-S']],true);
            lw_need($i!==false && $line['product_id']===$ids['OW-BED']
                && $line['data']->get_sku()===LW_SKUS[$i]);
            $lines[]=[LW_SKUS[$i],$line['quantity'],(int)$line['data']->get_price()];
        }
        $bad=static function($errors) use ($fault) {
            if ($fault==='tech') $errors->add('lw_internal','Simulated transient error');
            if ($fault==='collision') $errors->add('lw_quantity','Other source',new stdClass());
        };
        add_action('woocommerce_store_api_cart_errors',$bad,20,1);
        try {
            $failures=$cart->get_cart_errors();
        } finally {
            remove_action('woocommerce_store_api_cart_errors',$bad,20);
        }
        $codes=$failures->get_error_codes();
        $messages=count($failures->get_error_messages());
        $verified=$failures->get_error_data('lw_quantity')===$witness;
        $sum=(int)WC()->cart->get_cart_contents_total();
        $raw=compact('lines','sum','codes','messages','verified')+['current'=>true];
        // Corrupt only the probe response. Evaluation gets a different PHP process.
        if ($fault==='missing') $raw=null;
        if ($fault==='price') ++$raw['sum'];
        if ($fault==='stale') $raw['current']=false;
    } catch (Automattic\WooCommerce\StoreApi\Exceptions\RouteException $e) {
        $raw=['route'=>$e->getErrorCode()];
    }
    $us=intdiv(hrtime(true)-$start,1000);
    lw_reset();
    return compact('adds','us','raw');
}

function lw_cart(array $ids, string $pair, bool $reverse): array {
    lw_reset();
    $nonce=null;
    $send=static function(?array $data=null) use (&$nonce) {
        $request=new WP_REST_Request($data?'POST':'GET','/wc/store/v1/cart'.($data?'/add-item':''));
        if ($data) {
            lw_need($nonce);
            $request->set_header('Nonce',$nonce);
            $request->set_header('Content-Type','application/json');
            $request->set_body(wp_json_encode($data));
        }
        $response=rest_do_request($request);
        lw_need($response->get_status()===($data?201:200));
        $nonce=$response->get_headers()['Nonce']??null;
        return json_decode(wp_json_encode($response->get_data()),true,64,JSON_THROW_ON_ERROR);
    };
    try {
        $empty=$send();
        lw_need(!$empty['items'] && !$empty['errors']);
        $first=[];
        foreach ($reverse ? [1,0] : [0,1] as $i) {
            $doc=$send(['id'=>$ids[LW_SKUS[$i]],'quantity'=>(int)$pair[$i]]);
            $first[]=array_column($doc['errors'],'code');
        }
        $doc=$send();
        $qty=[0,0];
        foreach ($doc['items'] as $line) {
            $i=array_search($line['sku'],LW_SKUS,true);
            lw_need($i!==false && $line['id']===$ids[LW_SKUS[$i]] && !$qty[$i]);
            $qty[$i]=$line['quantity'];
        }
        $amount=(int)$doc['totals']['total_items'];
        $errors=array_column($doc['errors'],'code');
        lw_need($qty===[(int)$pair[0],(int)$pair[1]] && $doc['totals']['currency_code']==='KRW'
            && $amount===96000*array_sum($qty) && $errors===$first[1]);
        return ['amount'=>$amount,'errors'=>$errors,'partial'=>$first[0]];
    } finally {
        WC()->session->destroy_session();
        lw_reset();
    }
}

$ids=lw_ids();
if ($role==='setup') {
    $s=wc_get_product($ids['OW-S']);
    $s->set_sale_price('96000');
    $s->set_price('96000');
    $s->save();
    WC_Product_Variable::sync($ids['OW-BED']);
    lw_need(add_option(LW_PLAN,$plan,'',false));
    echo json_encode([get_bloginfo('version'),WC_VERSION,PHP_VERSION],JSON_THROW_ON_ERROR);
    return;
}
lw_need(in_array($role,['probe','score'],true));
$plan=get_option(LW_PLAN);
if (!WC()->cart) wc_load_cart();
$out=[];
foreach ($keys as $k) {
    [$rule,$fault,$known]=$plan[$k];
    $witness=new stdClass();
    $validator=lw_rule($rule,$ids,$witness);
    add_action('woocommerce_store_api_cart_errors',$validator,12,2);
    $results=[];
    foreach (LW_PAIRS as $pair) {
        if ($role==='score') {
            $results[]=lw_cart($ids,$pair,!$reverse);
        } elseif (!$known) {
            $results[]=[lw_probe($ids,$pair,$reverse,$fault,$witness),
                lw_probe($ids,$pair,!$reverse,$fault,$witness)];
        }
    }
    remove_action('woocommerce_store_api_cart_errors',$validator,12);
    $out[]=$role==='score' ? $results : ['fields'=>$known?LOTBELL_LOTS[$rule]:null,'tests'=>$results];
}
echo json_encode($out,JSON_THROW_ON_ERROR);
