<?php
// CLI-only observer. The synthetic merchant has a single serialized writer.
if (PHP_SAPI !== 'cli' || $role !== 'firstinbox' || !defined('ABSPATH') ||
    !WP_HTTP_BLOCK_EXTERNAL || !DISABLE_WP_CRON || getcwd() !== getenv('OW_LAB') ||
    DB_HOST !== 'localhost:'.getcwd().'/store.sock' || get_current_user_id()) exit(1);

function relay_dates($id) {
    return [(int)get_post_meta($id, '_sale_price_dates_from', true),
        (int)get_post_meta($id, '_sale_price_dates_to', true)];
}
function relay_fee() {
    [$flat,$free]=get_option('ow_ib_methods');
    $min=(int)get_option("woocommerce_free_shipping_{$free}_settings")['min_amount'];
    ib_ok($min===500000);
    return (int)get_option("woocommerce_flat_rate_{$flat}_settings")['cost'];
}
function relay_write($kind,$id,$aux) {
    global $logbytes,$writes;
    $line=wp_json_encode([$kind,$id,$aux],JSON_THROW_ON_ERROR)."\n";
    $n=file_put_contents(getcwd().'/relay.log',$line,FILE_APPEND|LOCK_EX);
    ib_ok($n===strlen($line));
    $logbytes+=$n;
    $writes++;
}
function relay_attach() {
    global $flat_name;
    [$flat]=get_option('ow_ib_methods');
    $flat_name="woocommerce_flat_rate_{$flat}_settings";
    add_action('updated_option', static function($name,$old,$value) {
        if ($name===$GLOBALS['flat_name']) relay_write('fee',0,(int)$value['cost']);
    }, 100, 3);
    add_action('transition_post_status', static function($after,$before,$post) {
        if ($post->post_type==='product' && $after!==$before) {
            relay_write('status',(int)$post->ID,$after);
        }
    },100,3);
    foreach (['new','update'] as $k) {
        add_action("woocommerce_{$k}_product",static function($id,$p) use ($k) {
            relay_write($k,$id,[$p->get_status(),$p->is_in_stock(),(int)$p->get_price(),...relay_dates($id)]);
        },100,2);
    }
    foreach (['delete','trash'] as $k) {
        add_action("woocommerce_{$k}_product",static function($id) use ($k) {
            relay_write($k,$id,null);
        },100);
    }
}

global $wpdb;
if ($op==='relay_init') {
    $seed=ib_seed(array_fill(0,205,95000));
    ib_shipping(500000,5000);
    ib_ok(!file_exists(getcwd().'/relay.log') && touch(getcwd().'/relay.log'));
    ow_reply($seed);
}
if ($op==='relay_cold') {
    $ids=get_option('ow_ib_ids');
    $sql=$wpdb->num_queries;
    $boundaries=array_map('relay_dates',$ids);
    $fee=relay_fee();
    ow_reply([time(),$fee,$boundaries,$wpdb->num_queries-$sql]);
}
if ($op==='relay_log') {
    $cursor=$input['cursor'];
    $file=fopen(getcwd().'/relay.log','r');
    $len=fstat($file)['size'];
    ib_ok(is_int($cursor) && $cursor>=0 && $cursor<=$len && fseek($file,$cursor)===0);
    $lines=stream_get_contents($file);
    fclose($file);
    ib_ok(strlen($lines)===$len-$cursor);
    ow_reply([$len,$lines]);
}
if ($op==='relay_get') {
    $page=$input['page'];
    $include=$input['include'];
    ib_ok(is_int($page) && $page>=1 && $page<=3 && is_array($include) && count($include)<=100);
    $args=['orderby'=>'id','order'=>'asc','per_page'=>100,'page'=>$page,
        '_fields'=>'id,sku,type,is_in_stock,is_purchasable,is_password_protected,is_on_backorder,has_options,prices.price,prices.currency_code,prices.currency_minor_unit'];
    if ($include) $args['include']=implode(',',$include);
    $sql=$wpdb->num_queries;
    $at=time();
    $req=new WP_REST_Request('GET','/wc/store/v1/products');
    $req->set_query_params($args);
    $server=rest_get_server();
    $res=apply_filters('rest_post_dispatch',rest_do_request($req),$server,$req);
    $data=apply_filters('rest_pre_echo_response',$server->response_to_data($res,false),$server,$req);
    $text=wp_json_encode($data,JSON_THROW_ON_ERROR);
    $headers=$res->get_headers();
    ib_ok($res->get_status()===200 && !get_current_user_id());
    $db=$wpdb->num_queries-$sql;
    ow_reply([$at,time(),$res->get_status(),(int)$headers['X-WP-Total'],(int)$headers['X-WP-TotalPages'],$db,$text,relay_fee()]);
}
if ($op==='relay_mutate') {
    $writes=0;
    $logbytes=0;
    $ids=get_option('ow_ib_ids');
    $kind=$input['kind'];
    $at=time();
    if ($kind!=='blind') relay_attach();
    $base=$wpdb->num_queries;
    switch ($kind) {
        case 'quiet':
        case 'startDue':
        case 'endDue':
            break;
        case 'noop':
        case 'rename':
            $p=wc_get_product($ids[6]);
            if ($kind==='rename') $p->set_name('Edited title');
            ib_ok($p->save()===$ids[6]);
            break;
        case 'up':
        case 'down':
        case 'gap':
        case 'undo':
        case 'quickUp':
        case 'quickDown':
        case 'blind':
        case 'repair':
            $i=match ($kind) {'up','down'=>0,'gap','undo'=>23,'quickUp','quickDown'=>11,default=>20};
            $p=wc_get_product($ids[$i]);
            $price=in_array($kind,['up','gap','quickUp','blind'],true)?95001:95000;
            $p->set_sale_price((string)$price);
            $p->set_price((string)$price);
            ib_ok($p->save()===$ids[$i]);
            break;
        case 'out':
        case 'back':
            $p=wc_get_product($ids[1]);
            $p->set_stock_status($kind==='out'?'outofstock':'instock');
            ib_ok($p->save()===$ids[1]);
            break;
        case 'feeUp':
        case 'feeDown':
            ib_shipping(500000,$kind==='feeUp'?5001:5000);
            break;
        case 'new':
            $p=new WC_Product_Simple();
            $p->set_name('New item');
            $p->set_status('publish');
            $p->set_sku('INBOX-205');
            $p->set_tax_status('none');
            $p->set_regular_price('95000');
            $p->set_price('95000');
            $ids[]=$p->save();
            ib_ok(end($ids)>0 && update_option('ow_ib_ids',$ids));
            break;
        case 'draft':
        case 'publish':
            ib_ok(wp_update_post(['ID'=>$ids[205],'post_status'=>$kind])===$ids[205]);
            break;
        case 'delete':
            $p=wc_get_product($ids[205]);
            ib_ok($p->delete(true));
            break;
        case 'arm':
            $p=wc_get_product($ids[3]);
            $p->set_date_on_sale_from($at+6);
            $p->set_date_on_sale_to($at+15);
            $p->set_sale_price('94000');
            $p->set_price('120000');
            ib_ok($p->save()===$ids[3]);
            break;
        case 'startJob':
        case 'endJob':
            do_action($kind==='startJob'?'wc_product_start_scheduled_sale':'wc_product_end_scheduled_sale',$ids[3]);
            break;
        case 'burst':
            foreach (array_slice($ids,40,101) as $id) {
                $p=wc_get_product($id);
                $p->set_sale_price('95001');
                $p->set_price('95001');
                ib_ok($p->save()===$id);
            }
            break;
        default: ib_ok(false);
    }
    ow_reply([$at,time(),$writes,$logbytes,$wpdb->num_queries-$base]);
}
