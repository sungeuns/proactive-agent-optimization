<?php
// Temporary WooCommerce CLI fixture. No modifications to any public renderer.
require_once __DIR__.'/patch.php';
require_once __DIR__.'/hooks.php';
offerwatch_patch_guard();
if (PHP_SAPI!=='cli' || !WP_HTTP_BLOCK_EXTERNAL || !DISABLE_WP_CRON || WP_DEBUG
    || get_current_user_id() || wp_get_environment_type()!=='local'
    || get_option('active_plugins')!==['woocommerce/woocommerce.php']) exit(1);

function pl_now() {
    return (int)floor(microtime(true)*1000);
}
function pl_item($n) {
    $sku='PL-'.$n;
    $product=wc_get_product(wc_get_product_id_by_sku($sku));
    if (!$product || $product->get_sku()!==$sku || !$product->is_type('simple')
        || !$product->is_visible() || !$product->is_in_stock()) exit(1);
    return $product;
}
function pl_edit($op,$first) {
    wp_set_current_user(get_user_by('login','local-operator')->ID);
    if (!current_user_can('manage_woocommerce')) exit(1);
    if ($op==='seed') {
        update_option('woocommerce_currency','KRW');
        update_option('woocommerce_price_num_decimals','0');
        update_option('woocommerce_currency_pos','right');
        update_option('woocommerce_price_thousand_sep',',');
        update_option('woocommerce_coming_soon','no');
    }
    $ids=match($op) {
        'seed'=>range(101,106),
        'publish'=>range(101,105),
        'reschedule'=>range(102,105),
        'correct'=>[104,105],
    };
    $rows=[];
    foreach ($ids as $n) {
        $sku='PL-'.$n;
        if ($op==='seed') {
            $p=new WC_Product_Simple();
            $p->set_sku($sku);
            $p->set_name($sku);
            $p->set_status('publish');
            $p->set_stock_status('instock');
            $p->set_regular_price('120000');
            $p->set_tax_status('none');
        } else $p=pl_item($n);
        $start=$first+(in_array($op,['reschedule','correct'],true)?12:0);
        if ($op==='publish'||$op==='correct') {
            $a=wp_date(DATE_ATOM,$start,wp_timezone());
            $b=wp_date(DATE_ATOM,$start+6,wp_timezone());
            $p->set_short_description($op==='correct' && $n===105?
                '할인 예고 취소. 현재 판매 조건을 확인하세요.':
                "할인 예정 $a 부터 $b 까지. 현재 판매 조건을 확인하세요.");
        } else {
            $cancel=$op==='reschedule' && ($n===102 || $n===105);
            $p->set_date_on_sale_from($cancel?null:$start);
            $p->set_date_on_sale_to($cancel?null:$start+6);
            $p->set_sale_price($cancel?'':(string)(95000-100*($n-101)));
            $p->set_price('120000');
        }
        $p->save();
        $rows[]=$sku;
    }
    return $rows;
}
function pl_tasks($op) {
    $jobs=[];
    foreach (['start','end'] as $edge) {
        $actions=as_get_scheduled_actions([
            'hook'=>"wc_product_{$edge}_scheduled_sale",
            'group'=>'woocommerce-sales','status'=>ActionScheduler_Store::STATUS_PENDING,
            'per_page'=>50,
        ],'ids');
        foreach ($actions as $id) {
            $action=ActionScheduler::store()->fetch_action($id);
            $pid=$action->get_args()['product_id'];
            $sku=wc_get_product($pid)->get_sku();
            if (!preg_match('/^PL-10[1-6]$/D',$sku)) exit(1);
            $due=$action->get_schedule()->get_date()->getTimestamp();
            if ($op==='run' && $due<=time()) {
                $begin=pl_now();
                ActionScheduler::runner()->process_action($id,'CLI trial');
                $jobs[]=[$sku,$edge,$due,$begin,pl_now(),ActionScheduler::store()->get_status($id)];
            } elseif ($op==='pending') $jobs[]=[$sku,$edge,$due];
        }
    }
    return $jobs;
}
function pl_guest() {
    global $product,$post;
    $rows=[];
    for ($n=101;$n<=106;$n++) {
        $product=pl_item($n);
        $pid=$product->get_id();
        $post=get_post($pid);
        $state=[(int)$product->get_price('edit'),(int)$product->get_sale_price('edit'),
            $product->is_on_sale(), $product->get_date_on_sale_from('edit')?->getTimestamp(),
            $product->get_date_on_sale_to('edit')?->getTimestamp(), $product->is_in_stock()];
        ob_start();
        woocommerce_template_single_price();
        $price_html=ob_get_clean();
        ob_start();
        woocommerce_template_single_excerpt();
        $summary_html=ob_get_clean();
        $builder=new WC_Structured_Data();
        $builder->generate_product_data($product);
        $schema=$builder->get_structured_data(['product']);
        $store=rest_do_request(new WP_REST_Request('GET','/wc/store/v1/products/'.$pid));
        $data=$store->get_data();
        if ($store->get_status()!==200 || get_current_user_id() || $data['sku']!==$product->get_sku()
            || $schema['sku']!==$data['sku']) exit(1);
        $rows[]=[$data['sku'],$state,$price_html,$summary_html,$schema,$data];
    }
    return $rows;
}
$start=pl_now();
$op=$input['op'];
$t=$op==='seed'?time()+12:$input['first'];
if (!is_int($t) || abs($t-time())>120) exit(1);
$body=match($op) {
    'seed','publish','reschedule','correct'=>pl_edit($op,$t),
    'read'=>pl_guest(),
    'run'=>pl_tasks('run'),
};
ow_reply(['op'=>$op,'first'=>$t,'start'=>$start,'end'=>pl_now(),'body'=>$body,
    'pending'=>pl_tasks('pending'),'orders'=>count(wc_get_orders(['limit'=>1,'return'=>'ids']))]);
