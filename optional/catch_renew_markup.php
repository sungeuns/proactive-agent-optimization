<?php
// Loaded only from the pinned WooCommerce CLI fixture in a temporary database.
require_once __DIR__.'/patch.php';
offerwatch_patch_guard();
if (!WP_HTTP_BLOCK_EXTERNAL || !DISABLE_WP_CRON || get_current_user_id()
    || wp_get_environment_type() !== 'local' || WC_VERSION !== '11.4.1') exit(1);
require_once __DIR__.'/saves.php';

const MARKUP_PROPERTY = 'https://offerwatch.invalid/last-regular';
function mu_now() {
    return (int)floor(1000*microtime(true));
}
function mu_product($sku) {
    $p=wc_get_product(wc_get_product_id_by_sku($sku));
    if (!$p || !$p->is_type('simple') || $p->get_sku()!==$sku || $p->get_status()!=='publish') exit(1);
    return $p;
}
function mu_write($op,$input) {
    wp_set_current_user(get_user_by('login','local-operator')->ID);
    if (!current_user_can('manage_woocommerce')) exit(1);
    if ($op==='seed') {
        update_option('woocommerce_currency','KRW');
        update_option('woocommerce_price_num_decimals','0');
        update_option('woocommerce_coming_soon','no');
        update_option('woocommerce_price_thousand_sep',',');
        update_option('woocommerce_currency_pos','right');
    }
    $saved=[];
    for ($n=101;$n<=108;$n++) {
        if ($op==='normal' && ($n<$input['first'] || $n>$input['first']+4)) continue;
        if ($op==='stockcheck' && $n>104) continue;
        $sku='WX-'.$n;
        if ($op==='seed') {
            $p=new WC_Product_Simple();
            $p->set_sku($sku);
            $p->set_name($sku);
            $p->set_status('publish');
            $p->set_regular_price('120000');
            $p->set_tax_status('none');
        } else $p=mu_product($sku);
        $sale=!in_array($op,['normal','stockcheck'],true);
        $from=$input['start'];
        $to=$input['anchor']+($n%2===1?300:600);
        if ($op==='negative' && $n===101) $from+=60;
        if ($op==='negative' && $n===102) $to=null;
        $unavailable=($op==='stockcheck' && $n===104) || ($op==='negative' && $n===103);
        $p->set_stock_status($unavailable?'outofstock':'instock');
        $p->set_date_on_sale_from($sale?$from:null);
        $p->set_date_on_sale_to($sale?$to:null);
        $p->set_sale_price($sale?'95000':'');
        $p->set_price($sale && $from<=time()?'95000':'120000');
        $p->save();
        $saved[]=$sku;
    }
    return $saved;
}

function mu_extension($p) {
    if (!$p->is_type('simple') || !$p->is_in_stock() || !$p->is_on_sale()
        || !$p->is_visible() || !$p->get_date_on_sale_from() || !$p->get_date_on_sale_to()
        || get_woocommerce_currency()!=='KRW' || wc_get_price_decimals()!==0
        || $p->get_price()!==$p->get_sale_price('edit')
        || $p->get_price()!==get_post_meta($p->get_id(),'_price',true)) return null;
    [$stamp,$price]=\OfferWatch\SaveTrial\proof($p);
    return $stamp>0 && $stamp<=mu_now() && $price>(int)$p->get_price() ? [$stamp,$price] : null;
}
function mu_offer($offer,$p) {
    $pair=mu_extension($p);
    if ($pair!==null && ($offer['@type']??'')==='Offer'
        && (string)$offer['price']===$p->get_price() && $offer['priceCurrency']==='KRW'
        && !empty($offer['validThrough'])) $offer[MARKUP_PROPERTY]=implode('/',$pair);
    return $offer;
}
function mu_price($html,$p) {
    $pair=mu_extension($p);
    if (!$pair) return $html;
    $end=wp_date(DATE_ATOM,$p->get_date_on_sale_to()->getTimestamp(),wp_timezone());
    return $html.sprintf(' <small data-observed-ms="%d" data-regular-krw="%d">정상가 %s원 확인 %s · 마감 <time datetime="%s">%s</time></small>',
        $pair[0],$pair[1],number_format($pair[1]),esc_html(wp_date(DATE_ATOM,(int)floor($pair[0]/1000),wp_timezone())),esc_attr($end),esc_html($end));
}
function mu_render($p) {
    $html=$p->get_price_html();
    $builder=new WC_Structured_Data();
    $builder->generate_product_data($p);
    $data=$builder->get_structured_data(['product']);
    if (count($data['offers'])!==1 || $data['sku']!==$p->get_sku()) exit(1);
    $offer=wp_json_encode($data['offers'][0],JSON_UNESCAPED_SLASHES|JSON_UNESCAPED_UNICODE);
    return [$html,$offer];
}
function mu_read() {
    global $product;
    $rows=[];
    for ($i=101;$i<=108;$i++) {
        $sku='WX-'.$i;
        $p=$product=mu_product($sku);
        if ($p->get_price('edit')!==get_post_meta($p->get_id(),'_price',true)) exit(1);
        $stored=[(int)$p->get_price('edit'),(int)$p->get_regular_price('edit'),(int)$p->get_sale_price('edit'),
            $p->is_on_sale(),$p->is_in_stock(),$p->get_date_on_sale_from('edit')?->getTimestamp(),
            $p->get_date_on_sale_to('edit')?->getTimestamp(),\OfferWatch\SaveTrial\proof($p)];
        $base=mu_render($p);
        add_filter('woocommerce_get_price_html','mu_price',20,2);
        add_filter('woocommerce_structured_data_product_offer','mu_offer',20,2);
        $extended=mu_render($p);
        remove_filter('woocommerce_get_price_html','mu_price',20);
        remove_filter('woocommerce_structured_data_product_offer','mu_offer',20);
        $rows[]=[$sku,$stored,$base,$extended];
    }
    return $rows;
}
$op=$input['op'];
if (!in_array($op,['seed','normal','again','stockcheck','negative','read'],true)) exit(1);
$start=mu_now();
$body=$op==='read'?mu_read():mu_write($op,$input);
ow_reply(['op'=>$op,'start'=>$start,'end'=>mu_now(),'body'=>$body,
    'orders'=>count(wc_get_orders(['limit'=>1,'return'=>'ids']))]);
