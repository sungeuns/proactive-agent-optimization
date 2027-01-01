<?php
// Private two-coupon measurement, no remote delivery or hooks on web requests.
(static function () {
    $dir = getenv('OW_LAB');
    if (PHP_SAPI !== 'cli' || !$dir || !preg_match('~^/tmp/ow-wc-[a-zA-Z0-9_-]+$~D', $dir)
        || getcwd() !== $dir || !defined('ABSPATH') || ABSPATH !== "$dir/wordpress/"
        || !defined('WP_HTTP_BLOCK_EXTERNAL') || !WP_HTTP_BLOCK_EXTERNAL || !DISABLE_WP_CRON
        || WP_ENVIRONMENT_TYPE !== 'local' || WP_HOME !== 'http://offerwatch.invalid'
        || DB_HOST !== "localhost:$dir/store.sock" || ($GLOBALS['role'] ?? null) !== 'versions') return;
    $op=$GLOBALS['input']['sparse']??null;
    if (($GLOBALS['input']['blend']['op']??null)==='edit') $op='edit';
    if (!$op) return;
    $need=static function($ok){
        if (!$ok) throw new RuntimeException('Sparse shop fixture');
    };
    $now=static fn()=>(int)floor(microtime(true)*1000);
    $start=$now();
    $events=[];
    $targets=static function() use ($need) {
        $a=get_option('ow_blend_grant')['identity']['cid']??null;
        $b=get_option('ow_sparse_other')['id']??null;
        $need(is_int($a)&&is_int($b)&&$a>0&&$b>0&&$a!==$b);
        return ['tea'=>$a,'other'=>$b];
    };
    if ($op==='edit'||$op==='flip') {
        add_action('woocommerce_coupon_updated_props', static function($coupon,$props) use (&$events,$now,$targets,$need) {
            $key=array_search($coupon->get_id(),$targets(),true);
            $need($key!==false);
            $events[]=['key'=>$key,'at'=>$now(),'limit'=>(int)$coupon->get_limit_usage_to_x_items(),
                'changed'=>in_array('limit_usage_to_x_items',$props,true)];
        },15,2);
    }
    if ($op!=='edit') add_action('wp_loaded',static function() use ($op,$targets,$need) {
        if ($op==='init') {
            $ids=get_option('ow_window')['ids'];
            $b=new WC_Coupon();
            $b->set_code('other-'.bin2hex(random_bytes(8)));
            $b->set_discount_type('fixed_product');
            $b->set_amount(1);
            $b->set_product_ids([$ids[5]]);
            $b->set_limit_usage_to_x_items(2);
            $b->set_date_expires(time()+60);
            $need($b->save()>0);
            update_option('ow_sparse_other',['id'=>$b->get_id()],false);
        } elseif ($op==='flip') {
            $b=new WC_Coupon($targets()['other']);
            $b->set_limit_usage_to_x_items($b->get_limit_usage_to_x_items()?0:2);
            $need($b->save()>0);
        } else $need($op==='scan');
    },48);
    add_action('shutdown',static function() use ($op,$targets,$need,$now,$dir,$start,&$events) {
        $state=null;
        if ($op==='scan'||$op==='init') {
            $state=[];
            foreach($targets() as $key=>$id){
                $c=new WC_Coupon($id);
                $need($c->get_id()===$id && $c->get_status()==='publish'
                    && $c->get_date_expires()->getTimestamp()>time());
                $need(count($c->get_product_ids())===($key==='tea'?20:1));
                $state[$key]=(int)$c->get_limit_usage_to_x_items();
            }
        }
        $finish=$now();
        $raw=json_encode(compact('op','start','finish','state','events'),JSON_THROW_ON_ERROR);
        $need(file_put_contents("$dir/sparse.json",$raw)===strlen($raw));
    },98);
})();
