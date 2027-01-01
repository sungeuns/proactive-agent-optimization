<?php
// Only loaded in the isolated local worker, after the original guard and DB reconnect.
use Automattic\WooCommerce\StoreApi\Schemas\V1\ProductSchema;

if (PHP_SAPI!=='cli' || !defined('WP_CLI') || !WP_CLI || get_current_user_id()
    || WP_HOME!=='http://offerwatch.invalid' || !WP_HTTP_BLOCK_EXTERNAL
    || DB_HOST!=='localhost:'.getenv('OW_LAB').'/store.sock'
    || !DISABLE_WP_CRON || wp_get_environment_type()!=='local'
    || time()>=OFFERWATCH_CHANGES['until']) exit(2);

function ow_notice_manager(): void {
    $manager=get_user_by('login','lead-manager');
    ow_l_check($manager && user_can($manager,'manage_woocommerce'));
    wp_set_current_user($manager->ID);
}
function ow_notice_seed(): array {
    ow_notice_manager();
    $base=time();
    $ids=[];
    foreach (range(101,200) as $n) {
        $sku="WX-$n";
        ow_l_check(!wc_get_product_id_by_sku($sku));
        $p=new WC_Product_Simple();
        $p->set_name("Notice $n");
        $p->set_sku($sku);
        $p->set_status('publish');
        $p->set_tax_status('none');
        $p->set_regular_price('120000');
        $price=(string)(95000-100*($n-101));
        $p->set_sale_price($price);
        $p->set_price($price);
        $p->set_date_on_sale_from($base-600-($n-101));
        $p->set_date_on_sale_to($base+900+($n-101));
        $ids[$sku]=$p->save();
        ow_l_check($ids[$sku]===ow_w_id($n));
    }
    return compact('base','ids');
}
function ow_notice_change(): array {
    ow_notice_manager();
    $at=time();
    foreach (range(104,112) as $n) {
        $id=ow_w_id($n);
        $p=wc_get_product($id);
        switch ($n) {
            case 104: $p->set_stock_status('outofstock'); break;
            case 105: $p->set_date_on_sale_from($at+300); $p->set_price('120000'); break;
            case 106:
                $p->set_date_on_sale_from(null);
                $p->set_date_on_sale_to(null);
                $p->set_sale_price('');
                $p->set_price('120000');
                break;
            case 107: $p->set_date_on_sale_to($at+120); break;
            case 108: $p->set_date_on_sale_to($at-5); $p->set_price('120000'); break;
            case 109: $p->set_catalog_visibility('hidden'); break;
            case 110: ow_l_check(wp_update_post(['ID'=>$id,'post_password'=>'local-only'])===$id); continue 2;
            case 111: $p->set_status('private'); break;
            case 112: $p->set_date_on_sale_to(null); break;
        }
        ow_l_check($p->save()===$id);
    }
    return compact('at');
}
function ow_notice_item(int $n): string {
    global $product;
    ow_l_check($n>=101 && $n<=200);
    $product=wc_get_product(ow_w_id($n));
    ow_l_check($product->get_sku()==="WX-$n" && $product->get_status()==='publish');
    $schema=new WC_Structured_Data();
    $schema->generate_product_data($product);
    ob_start();
    woocommerce_template_single_price();
    $html=ob_get_clean();
    $ld=$schema->get_structured_data(['product']);
    return $html.'<script type="application/ld+json">'.wc_esc_json(
        wp_json_encode($ld,JSON_HEX_TAG|JSON_HEX_AMP|JSON_UNESCAPED_SLASHES),true).'</script>';
}
function ow_notice_clock(): int {
    $u=getrusage();
    return 1000000*($u['ru_utime.tv_sec']+$u['ru_stime.tv_sec'])+$u['ru_utime.tv_usec']+$u['ru_stime.tv_usec'];
}
function ow_notice_run(string $op): array {
    if ($op==='build') return ow_notice_seed();
    if ($op==='change') return ow_notice_change();
    $lab=getenv('OW_LAB');
    if ($op==='refuse') {
        require $lab.'/notice.php';
        return [
            'none'=>OfferWatch_Notice::register([]),
            'id'=>OfferWatch_Notice::register([0=>'WX-101']),
            'duplicate'=>OfferWatch_Notice::register([ow_w_id(101)=>'WX-101',ow_w_id(102)=>'wx-101'])
        ];
    }
    $start=ow_l_now();
    $cpu=ow_notice_clock();
    $begin=hrtime(true);
    if (preg_match('/^item ([0-9]{3})$/D',$op,$m)) {
        $raw=ow_notice_item((int)$m[1]);
    } else {
        ow_l_check(in_array($op,['native','notice','peer','cookie','auth'],true));
        if ($op!=='native') {
            require $lab.'/notice.php';
            $approved=json_decode(file_get_contents($lab.'/approved.json'),true,8,JSON_THROW_ON_ERROR);
            ow_l_check(OfferWatch_Notice::register($approved));
            if ($op==='cookie') $_COOKIE['ow_probe']='local';
            if ($op==='auth') $_SERVER['HTTP_AUTHORIZATION']='local';
            if ($op==='peer') {
                woocommerce_store_api_register_endpoint_data([
                    'endpoint'=>ProductSchema::IDENTIFIER, 'namespace'=>'ow_public_example',
                    'data_callback'=>static fn()=>['label'=>'public'],
                    'schema_callback'=>static fn()=>['label'=>['readonly'=>true,'type'=>'string','context'=>['view']]],
                    'schema_type'=>ARRAY_A
                ]);
            }
        }
        $raw=ow_gap_list('catalog');
    }
    $elapsed_us=intdiv(hrtime(true)-$begin,1000);
    $cpu_us=ow_notice_clock()-$cpu;
    $stop=ow_l_now();
    $file=fopen($lab.'/view.json','xb');
    ow_l_check(!get_current_user_id() && $file && fwrite($file,$raw)===strlen($raw) && fclose($file));
    return compact('start','stop','elapsed_us','cpu_us');
}
