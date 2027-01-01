<?php
// The hook only publishes public candidate prices in this disposable CLI shop.
gate_assert($role==='loopquote' && gate_marker()===0 && gate_fee()===0 && $id===10);
$others=[];
$changes=[];
$collect=false;
add_action('woocommerce_update_product',static function($key,$product) use (&$collect,&$changes) {
    if (!$collect) return;
    gate_assert($key===$product->get_id() && $product->get_status()==='publish' &&
        $product->get_catalog_visibility()==='visible' && $product->is_virtual() &&
        $product->get_price()==='105000' && !$product->get_sale_price());
    $changes[]=[$product->get_sku(),(int)$product->get_price()];
}, 90, 2);

function fp_set_price($key,$price,$stock=1) {
    $p=wc_get_product($key);
    gate_assert((int)$p->get_price()!==$price);
    $p->set_regular_price((string)$price);
    $p->set_price((string)$price);
    $p->set_stock_quantity($stock);
    $p->set_stock_status($stock?'instock':'outofstock');
    gate_assert($key===$p->save());
}
while (($line=fgets(STDIN))!==false) {
    [$op,$args]=json_decode($line,true,8,JSON_THROW_ON_ERROR);
    gate_assert(!$collect && !get_current_user_id() && !$_COOKIE);
    if ($op==='batch') {
        [$rank,$state]=$args;
        gate_assert(in_array($rank,[1,20,21,60,100,101],true) &&
            in_array($state,['ok','fee','stock','off'],true));
        if (!$others) {
            for ($i=1;$i<=100;$i++) {
                $p=new WC_Product_Simple();
                $p->set_sku(sprintf('OW-X%03d',$i));
                $p->set_name('Demo '.$p->get_sku());
                $p->set_regular_price('120000');
                $p->set_price('120000');
                $p->set_tax_status('none');
                $p->set_virtual(true);
                $p->set_manage_stock(true);
                $p->set_stock_quantity(1);
                $p->set_stock_status('instock');
                $p->set_status('publish');
                $others[]=$p->save();
            }
        } else {
            foreach ([$id,...$others] as $key) fp_set_price($key,120000);
        }
        $ordered=$others;
        array_splice($ordered,$rank-1,0,[$id]);
        $fee=$state==='fee'?5001:5000;
        if (gate_fee()!==$fee) gate_assert(update_option('ow_gate_fee',(string)$fee,false));
        $changes=[];
        $collect=true;
        $start=gate_now();
        foreach ($ordered as $key) {
            fp_set_price($key,105000,($key===$id && $state==='stock')?0:1);
            if ($key===$id) $saved=gate_now();
        }
        $collect=false;
        wp_cache_flush();
        $item=wc_get_product($id);
        $html=$item->get_price_html();
        $price=(int)$item->get_price();
        gate_assert(count($changes)===101 && $changes[$rank-1]===['OW-D',$price]
            && count(array_unique(array_column($changes,0)))===101 && $price===105000 &&
            $item->is_in_stock()===($state!=='stock') && gate_fee()===$fee);
        $answer=compact('start','saved','changes','html','price','fee')+['published'=>gate_now()];
    } else {
        gate_assert($op==='quote' && $args===null);
        $answer=ow_warm_quote($id);
    }
    fwrite(STDOUT,json_encode($answer,JSON_THROW_ON_ERROR)."\n");
    fflush(STDOUT);
}
exit(0);
