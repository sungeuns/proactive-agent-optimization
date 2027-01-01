<?php
/** Local synthetic coupon events. No registered destination or outgoing payload. */
require_once __DIR__.'/patch.php';
require_once __DIR__.'/fixture.php';
offerwatch_patch_guard();

function pn_guard($test) {
    if (!$test) throw new RuntimeException('Unexpected synthetic coupon state');
}

function pn_topics(&$topics, &$internal, &$approved_change, $approved) {
    // Exercise the native topic filters but stop before queueing any delivery.
    remove_all_actions('woocommerce_webhook_process_delivery');
    add_action('woocommerce_webhook_process_delivery', static function ($webhook) use (&$topics) {
        $topics[]=$webhook->get_topic();
    },10,1);
    foreach (['coupon.created','coupon.updated','coupon.deleted','coupon.restored','product.updated'] as $topic) {
        $wh=new WC_Webhook();
        $wh->set_topic($topic);
        $wh->set_status('active');
        pn_guard($wh->get_topic()===$topic && $wh->get_hooks() && !$wh->get_delivery_url());
        foreach ($wh->get_hooks() as $signal) add_action($signal,[$wh,'process'],10,1);
    }
    foreach (['new_coupon','update_coupon','trash_coupon','delete_coupon','update_product',
              'increase_coupon_usage_count','decrease_coupon_usage_count'] as $signal) {
        add_action('woocommerce_'.$signal,static function ($first) use ($signal,&$internal,&$approved_change,$approved) {
            $internal[]=$signal;
            $id=$first instanceof WC_Coupon ? $first->get_id() : (int)$first;
            if ($signal!=='update_product' && $id>0 && $id===$approved) $approved_change=true;
        },10,1);
    }
}

function pn_change($op,$id,$ids) {
    if ($op==='absent') {
        $old=new WC_Coupon('save10');
        pn_guard($old->get_id()>0);
        $old->delete(true);
        return 0;
    }
    if ($op==='create' || $op==='replacement') {
        pn_guard(!$id);
        $c=new WC_Coupon();
        $c->set_code('save10');
        $c->set_discount_type('fixed_cart');
        $c->set_amount($op==='create'?4000:10000);
        return $c->save();
    }
    if ($op==='restore') {
        pn_guard((bool)wp_untrash_post($id));
        return $id;
    }
    if ($op==='other') {
        $c=new WC_Coupon('private');
        pn_guard($c->get_id() && $c->get_email_restrictions());
        $c->set_amount($c->get_amount()==8000?7000:8000);
        $c->save();
        return $id;
    }
    $c=new WC_Coupon($id);
    pn_guard($c->get_id()===$id);
    switch ($op) {
        case 'allow': case 'reauthorize': case 'approve_again': case 'withdraw':
        case 'expired': return $id;
        case 'rotate': $c->set_code('rotated'); break;
        case 'revert': $c->set_code('save10'); break;
        case 'per_person': $c->set_usage_limit_per_user(1); break;
        case 'global': $c->set_usage_limit_per_user(0); break;
        case 'draft': $c->set_status('draft'); break;
        case 'cut': $c->set_amount(10000); break;
        case 'caption': $c->set_description('Synthetic internal text'); break;
        case 'minimum': $c->set_minimum_amount(110001); break;
        case 'boundary': $c->set_minimum_amount(110000); break;
        case 'maximum': $c->set_minimum_amount(0); $c->set_maximum_amount(109999); break;
        case 'both': $c->set_maximum_amount(110000); break;
        case 'exclude_sale': $c->set_exclude_sale_items(true); break;
        case 'allow_sale': $c->set_exclude_sale_items(false); break;
        case 'regular_only': $c->set_product_ids([$ids[0]]); break;
        case 'sale_only': $c->set_product_ids([$ids[1]]); break;
        case 'all_items': $c->set_product_ids([]); break;
        case 'percent': $c->set_amount(10); $c->set_discount_type('percent'); break;
        case 'limit': $c->set_usage_limit(1); break;
        case 'spent': case 'part': case 'last': $c->increase_usage_count(); return $id;
        case 'return': $c->decrease_usage_count(); return $id;
        case 'expand': $c->set_usage_limit(2); break;
        case 'unlimited': $c->set_usage_limit(0); break;
        case 'restrict': $c->set_email_restrictions(['guest@example.invalid']); break;
        case 'lift': $c->set_email_restrictions([]); break;
        case 'clock': $c->set_date_expires(time()+6); break;
        case 'renew': $c->set_date_expires(null); break;
        case 'trash': $c->delete(false); return $id;
        case 'republish': $c->set_status('publish'); break;
        case 'delete': $c->delete(true); return 0;
        case 'closed_change': $c->set_amount(12000); break;
        default: throw new RuntimeException('Unexpected test step');
    }
    pn_guard((int)$c->save()===$id);
    return $id;
}

function pn_public($ids) {
    $result=[];
    foreach ($ids as $id) {
        $view=ow_page($id);
        $request=new WP_REST_Request('GET','/wc/store/v1/products/'.$id);
        $response=rest_do_request($request);
        pn_guard($response->get_status()===200);
        $r=json_decode(wp_json_encode($response->get_data()),true,64,JSON_THROW_ON_ERROR);
        $full=wp_json_encode([$view,$r]);
        $result[]=[
            'sku'=>$r['sku'],
            'html'=>trim(wp_strip_all_tags($view['html'])),
            'offer'=>$view['schema']['offers'][0]['price'],
            'price'=>$r['prices']['price'],
            'sale'=>$r['on_sale'],
            'stock'=>$r['is_in_stock'] && $r['is_purchasable'],
            'contains_name'=>stripos($full,'save10')!==false || stripos($full,'rotated')!==false,
            'mentions_coupon'=>stripos($full,'coupon')!==false,
        ];
    }
    $paths=[];
    foreach (['coupons','cart/coupons'] as $path) {
        $res=rest_do_request(new WP_REST_Request('GET','/wc/store/v1/'.$path));
        $paths[]=['http'=>$res->get_status(),'empty'=>$res->get_data()===[]];
    }
    return ['products'=>$result,'paths'=>$paths];
}

function pn_read($op) {
    pn_guard(WP_HTTP_BLOCK_EXTERNAL && get_current_user_id()===0);
    $state=get_option('pn_scope',['id'=>0,'approved'=>0,'shown'=>false,'digest'=>'','rev'=>0]);
    $ids=array_map('wc_get_product_id_by_sku',['DESK','LIGHT']);
    $topics=$hooks=[];
    $edited=false;
    if ($op!=='absent') pn_topics($topics,$hooks,$edited,$state['approved']);
    $id=pn_change($op,(int)$state['id'],$ids);
    $state['id']=$id;
    $grant=in_array($op,['allow','reauthorize','approve_again'],true);
    if ($grant) $state['approved']=$id;
    if ($op==='withdraw') $state['approved']=0;
    $event=null;
    $seconds=0;
    $live=false;
    $exhausted=$expired=false;
    $digest='';
    if ($id && get_post_status($id)==='publish') {
        $coupon=new WC_Coupon($id);
        $end=$coupon->get_date_expires();
        if ($end) $seconds=$end->getTimestamp()-time();
        $expired=$end && $seconds<0;
        $exhausted=$coupon->get_usage_limit()>0 && $coupon->get_usage_count()>=$coupon->get_usage_limit();
        $permitted=$id===$state['approved'] && $coupon->get_code()==='save10'
            && !$coupon->get_email_restrictions() && !$coupon->get_usage_limit_per_user();
        $live=$permitted && !$expired && !$exhausted;
        if ($live) {
            $digest=hash('sha256',wp_json_encode([
                $coupon->get_discount_type(),$coupon->get_amount(),$coupon->get_minimum_amount(),
                $coupon->get_maximum_amount(),$coupon->get_exclude_sale_items(),$coupon->get_product_ids(),
                $end?$end->getTimestamp():null,
            ]));
        }
    } else {
        $permitted=false;
    }
    if (!$permitted) $state['approved']=0;
    $signal=$grant || $edited || $op==='withdraw' || ($expired && $state['shown']);
    if ($signal && ($live!==$state['shown'] || $digest!==$state['digest'])) {
        $event=['scope'=>'PAIR','revision'=>++$state['rev'],'action'=>$live?'recheck':'retire'];
        $state['shown']=$live;
        $state['digest']=$digest;
    }
    update_option('pn_scope',$state,false);
    return compact('topics','hooks','edited','permitted','live','exhausted','expired','event','seconds')+pn_public($ids);
}
