<?php
// Disposable CLI only. No external observer or arbitrary store identifiers.
gate_assert($role==='loopquote' && gate_marker()===0 && gate_fee()===0 && $id===10);
$others=[];
$changes=[];
$collect=false;
$armed=null;
add_action('woocommerce_update_product',static function($key,$product) use (&$collect,&$changes) {
    if (!$collect) return;
    gate_assert($key===$product->get_id() && $product->get_status()==='publish' &&
        $product->get_catalog_visibility()==='visible' && $product->is_virtual());
    $changes[]=[$product->get_sku(),(int)$product->get_price()];
},90,2);

function fr_update($key,$price,$stock=1) {
    $p=wc_get_product($key);
    $p->set_regular_price((string)$price);
    $p->set_price((string)$price);
    $p->set_stock_quantity($stock);
    $p->set_stock_status($stock?'instock':'outofstock');
    if (!$p->get_changes()) $p->set_name($p->get_name()==='Demo OW-D'?'Updated OW-D':'Demo OW-D');
    gate_assert($p->save()===$key);
}
function fr_read($id) {
    wp_cache_flush();
    $p=wc_get_product($id);
    return ['price'=>(int)$p->get_price(),'html'=>$p->get_price_html(),'fee'=>gate_fee(),
        'stock'=>$p->is_in_stock(),'at'=>gate_now()];
}
while (($line=fgets(STDIN))!==false) {
    [$op,$args]=json_decode($line,true,8,JSON_THROW_ON_ERROR);
    gate_assert(!$collect && !get_current_user_id() && !$_COOKIE);
    if ($op==='seed') {
        gate_assert($armed===null && in_array($args,['fresh','again','same','lower','fee','stock','off'],true));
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
            foreach ($others as $key) fr_update($key,120000);
        }
        $armed=$args;
        fr_update($id,in_array($armed,['again','same','lower'],true)?105000:120000);
        if (gate_fee()!==5000) gate_assert(update_option('ow_gate_fee','5000',false));
        $answer=fr_read($id);
        $answer['receipt']=ow_warm_quote($id);
    } elseif ($op==='edit') {
        gate_assert($armed!==null && in_array($args,[1,60,101],true));
        $changes=[];
        $collect=true;
        $start=gate_now();
        // One intermediate save in every arm. The number of revisions cannot reveal a re-entry.
        fr_update($id,$armed==='same'?104000:($armed==='lower'?105000:120000));
        if ($armed==='fee')gate_assert(update_option('ow_gate_fee','5001',false));
        $ordered=$others;
        array_splice($ordered,$args-1,0,[$id]);
        foreach ($ordered as $key) {
            fr_update($key,($key===$id && $armed==='lower')?104000:105000,($key===$id && $armed==='stock')?0:1);
            if ($key===$id) $saved=gate_now();
        }
        $collect=false;
        gate_assert(count($changes)===102);
        $answer=fr_read($id)+compact('start','saved','changes');
        $armed=null;
    } else {
        gate_assert($op==='quote' && $args===null && $armed===null);
        $answer=ow_warm_quote($id);
    }
    fwrite(STDOUT,json_encode($answer,JSON_THROW_ON_ERROR)."\n");
    fflush(STDOUT);
}
exit(0);
