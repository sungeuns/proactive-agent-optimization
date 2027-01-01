<?php
/** Exercise one fixed synthetic size range in a disposable store only. */
require_once __DIR__.'/variant_catalog.php';
require_once __DIR__.'/terms_signal.php';
offerwatch_patch_guard();

function fresh_seed() {
    $p = new WC_Product_Variable();
    $p->set_status('publish');
    $p->set_tax_status('none');
    $p->set_name('Synthetic size panel');
    $p->set_sku('SIZE');
    $attr=new WC_Product_Attribute();
    $attr->set_name('size');
    $attr->set_variation(true);
    $attr->set_visible(true);
    $attr->set_options(array_map('strval',range(1,24)));
    $p->set_attributes([$attr]);
    $id=$p->save();
    $ids=[];
    foreach (range(1,24) as $i) {
        $v=new WC_Product_Variation();
        $v->set_parent_id($id);
        $v->set_menu_order($i);
        $v->set_attributes(['size'=>(string)$i]);
        $ids["SIZE-$i"]=ow_item($v,['sku'=>"SIZE-$i",'price'=>150000]);
    }
    WC_Product_Variable::sync($id);
    return ['parent'=>$id,'ids'=>$ids];
}

function fresh_run($input) {
    if ($input['op']==='create') return fresh_seed();
    $id=wc_get_product_id_by_sku('SIZE');
    if ($input['op']==='export') {
        $req=new WP_REST_Request('GET','/wc/store/v1/products');
        $req->set_query_params(['parent'=>(string)$id,'type'=>'variation','per_page'=>100,'orderby'=>'id',
            'order'=>'asc','_fields'=>$input['fields']]);
        $res=rest_do_request($req);
        $res=rest_filter_response_fields($res,rest_get_server(),$req);
        vc_require($res->get_status()===200);
        $h=array_change_key_case($res->get_headers(),CASE_LOWER);
        return ['total'=>(int)$h['x-wp-total'],'pages'=>(int)$h['x-wp-totalpages'],'body'=>$res->get_data()];
    }
    vc_require($id>0 && $input['op']==='apply');
    $snapshots=[];
    foreach ($input['records'] as $draft) {
        vc_require(count($draft['items'])===24);
        $changed=false;
        foreach ($draft['items'] as $row) {
            $size=$row['size'];
            $sku=$row['sku'];
            vc_require($sku==="SIZE-$size");
            $v=wc_get_product(wc_get_product_id_by_sku($sku));
            vc_require($v->get_parent_id()===$id && $v->get_attribute('size')===$size);
            if ((int)$v->get_price()!==$row['price'] || $v->is_in_stock()!==$row['stock']) {
                $v->set_regular_price((string)$row['price']);
                $v->set_price((string)$row['price']);
                $v->set_stock_status($row['stock']?'instock':'outofstock');
                $v->save();
                $changed=true;
            }
        }
        if ($changed) {
            WC_Product_Variable::sync($id);
            wc_delete_product_transients($id);
        }
        if (ow_terms_signal()!=$draft['terms']) ow_terms($draft['terms']);
        $rows=vc_public('',['type'=>'variation','parent'=>[$id],'orderby'=>'id','order'=>'asc','per_page'=>100]);
        vc_require($rows['status']===200 && count($rows['rows'])===24);
        $items=[];
        foreach ($rows['rows'] as $index=>$r) {
            $i=$index+1;
            vc_require($r['parent']===$id && $r['sku']==="SIZE-$i" && !$r['backorder']);
            $items[]=['sku'=>$r['sku'],'size'=>(string)$i,'price'=>$r['price'],'stock'=>$r['stock']&&$r['purchasable']];
        }
        $snapshots[]=['items'=>$items,'terms'=>ow_terms_signal()];
    }
    return $snapshots;
}
