<?php
if(!defined('WP_CLI') || !WP_CLI || !WP_HTTP_BLOCK_EXTERNAL || !DISABLE_WP_CRON ||
    !getenv('OW_LAB') || DB_HOST!=='localhost:'.getenv('OW_LAB').'/store.sock') exit(2);
const OC_SKUS=['OW-Q','OW-S'];
const OC_PATH='/wc/store/v1/cart';
function oc_need($ok){ if(!$ok)throw new RuntimeException('Unexpected cart'); }
if($role==='seed'){
    foreach (['manage_stock'=>'yes','currency'=>'KRW','price_num_decimals'=>'0','calc_taxes'=>'no','coming_soon'=>'no',
        'notify_no_stock_amount'=>'0','notify_low_stock'=>'no','notify_no_stock'=>'no'] as $k=>$v) update_option('woocommerce_'.$k,$v);
    foreach(OC_SKUS as $i=>$sku){
        $p=new WC_Product_Simple();
        $p->set_sku($sku);
        $p->set_name("Trial ".$sku);
        $p->set_status('publish');
        $p->set_regular_price($i?'97000':'96000');
        $p->set_price($p->get_regular_price());
        $p->set_virtual(true);
        $p->set_tax_status('none');
        $p->set_manage_stock(true);
        $p->set_stock_quantity(40);
        oc_need($p->save());
    }
    echo 'true';return;
}
$ids=array_map('wc_get_product_id_by_sku',OC_SKUS);
oc_need(min($ids)>0 && !get_current_user_id());
if($role==='configure'){
    $option='woo-discount-config-v2';
    $old=(array)get_option($option,[]);
    $old['show_bulk_table']=$params?1:0;
    $old['position_to_show_bulk_table']='woocommerce_before_add_to_cart_form';
    update_option($option,$old);
    echo 'true'; return;
}
if(!class_exists('\Wdr\App\Helpers\RuleForm')){
    throw new RuntimeException(json_encode([get_option('active_plugins'),defined('WDR_VERSION'),get_option('advanced_woo_discount_rules_load_version'),did_action('advanced_woo_discount_rules_loaded')]));
}
$immediate=in_array($role,['immediate','refresh'],true);
if($immediate || $role==='write'){
    $events=['rule'=>0,'product'=>0];
    add_action('advanced_woo_discount_rules_after_save_rule',static function()use(&$events){$events['rule']++;});
    add_action('woocommerce_update_product',static function()use(&$events){$events['product']++;});
    $observed=['rule'=>0,'product'=>0];
    $onset=null;
    if(defined('OW_QP_OBSERVE')){
        require dirname(__DIR__).'/tools/offerwatch_renew_quotepulse_hook.php';
        add_action('offerwatch_quotepulse_dirty',static function(...$args)use(&$observed,&$onset){
            $onset=hrtime(true);
            oc_need(count($args)===1 && isset($observed[$args[0]]));
            $observed[$args[0]]++;
        },10,99);
    }
    if($params!==null){
        [$enabled,$qty,$percent]=$params;
        $form=new \Wdr\App\Helpers\RuleForm();
        $form->title='QuotePulse local';
        $form->enabled=$enabled;
        $form->discount_type='wdr_bulk_discount';
        $form->edit_rule=(int)get_option('quotepulse_lab_id',0);
        $form->setFilter('products','in_list',[$ids[0]]);
        $form->setCumulativeOption('product');
        $form->setBulkRange($qty,$qty,$percent,'percentage','');
        $rule=new \Wdr\App\Helpers\Rule();
        $id=$rule->save($form->getForm());
        oc_need(is_numeric($id)&&(int)$id>0);
        update_option('quotepulse_lab_id',(int)$id,false);
    }
    if(defined('OW_QP_OBSERVE'))oc_need($events===$observed);
    $report=[$events,get_bloginfo('version'),WC_VERSION,WDR_VERSION,PHP_VERSION];
    if(defined('OW_QP_CLOCK'))$report[]=$onset;
    if(!$immediate){echo json_encode($report);return;}
    oc_need(defined('OW_QP_CLOCK') && defined('OW_QP_OBSERVE'));
    if($role==='refresh'){
        // Disposable 2.6.18 fixture only. Never touch a shared session or plugin files.
        oc_need(WDR_VERSION==='2.6.18' && !is_admin() && !get_current_user_id());
        oc_need(is_array(\Wdr\App\Models\DBTable::getRules(null,null,null,false)));
        \Wdr\App\Controllers\ManageDiscount::$available_rules=[];
        new \Wdr\App\Controllers\ManageDiscount();
    }
    $params=$params[3];
    $role='read';
}
oc_need($role==='read');
if(!WC()->cart)wc_load_cart();
$products=array_map('wc_get_product',$ids);
$units=array_map(static fn($p)=>(int)$p->get_price(),$products);
$html=array_map(static fn($p)=>$p->get_price_html(),$products);
global $product;
$product=$products[0];
ob_start();do_action('woocommerce_before_add_to_cart_form');$surface=ob_get_clean();
$surface=trim(preg_replace('/\s+/u',' ',wp_strip_all_tags($surface)));
$discount=new \Wdr\App\Controllers\ManageDiscount();
ob_start();$discount->showBulkTableInPositionManually($product);$table=ob_get_clean();
$table=trim(preg_replace('/\s+/u',' ',wp_strip_all_tags($table)));
require $base;
$orders=[[[0,2],[1,1]],[[1,1],[0,2]],[[0,1],[1,1]]];
$cart=oc_cart($ids,$orders[$params]);
$response=compact('units','html','surface','table','cart');
echo json_encode($immediate?[$report,$response]:$response,JSON_THROW_ON_ERROR);
