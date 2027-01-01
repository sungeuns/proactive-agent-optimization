<?php
// Installed solely in the offline Clerk harness. No customer identities or webhook calls.
ck_need(PHP_SAPI==='cli' && ABSPATH===getenv('OW_LAB').'/wordpress/' &&
    getcwd()===getenv('OW_LAB') && DISABLE_WP_CRON && WP_HTTP_BLOCK_EXTERNAL &&
    WC_VERSION==='11.4.1' && !get_current_user_id());

function dbell_read($id) {
    $p=wc_get_product($id);
    ck_need($p && $p->get_type()==='simple' && $p->get_status()==='publish' &&
        $p->get_regular_price()==='120000' && $p->managing_stock() && $p->is_in_stock());
    return [(int)$p->get_price(),(int)wc_get_held_stock_quantity($p)];
}
function dbell_fares() {
    return array_map(fn($key)=>(int)(get_option($key)['cost']??0),get_option('ck_rates'));
}
function dbell_state($id) {
    return [ck_now(),(int)get_post_meta($id,'_price',true),dbell_read($id)[0],
        in_array($id,WC_Data_Store::load('product')->get_starting_sales())];
}
function dbell_selected($ids,$events) {
    $start=ck_now();
    $old=get_option('dbell_selected',[]);
    $fares=dbell_fares();
    $read=$items=$future=[];
    $touched=[];
    foreach($events as $event) if($event[0]==='p')$touched[$event[1]]=true;
    foreach($ids as $i=>$id){
        $due=$old['future'][$i]??0;
        if(!$old || isset($touched[$i]) || $old['items'][$i][1] ||
            ($due>0 && $due<=$start)) {
            $items[]=dbell_read($id);
            $next=(wc_get_product($id)->get_date_on_sale_from('edit')?->getTimestamp()??0)*1000;
            $future[]=$next>$start?$next:0;
            $read[]=$i;
        }else{
            $items[]=$old['items'][$i];
            $future[]=$due;
        }
    }
    update_option('dbell_selected',compact('items','future'),false);
    $finish=ck_now();
    return compact('start','items','future','read','fares','finish');
}
function dbell_phase($rev,$reverse,$late,$track) {
    $skus=array_slice(panel_names(),0,8);
    $ids=array_map('wc_get_product_id_by_sku',$skus);
    ck_need(count(array_unique($ids))===8);
    $start=ck_now();
    $events=[];
    add_action('woocommerce_update_product', function($id)use(&$events,$ids){
        $i=array_search($id,$ids,true);
        ck_need($i!==false);
        $row=dbell_read($id);
        $events[]=['p',$i,ck_now(),$row,dbell_fares()];
    },99,1);
    add_action('updated_option', function($key)use(&$events,$ids){
        $i=array_search($key,get_option('ck_rates'),true);
        if($i===false)return;
        $rows=array_map('dbell_read',$ids);
        $events[]=['f',$i,ck_now(),$rows,dbell_fares()];
    },99,1);
    add_action('wc_after_products_starting_sales',function($affected)use(&$events,$ids){
        ck_need(count($affected)===1 && (int)reset($affected)===$ids[6]);
        $events[]=['s',6,ck_now(),dbell_read($ids[6]),dbell_fares()];
    },99,1);
    $fees=match($rev){
        1=>[4000,4000],4=>[5000,4000],6=>[5000,3400],7=>[3000,3400],default=>null
    };
    $changes=match($rev){
        2=>array_fill(0,8,96000),
        3=>[98000,98000,98000,98000,98000,96000,120000,96000],
        4=>[95000,96000,97000,96000,96500,95000,120000],
        5=>[1=>98000,2=>95000],
        default=>[]
    };
    $edit=function()use($fees){
        if(!$fees) return;
        foreach(get_option('ck_rates') as $i=>$key){
            update_option($key,['title'=>'Flat','cost'=>(string)$fees[$i],'tax_status'=>'none','type'=>'order']);
        }
        WC_Cache_Helper::get_transient_version('shipping',true);
    };
    if($reverse)$edit();
    $target=null;
    foreach(($reverse?array_reverse($changes,true):$changes) as $i=>$amount){
        $p=wc_get_product($ids[$i]);
        if($i===6 && $rev===4) {
            $target=1000*(time()+6);
            $p->set_date_on_sale_from(intdiv($target,1000));
            $p->set_sale_price('95000');
            $p->set_price('120000');
        } else {
            $p->set_sale_price($amount===120000?'':(string)$amount);
            $p->set_price((string)$amount);
        }
        $p->save();
    }
    if(!$reverse)$edit();
    if($rev===4) wc_reserve_stock_for_order(ck_order());
    $boundary=[];
    if($rev===5) {
        if($late)$boundary[]=dbell_state($ids[6]);
        do_action('woocommerce_scheduled_sales');
        if($late)$boundary[]=dbell_state($ids[6]);
        wc_release_stock_for_order(ck_order());
    }
    $done=ck_now();
    if($track)$selected=dbell_selected($ids,$events);
    $fares=dbell_fares();
    $items=array_map('dbell_read',$ids);
    $at=ck_now();
    $counts=ck_counts();
    return compact('start','events','target','done','fares','items','at','counts')+
        ($late?compact('boundary'):[])+($track?compact('selected'):[]);
}
ow_reply(match($input['op']){
    'setup'=>panel_seed(),
    'phase'=>dbell_phase($input['rev'],$input['reverse'],$input['late'],$input['track']),
    'guest'=>ck_guest($input['zip'],$input['sku']),
    'close'=>ck_close(),
});
