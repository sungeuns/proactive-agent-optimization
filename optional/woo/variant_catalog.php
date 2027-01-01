<?php
/** Read native option forms, structured data and Store API in a private, synthetic store only. */
require_once __DIR__.'/fixture.php';
require_once __DIR__.'/patch.php';
offerwatch_patch_guard();

function vc_require($ok) {
    if (!$ok) throw new RuntimeException('Unrecognized local variant fixture');
}

function vc_create(int $n) {
    $p = new WC_Product_Variable();
    $p->set_status('publish');
    $p->set_tax_status('none');
    $p->set_name("Test $n");
    $p->set_sku("V$n");
    $attrs = [];
    foreach (['size'=>array_map('strval', range(1,$n)), 'finish'=>['matte','gloss']] as $name=>$values) {
        $a = new WC_Product_Attribute();
        $a->set_name($name);
        $a->set_visible(true);
        $a->set_variation(true);
        $a->set_options($values);
        $attrs[] = $a;
    }
    $p->set_attributes($attrs);
    $p->set_default_attributes(['size'=>'1','finish'=>'matte']);
    $id = $p->save();
    $ids = [];
    foreach (range(1,$n) as $i) {
        $v = new WC_Product_Variation();
        $v->set_parent_id($id);
        $v->set_menu_order($i);
        $v->set_attributes(['size'=>(string)$i,'finish'=>$i===2?'gloss':'matte']);
        $amount = [1=>135000,2=>99999,3=>80000,$n=>120000][$i] ?? (130000+$i);
        $ids[$i] = ow_item($v,['sku'=>"V$n-$i",'price'=>$amount,'stock'=>$i!==3]);
    }
    WC_Product_Variable::sync($id);
    return ['parent'=>$id,'ids'=>$ids];
}

function vc_change($n,$stage) {
    $id = wc_get_product_id_by_sku("V$n");
    $v = wc_get_product(wc_get_product_id_by_sku("V$n-$n"));
    vc_require($v && $v->get_parent_id()===$id);
    $interval = current_time('timestamp',true);
    // Constant UTC bounds spanning this isolated measurement.
    vc_require($interval > 1767225600 && $interval < 1896080400);
    $v->set_sale_price('100000');
    $v->set_date_on_sale_from('2026-01-01T00:00:00Z');
    $v->set_date_on_sale_to('2030-01-31T09:00:00Z');
    $v->set_price('100000');
    $v->set_stock_status(in_array($stage,['empty','hidden'],true)?'outofstock':'instock');
    $v->save();
    if ($stage==='overlap') {
        $w = new WC_Product_Variation();
        $w->set_parent_id($id);
        $w->set_menu_order($n+1);
        $w->set_attributes(['size'=>(string)$n,'finish'=>'']);
        ow_item($w,['sku'=>"V$n-X",'price'=>125000]);
    }
    update_option('woocommerce_hide_out_of_stock_items',$stage==='hidden'?'yes':'no');
    $terms=ow_terms(['before_coupon'=>$stage!=='after']);
    WC_Product_Variable::sync($id);
    wc_delete_product_transients($id);
    return $terms;
}

function vc_form($p,$limit) {
    global $product;
    $product=$p;
    $filter=static fn()=>$limit;
    if ($limit!==null) add_filter('woocommerce_ajax_variation_threshold',$filter);
    ob_start();
    woocommerce_variable_add_to_cart();
    $body=ob_get_clean();
    if ($limit!==null) remove_filter('woocommerce_ajax_variation_threshold',$filter);
    vc_require(preg_match('/data-product_variations="([^"]+)"/',$body,$m));
    $rows=json_decode(html_entity_decode($m[1],ENT_QUOTES,'UTF-8'),true,64,JSON_THROW_ON_ERROR);
    $project=[];
    if (is_array($rows)) {
        foreach ($rows as $v) {
            $project[] = [$v['sku'],$v['display_price'],$v['is_in_stock'],$v['is_purchasable'],$v['variation_id']];
        }
    } else vc_require($rows===false);
    return ['bytes'=>strlen($body),'embedded'=>is_array($rows),'rows'=>$project];
}

function vc_schema($p,$params) {
    $_GET=$params;
    $page=ow_page($p->get_id());
    $_GET=[];
    $ld=$page['schema'];
    $offer=$ld['offers'][0];
    vc_require(count($ld['offers'])===1 && $ld['@type']==='Product');
    return ['sku'=>$ld['sku'],'group'=>$ld['inProductGroupWithID']??null,
            'html'=>trim(wp_strip_all_tags($page['html'])),
            'offer'=>array_intersect_key($offer,array_flip(['@type','priceCurrency','availability',
                'price','validThrough','lowPrice','highPrice','offerCount']))];
}

function vc_public($path,$args=[]) {
    $request=new WP_REST_Request('GET','/wc/store/v1/products'.$path);
    $request->set_query_params($args);
    $reply=rest_do_request($request);
    $payload=wp_json_encode($reply->get_data());
    $data=json_decode($payload,true,64,JSON_THROW_ON_ERROR);
    $status=$reply->get_status();
    $rows=[];
    if ($status===200) {
        foreach (($path===''?$data:[$data]) as $v) {
            vc_require($v['prices']['currency_code']==='KRW' && $v['prices']['currency_minor_unit']===0);
            vc_require(is_string($v['prices']['price']) && ctype_digit($v['prices']['price']));
            $rows[]=['id'=>$v['id'],'sku'=>$v['sku'],'parent'=>$v['parent']??null,
                'type'=>$v['type'],'price'=>(int)$v['prices']['price'],'stock'=>$v['is_in_stock'],
                'purchasable'=>$v['is_purchasable'],'backorder'=>$v['is_on_backorder'],
                'sale'=>$v['on_sale'],'variation_count'=>count($v['variations']??[])];
        }
    }
    return ['status'=>$status,'rows'=>$rows];
}

function vc_read($n) {
    $id=wc_get_product_id_by_sku("V$n");
    $p=wc_get_product($id);
    $last=wc_get_product(wc_get_product_id_by_sku("V$n-$n"));
    parse_str((string)wp_parse_url($last->get_permalink(),PHP_URL_QUERY),$q);
    $params=array_intersect_key($q,array_flip(['attribute_size','attribute_finish']));
    vc_require(count($params)===2);
    $choices=['parent'=>[],'default'=>['attribute_size'=>'1','attribute_finish'=>'matte'],
        'cheap'=>['attribute_size'=>'2','attribute_finish'=>'gloss'],
        'partial'=>['attribute_size'=>(string)$n],
        'wrong'=>['attribute_size'=>'0','attribute_finish'=>'gloss'],
        'target'=>$params];
    $forms=['native'=>vc_form($p,null),'all'=>vc_form($p,100),'none'=>vc_form($p,0)];
    $schemas=[];
    foreach ($choices as $key=>$args) $schemas[$key]=vc_schema($p,$args);
    $filter=['sku'=>"V$n-2,V$n-$n"];
    $api=['parent'=>vc_public("/$id"),'target'=>vc_public('/'.$last->get_id()),
          'default'=>vc_public(''),
          'pair'=>vc_public('',$filter+['type'=>'variation']),'plain'=>vc_public('',$filter)];
    return ['params'=>$params,'count'=>count($p->get_children()),'forms'=>$forms,'schemas'=>$schemas,'api'=>$api];
}

function vc_run($input) {
    $n=$input['size'];
    vc_require(in_array($n,[4,30,31,64],true));
    switch ($input['op']) {
        case 'create':return vc_create($n);
        case 'read':return vc_read($n);
        case 'change':
            vc_require(in_array($input['stage'],['sale','empty','hidden','after','overlap'],true));
            return vc_change($n,$input['stage']);
    }
    throw new RuntimeException('Unrecognized fixture phase');
}
