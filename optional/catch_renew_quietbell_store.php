<?php
// Loaded only in the command-line lab after the Woo fixture checks its environment.
shelf_need($role==='livecross' && PHP_SAPI==='cli' && WP_HTTP_BLOCK_EXTERNAL &&
    WP_HOME==='http://offerwatch.invalid' && !get_current_user_id());

function qb_measure(callable $fn): array {
    global $wpdb;
    $start=hrtime(true);
    $before=$wpdb->num_queries;
    $value=$fn();
    $ns=hrtime(true)-$start;
    $queries=$wpdb->num_queries-$before;
    shelf_need(!$wpdb->last_error);
    return compact('value','queries','ns');
}

function qb_mark(string $op, string $loss): array {
    $ids=get_option('shelf_ids');
    $rates=get_option('shelf_rates');
    $events=[];
    foreach (['woocommerce_update_product_variation','woocommerce_update_product',
              'woocommerce_variation_set_stock','woocommerce_variation_set_stock_status',
              'woocommerce_updated_product_stock','woocommerce_product_set_stock',
              'woocommerce_product_set_stock_status'] as $tag) {
        add_action($tag,static function($product) use (&$events,$tag,$ids) {
            $id=$product instanceof WC_Product ? $product->get_id() : $product;
            if (is_numeric($id) && in_array((int)$id,$ids,true)) $events[]=$tag;
        },1000,1);
    }
    add_action('updated_option',static function($name) use (&$events,$rates) {
        if (in_array($name,$rates,true)) $events[]='shipping';
        if ($name==='livecross_fee') $events[]='fee';
    },1000,1);
    $direct=false;
    $start=hrtime(true);
    switch ($op) {
        case 'silentHold':
        case 'hold':
        case 'silentExtend':
            $draft=wc_get_order(get_option('livecross_draft'));
            shelf_need($draft && $draft->get_created_via()==='livecross' && !$draft->get_customer_id());
            wc_reserve_stock_for_order($draft);
            $direct=$op==='hold';
            break;
        case 'silentRelease':
            lcs_release();
            break;
        case 'feeOn':
        case 'feeOff':
            shelf_need(update_option('livecross_fee',$op==='feeOn'?'1':'0'));
            break;
        case 'freightOn':
        case 'freightOff':
            $key=$rates['04524'];
            $config=get_option($key);
            $config['cost']=$op==='freightOn'?'4001':'4000';
            shelf_need(update_option($key,$config));
            WC_Cache_Helper::get_transient_version('shipping',true);
            break;
        case 'empty':
        case 'refill':
            $n=$op==='empty'?0:1;
            shelf_need((int)wc_update_product_stock($ids['OW-S'],$n,'set')===$n);
            break;
        case 'rename':
            for ($i=0;$i<6;$i++) {
                $p=wc_get_product($ids['OW-BED']);
                $p->set_name("Demo {$i}");
                $p->save();
            }
            break;
        case 'queenLow':
        case 'queenHigh':
        case 'singleLow':
        case 'singleMiddle':
        case 'singleHigh':
            $sku=str_starts_with($op,'queen')?'OW-Q':'OW-S';
            $price=['queenLow'=>'96000','queenHigh'=>'97000','singleLow'=>'95999',
                'singleMiddle'=>'96000','singleHigh'=>'96001'][$op];
            $p=wc_get_product($ids[$sku]);
            $p->set_sale_price($price);
            $p->set_price($price);
            $p->save();
            break;
        default: throw new RuntimeException('unknown operation');
    }
    $end=hrtime(true);
    // This writer serializes updates. One private counter survives a lost wake-up.
    $dirty=$direct || count($events)>0;
    $marker=qb_measure(static function() use ($dirty,$loss) {
        if (!$dirty || $loss==='all') return false;
        $old=(int)get_option('quietbell_revision');
        shelf_need(update_option('quietbell_revision',$old+1,false));
        return true;
    });
    $native=$events && $loss==='none';
    $wake=$dirty && $loss==='none';
    return compact('events','direct','native','wake','marker','start','end');
}

function qb_revision(): int {
    global $wpdb;
    $raw=$wpdb->get_var("SELECT option_value FROM {$wpdb->options} WHERE option_name='quietbell_revision'");
    shelf_need(is_string($raw) && ctype_digit($raw));
    return (int)$raw;
}

function qb_reservations(bool $timer) {
    global $wpdb;
    $ids=get_option('shelf_ids');
    $pair=[$ids['OW-Q'],$ids['OW-S']];
    $where=$wpdb->prepare('WHERE product_id IN (%d,%d) AND expires>NOW()',...$pair);
    if ($timer) {
        $delay=$wpdb->get_var("SELECT TIMESTAMPDIFF(SECOND,NOW(),MIN(expires))
             FROM {$wpdb->wc_reserved_stock} {$where}");
        return $delay===null?null:(int)$delay;
    }
    $byId=$wpdb->get_results("SELECT product_id,SUM(stock_quantity) AS units
        FROM {$wpdb->wc_reserved_stock} {$where} GROUP BY product_id",OBJECT_K);
    return array_map(static fn($id)=>(int)($byId[$id]->units??0),$pair);
}

function qb_fields(): string {
    global $wpdb;
    $ids=get_option('shelf_ids');
    $rates=get_option('shelf_rates');
    $product=$wpdb->get_results($wpdb->prepare(
        "SELECT post_id,meta_key,meta_value FROM {$wpdb->postmeta}
         WHERE post_id IN (%d,%d) AND meta_key IN ('_price','_stock','_stock_status','attribute_size')
         ORDER BY post_id,meta_key,meta_id",$ids['OW-Q'],$ids['OW-S']),ARRAY_N);
    $charges=$wpdb->get_results($wpdb->prepare(
        "SELECT option_name,option_value FROM {$wpdb->options}
         WHERE option_name IN (%s,%s,'livecross_fee') ORDER BY option_name",
         $rates['04524'],$rates['63122']),ARRAY_N);
    shelf_need(count($product)===8 && count($charges)===3);
    return hash('sha256',json_encode([$product,$charges],JSON_THROW_ON_ERROR));
}

switch ($input['op']) {
    case 'qb_setup':
        shelf_need(add_option('quietbell_revision',0,'',false));
        update_option('woocommerce_hold_stock_minutes','1');
        ow_reply([get_option('woocommerce_hold_stock_minutes')]);
    case 'qb_change':
        ow_reply(qb_mark($input['change'],$input['loss']));
    case 'qb_probe':
        ow_reply(['revision'=>qb_measure('qb_revision'),'held'=>qb_measure(static fn()=>qb_reservations(false)),'fields'=>qb_measure('qb_fields')]);
    case 'qb_quote':
        $quote=qb_measure(static function() {
            $rows=lcs_products();
            $output=[];
            foreach (['04524','63122'] as $zone) {
                foreach (['OW-Q','OW-S'] as $sku) $output[]=$rows['seller'][$sku]['quote'][$zone];
            }
            return $output;
        });
        $timer=$input['timer'] ? qb_measure(static fn()=>qb_reservations(true)) : null;
        ow_reply(compact('quote','timer'));
}
