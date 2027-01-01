<?php
// Local, disposable, synthetic cart and reservations. No server, shopper or checkout.
require_once __DIR__ . '/catch_renew_lotbell_policy.php';
require_once dirname(__DIR__) . '/tools/offerwatch_renew_twinbell_woo.php';
lotbell_guard();
function shelf_need($ok): void {
    if (!$ok) throw new RuntimeException('Local check failed');
}
shelf_need(getenv('OW_LAB') && DB_HOST === 'localhost:' . getenv('OW_LAB') . '/store.sock');
$input = ['op'=>'local'];
require_once __DIR__ . '/catch_renew_twinbell_store.php';
const LK_STATE = '_offerwatch_lotkeep_state';
const LK_QTY = ['11','12','21','22'];
const LK_HOLDS = [
    'holdQ'=>[3,0], 'holdS'=>[0,3], 'holdBoth'=>[1,1], 'holdOne'=>[0,1],
    'holdAll'=>[4,0],
];

function lk_display(array $ids): array {
    $html = tb_html($ids);
    shelf_need(preg_match('/data-product_variations="([^"]+)"/',$html,$match)===1);
    $forms=json_decode(html_entity_decode($match[1],ENT_QUOTES,'UTF-8'),true,64,JSON_THROW_ON_ERROR);
    shelf_need(count($forms)===2);
    $api=tb_api($ids);
    $result=[];
    foreach (TB_SKUS as $i=>$sku) {
        $form=array_values(array_filter($forms,static fn($v)=>$v['sku']===$sku));
        $doc=json_decode($api[$i],true,64,JSON_THROW_ON_ERROR);
        shelf_need(count($form)===1 && $doc['sku']===$sku && $form[0]['variation_id']===$ids[$sku]
            && $doc['id']===$ids[$sku] && $doc['prices']['currency_code']==='KRW');
        $result[]=[
            'html'=>[$form[0]['display_price'],$form[0]['max_qty'],$form[0]['is_in_stock']],
            'api'=>[$doc['prices']['price'],$doc['add_to_cart']['maximum'],$doc['is_in_stock']],
        ];
    }
    return $result;
}

// Calculate a four-entry public menu solely from the seller response.
function lk_menu(?array $fields, array $stock): ?array {
    if (!$fields || $stock['relation']==='unknown') return null;
    [$scope,$min,$max,$step]=$fields;
    [$q,$s]=array_column($stock['items'],'left');
    $out=[];
    foreach (LK_QTY as $pair) {
        $a=(int)$pair[0];
        $b=(int)$pair[1];
        $enough=$stock['relation']==='shared' ? $q >= $a+$b : ($q >= $a && $s >= $b);
        foreach ($scope==='yes' ? [$a+$b] : [$a,$b] as $n) {
            if ($n<$min || $n>$max || $n%$step) $enough=false;
        }
        if ($enough) $out[]=$pair;
    }
    return $out;
}

function lk_cart(array $ids, string $pair, bool $reverse): array {
    $cart=new Automattic\WooCommerce\StoreApi\Utilities\CartController();
    WC()->cart->empty_cart(false);
    wc_clear_notices();
    shelf_need(WC()->cart->is_empty() && get_current_user_id()===0);
    $qty=[(int)$pair[0],(int)$pair[1]];
    try {
        foreach ($reverse ? [1,0] : [0,1] as $i) {
            $cart->add_to_cart(['id'=>$ids[TB_SKUS[$i]],'quantity'=>$qty[$i]]);
        }
        WC()->cart->calculate_totals();
        $actual=[0,0];
        foreach (WC()->cart->get_cart() as $line) {
            $i=array_search($line['variation_id'],[$ids['OW-Q'],$ids['OW-S']],true);
            shelf_need($i!==false && $line['product_id']===$ids['OW-BED']);
            $actual[$i]+=$line['quantity'];
        }
        shelf_need($qty===$actual);
        $amount=WC()->cart->get_cart_contents_total();
        shelf_need((float)$amount===96000.0*array_sum($qty));
        $codes=$cart->get_cart_errors()->get_error_codes();
        return $codes ? [null,$codes] : [(int)$amount,[]];
    } catch (Automattic\WooCommerce\StoreApi\Exceptions\RouteException $e) {
        shelf_need($e->getErrorCode()==='woocommerce_rest_product_partially_out_of_stock');
        return [null,[$e->getErrorCode()]];
    } finally {
        WC()->cart->empty_cart(false);
        wc_clear_notices();
    }
}

function lk_sample(array $ids, string $pool, string $scene, int $n, array $last, bool $reverse): array {
    $rule=$n===2 && (isset(LOTBELL_LOTS[$scene]) || $scene==='other') ? $scene : 'open';
    $hold=$n===2 ? (LK_HOLDS[$scene]??[0,0]) : [0,0];
    $state=tb_write($ids,['pool'=>$pool,'stock'=>4,'unit'=>96000,'hold'=>$hold]);
    lotbell_write($ids,$rule);
    $display=lk_display($ids);
    $product=lotbell_product($ids);
    $stock=tb_seller($ids);
    $masked=$n===2 && $scene==='masked';
    $fields=$masked || !$product ? null : array_values(array_intersect_key($product,array_flip(LOTBELL_KEYS)));
    $menu=lk_menu($fields,$stock);
    if ($menu!==null) {
        foreach (LK_QTY as $i=>$pair) {
            if (!in_array($pair,$menu,true)) $last[$i]=$n;
        }
    }
    // Persist before consulting any test carts. Single writer, per-scene test stream.
    $saved=compact('pool','scene','n','last');
    shelf_need(update_option(LK_STATE,$saved,false));
    $carts=[];
    foreach (LK_QTY as $pair) $carts[]=lk_cart($ids,$pair,$reverse);
    return compact('display','fields','stock','menu','last','carts')+['held'=>$state['held']];
}

$ids=[];
foreach (['OW-BED','OW-Q','OW-S'] as $sku) $ids[$sku]=wc_get_product_id_by_sku($sku);
$ids=lotbell_ids($ids);
if ($op==='setup') {
    foreach (['livecross_draft','twin_single'] as $i=>$key) {
        $o=new WC_Order();
        $o->set_status('checkout-draft');
        $o->set_created_via('livecross');
        $o->set_currency('KRW');
        $o->save();
        shelf_need($o->add_product(wc_get_product($ids[TB_SKUS[$i]]),1)>0);
        shelf_need(add_option($key,$o->save()));
    }
    echo json_encode([get_bloginfo('version'),WC_VERSION,PHP_VERSION],JSON_THROW_ON_ERROR);
    return;
}
if ($op==='close') {
    foreach (tb_drafts() as $o) {
        wc_release_stock_for_order($o);
        $o->delete(true);
    }
    echo 'closed';
    return;
}
shelf_need(in_array($op,['start','restart'],true) && in_array($pool,['separate','shared'],true));
if (!WC()->cart) wc_load_cart();
lotbell_install();
if ($op==='start') {
    $first=lk_sample($ids,$pool,$scene,1,[0,0,0,0],$reverse);
    $middle=lk_sample($ids,$pool,$scene,2,$first['last'],$reverse);
    echo json_encode([$first,$middle],JSON_THROW_ON_ERROR);
} else {
    $stored=get_option(LK_STATE);
    shelf_need($stored['n']===2 && $stored['pool']===$pool && $stored['scene']===$scene);
    $final=lk_sample($ids,$pool,$scene,3,$stored['last'],$reverse);
    echo json_encode([$stored['last'],$final],JSON_THROW_ON_ERROR);
}
