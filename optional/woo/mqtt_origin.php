<?php
/** Loaded only by the guarded, disposable CLI runner. */
require_once __DIR__.'/resend_source.php';
offerwatch_patch_guard();

function mo_amount() {
    if (!get_option('mo_permit')) return 0;
    $doc=rs_read(rs_allow('save10'));
    if (!$doc) return 0;
    $rule=$doc['coupons'][0];
    if ($rule['kind']!=='fixed_cart' || $rule['minimum']>$doc['price']) return 0;
    $price=$doc['price']-$rule['amount'];
    return $price+(($rule['free'] || $price>=$doc['threshold'])?0:$doc['shipping']);
}

function mo_scan($force) {
    global $wpdb;
    $startup=$wpdb->num_queries;
    $hint=(bool)get_option('mo_dirty');
    $row=get_option('mo_snapshot', ['notice'=>null,'pending'=>false]);
    $before=$row['notice']['rev']??0;
    if ($force || $hint) {
        $amount=mo_amount();
        if (!$amount) delete_option('mo_permit');
        if (($row['notice']['amount']??0)!==$amount) {
            $row=['notice'=>['sku'=>'LAMP','rev'=>$before+1,
                'state'=>$amount?'live':'withdrawn','amount'=>$amount,
                'end'=>rs_rules()['save10']],'pending'=>true];
            rs_check(update_option('mo_snapshot',$row,false));
        }
        if ($hint) delete_option('mo_dirty');
    }
    return ['hint'=>$hint,'rev'=>$row['notice']['rev']??0,'pending'=>$row['pending'],
        'queries'=>$wpdb->num_queries-$startup,'startup'=>$startup];
}

function mo_main($in) {
    rs_check(WP_HTTP_BLOCK_EXTERNAL && get_current_user_id()===0);
    $op=$in['op'];
    if ($op==='prepare') {
        rs_prepare();
        return ['ready'=>true];
    }
    if ($op==='scan' || $op==='check') return mo_scan($op==='scan');
    if ($op==='pending' || $op==='ack') {
        $row=get_option('mo_snapshot',['notice'=>null,'pending'=>false]);
        if ($op==='pending') return ['notice'=>$row['pending']?$row['notice']:null];
        $ok=$row['pending'] && $row['notice']['rev']===$in['rev'];
        if ($ok) {
            $row['pending']=false;
            rs_check(update_option('mo_snapshot',$row,false));
        }
        return ['accepted'=>$ok];
    }
    $id=rs_allow('save10')['coupon'];
    $events=[];
    $mode=$in['mode'];
    if ($mode!=='off') foreach (['new_coupon','update_coupon','trash_coupon','delete_coupon'] as $topic) {
        add_action('woocommerce_'.$topic,static function ($key) use ($topic,&$events,$id,$mode) {
            $events[]=$topic;
            if ((int)$key!==$id) return;
            if ($mode==='exit') ow_reply(['events'=>$events,'stopped'=>true]);
            update_option('mo_dirty',true,false);
        },10,1);
    }
    switch ($op) {
        case 'approve':
            rs_check(rs_read(rs_allow('save10'))!==null);
            update_option('mo_permit',true,false);
            update_option('mo_dirty',true,false);
            break;
        case 'revoke':
            delete_option('mo_permit');
            break;
        case 'pause': case 'restore': case 'delete': case 'limit': case 'open':
            $c=new WC_Coupon($id);
            if ($op==='delete') $c->delete(true);
            else {
                if ($op==='limit' || $op==='open') $c->set_usage_limit_per_user($op==='limit'?1:0);
                else $c->set_status($op==='pause'?'draft':'publish');
                $c->save();
            }
            break;
        case 'replace':
            $new=new WC_Coupon();
            $new->set_code('save10');
            $new->set_discount_type('fixed_cart');
            $new->set_amount(20000);
            rs_check($new->save()!==$id);
            break;
        case 'cycle': rs_change('add','save10'); rs_change('remove','save10'); break;
        case 'noop': break;
        case 'add': case 'remove': case 'note': case 'personal': rs_change($op,'save10'); break;
        default: throw new RuntimeException('Unexpected synthetic operation');
    }
    return ['events'=>$events,'stopped'=>false];
}
