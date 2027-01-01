<?php
// Disposable loopback lab. Only the predeclared 20 saves are reachable.
$dir=getenv('OW_LAB');
$key=getenv('OW_LAB_KEY');
$path=$_SERVER['REQUEST_URI']??'';
$plan=[0,4,5,5,0,16,-9,6,4,9,2,14,0,19,1,1,5,-15,4,13];
if(PHP_SAPI!=='cli-server' || defined('ABSPATH') || !$key || !$dir || $dir!==__DIR__ ||
   !preg_match('~/tmp/ow-wc-[a-zA-Z0-9_\-]+$~D',$dir) ||
   !is_file("$dir/wordpress/wp-settings.php") || is_file("$dir/wordpress/wp-config.php") ||
   !getenv('OW_DB_PASS') || !getenv('OW_SALT') || $_SERVER['REMOTE_ADDR']!=='127.0.0.1' ||
   !hash_equals($key,$_SERVER['HTTP_X_OW_LAB']??'') ||
   !preg_match('~^/(save|join|quote|page|check)/(html|json)/([1-9]|1[0-9]|20)$~D',$path,$parts) ||
   $_SERVER['REQUEST_METHOD']!== (in_array($parts[1],['save','join'],true)?'POST':'GET') ||
   (int)($_SERVER['CONTENT_LENGTH']??0)!==0 || !empty($_COOKIE)){
    http_response_code(404);
    exit;
}
[, $task,$kind,$step]=$parts;
$step=(int)$step;
$rate=$plan[$step-1];
require __DIR__.'/boot.php';
const OC_SKUS=['OW-Q','OW-S'];
const OC_PATH='/wc/store/v1/cart';
function oc_need($ok){ if(!$ok)throw new RuntimeException('Unexpected lab response'); }
oc_need(get_current_user_id()===0 && did_action('wp_loaded') && !is_admin() &&
    WP_HTTP_BLOCK_EXTERNAL && DISABLE_WP_CRON && WDR_VERSION==='2.6.18' &&
    get_bloginfo('version')==='7.2' && WC_VERSION==='11.4.1' &&
    DB_HOST==='localhost:'.getenv('OW_LAB').'/store.sock');
$ids=array_map('wc_get_product_id_by_sku',OC_SKUS);
oc_need(min($ids)>0);
$cache=opcache_get_status(false);
header('Cache-Control: no-store');
header('X-OW-Instance: '.getmypid());
header('X-OW-Hits: '.($cache['opcache_statistics']['hits']??-1));
if($task==='save'||$task==='join'){
    $signal=[];
    require __DIR__.'/signal.php';
    add_action('offerwatch_quotepulse_dirty',static function($kind)use(&$signal){
        $signal[]=[$kind,hrtime(true)];
    });
    $form=new \Wdr\App\Helpers\RuleForm();
    $form->title='QuotePulse local';
    $form->enabled=$rate?1:0;
    $form->discount_type='wdr_bulk_discount';
    $form->edit_rule=(int)get_option('quotepulse_lab_id',0);
    $form->setFilter('products','in_list',[$ids[0]]);
    $form->setCumulativeOption('product');
    $qty=$rate<0?1:2;
    $form->setBulkRange($qty,$qty,abs($rate)?:10,'percentage','');
    $rule=new \Wdr\App\Helpers\Rule();
    $id=$rule->save($form->getForm());
    oc_need(is_numeric($id)&&(int)$id>0 && count($signal)===1 && $signal[0][0]==='rule');
    update_option('quotepulse_lab_id',(int)$id,false);
    header('X-OW-Start: '.$signal[0][1]);
    if($task==='save'){echo 'ok';return;}
    // The synthetic guest has no prior cart. Do not share real admin sessions.
    oc_need(is_array(\Wdr\App\Models\DBTable::getRules(null,null,null,false)));
    \Wdr\App\Controllers\ManageDiscount::$available_rules=[];
    new \Wdr\App\Controllers\ManageDiscount();
}
if(!WC()->cart)wc_load_cart();
$products=array_map('wc_get_product',$ids);
$units=array_map(static fn($p)=>(int)$p->get_price(),$products);
if($task==='page'){
    $html=array_map(static fn($p)=>$p->get_price_html(),$products);
    global $product;
    $product=$products[0];
    ob_start();do_action('woocommerce_before_add_to_cart_form');$surface=ob_get_clean();
    $surface=trim(preg_replace('/\s+/u',' ',wp_strip_all_tags($surface)));
    header('Content-Type: text/html; charset=utf-8');
    echo '<main><div>'.$html[0].'</div><div>'.$html[1].'</div><p>'.$surface.'</p></main>';
    return;
}
require __DIR__.'/cart.php';
$order=[[0,2],[1,1]];
if((getenv('OW_REVERSE')==='yes')!==($task==='check'))$order=array_reverse($order);
$cart=oc_cart($ids,$order);
header('Content-Type: application/json');
if($task==='check'){echo json_encode($cart,JSON_THROW_ON_ERROR);return;}
$at=(int)floor(microtime(true)*1000);
$lines=[['A',2,$cart['lines'][0][2]],['B',1,$cart['lines'][1][2]]];
$day=gmdate('Y-m-d',intdiv($at,1000));
$end=$at+60000;
$terms='guest-KRW-no-coupon-no-tax-no-shipping-v1';
$total=$cart['total'];
if($kind==='json'){
    echo json_encode(['series'=>'Lab1','terms'=>$terms,'rev'=>$step,'at'=>$at,'until'=>$end,
        'quote'=>['day'=>$day,'shop'=>'Lab','skus'=>['A','B'],'price_minor'=>$units,
        'lines'=>$lines,'basket_minor'=>$total]],JSON_THROW_ON_ERROR);
    return;
}
header('Content-Type: text/html; charset=utf-8');
echo '<article><h1>Lab</h1><p>Lab1 / '.$terms.'</p><p>'.$day.' / revision '.$step.'</p>'.
    '<p>From '.$at.' until '.$end.'</p><table><tr><th>SKU</th><th>Count</th><th>Unit</th><th>Amount</th></tr>';
foreach($lines as $i=>[$code,$qty,$amount]){
    echo "<tr><td>$code</td><td>$qty</td><td>$units[$i]</td><td>$amount</td></tr>";
}
echo "</table><p>Total $total KRW</p></article>";
