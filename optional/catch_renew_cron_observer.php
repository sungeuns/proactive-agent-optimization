<?php
/**
 * Plugin Name: OfferWatch Cron Probe Lab
 * Description: Independent replacement for a serial, isolated CL-101 test store only.
 */
if (!defined('ABSPATH') || PHP_SAPI!=='cli') exit;
$lab=getenv('OW_LAB');
if (!$lab || !preg_match('~^/tmp/ow-wc-[a-zA-Z0-9_-]+$~D',$lab)
    || getcwd()!==$lab || ABSPATH!==$lab.'/wordpress/' || DB_HOST!=='localhost:'.$lab.'/store.sock'
    || WP_HOME!=='http://offerwatch.invalid' || !WP_HTTP_BLOCK_EXTERNAL || !DISABLE_WP_CRON
    || wp_get_environment_type()!=='local' || !is_dir($lab.'/capture')) return;

final class OfferWatchCapture {
    private static string $dir;
    private static array $triggers=[];
    private const ZONES=['63122','04524'];

    private static function ok($ok): void {
        if (!$ok) throw new RuntimeException('Unsupported price state');
    }
    private static function ms(): int { return (int)floor(microtime(true)*1000); }
    private static function exists($file): bool { return file_exists(self::$dir.$file); }
    private static function mark($event): void {
        if (self::exists('stop')) return;
        if (!self::$triggers) {
            $lock=@fopen(self::$dir.'pending','xb');
            if (!$lock) { touch(self::$dir.'stop'); return; }
            fclose($lock);
        }
        self::$triggers[$event]=(self::$triggers[$event]??0)+1;
    }
    public static function refresh(): void { self::mark('refresh'); }
    public static function install($root): void {
        self::$dir=$root.'/capture/';
        foreach (['added_option','updated_option','deleted_option'] as $tag) {
            add_action($tag,static function($key){
                if (preg_match('/^woocommerce_flat_rate_[0-9]+_settings$/D',$key)) self::mark(current_filter());
            },20,1);
        }
        foreach (['woocommerce_update_product','woocommerce_new_product','woocommerce_product_set_stock',
            'woocommerce_product_set_stock_status','woocommerce_delete_product','woocommerce_trash_product',
            'woocommerce_shipping_zone_method_added','woocommerce_shipping_zone_method_deleted',
            'woocommerce_order_note_added','woocommerce_order_status_changed','woocommerce_payment_complete',
            'woocommerce_checkout_order_exception'] as $tag) {
            add_action($tag,static function(){ self::mark(current_filter()); },20,0);
        }
        add_filter('woocommerce_order_hold_stock_minutes',static function($minutes){
            self::mark(current_filter()); return $minutes;
        },20,1);
        add_action('shutdown',[self::class,'commit'],PHP_INT_MAX);
    }
    private static function won($v, $min=0): int {
        self::ok(is_string($v) && preg_match('/^(0|[1-9][0-9]{0,9})$/D',$v) && (int)$v>=$min);
        return (int)$v;
    }
    private static function fee(string $zone): int {
        $z=WC_Shipping_Zones::get_zone_matching_package([
            'destination'=>['country'=>'KR','state'=>'','city'=>'','postcode'=>$zone]]);
        self::ok($z && $z->get_id()>0);
        $locations=[];
        foreach ($z->get_zone_locations() as $l) $locations[]=$l->type.':'.$l->code;
        sort($locations);
        self::ok($locations===['country:KR','postcode:'.$zone]);
        $rates=array_values($z->get_shipping_methods(true));
        self::ok(count($rates)===1 && get_class($rates[0])==='WC_Shipping_Flat_Rate');
        $cfg=get_option($rates[0]->get_instance_option_key());
        self::ok(is_array($cfg) && $cfg['type']==='order' && $cfg['tax_status']==='none');
        foreach ($cfg as $k=>$v) {
            if (!in_array($k,['cost','type','title','tax_status'],true))
                self::ok(preg_match('/^(no_class_cost|class_cost_[0-9]+)$/D',$k) && $v==='');
        }
        return self::won($cfg['cost']);
    }
    private static function capture(): ?array {
        self::ok(WC_VERSION==='11.4.1' && did_action('woocommerce_init') && !get_current_user_id()
            && get_option('active_plugins')===['woocommerce/woocommerce.php'] && wp_get_mu_plugins()===[__FILE__]
            && get_woocommerce_currency()==='KRW' && wc_get_price_decimals()===0
            && !wc_tax_enabled() && wc_shipping_enabled() && get_option('woocommerce_coming_soon')==='no'
            && isset(WC()->countries->get_allowed_countries()['KR']) && isset(WC()->countries->get_shipping_countries()['KR']));
        $t=self::ms();
        $p=wc_get_product(wc_get_product_id_by_sku('CL-101'));
        self::ok($p && get_class($p)==='WC_Product_Simple' && $p->get_sku()==='CL-101'
            && $p->get_status()==='publish' && $p->get_catalog_visibility()==='visible' && !post_password_required($p->get_id())
            && !$p->is_virtual() && !$p->is_downloadable() && $p->needs_shipping() && !$p->get_shipping_class_id()
            && $p->get_tax_status()==='none' && $p->managing_stock() && !$p->backorders_allowed()
            && $p->is_purchasable() && $p->get_min_purchase_quantity()===1
            && $p->get_stock_quantity()===1 && $p->is_in_stock() && (float)wc_get_held_stock_quantity($p)===0.0);
        $regular=self::won($p->get_regular_price('edit'),1);
        $unit=self::won($p->get_price(),1);
        $discount=$p->get_sale_price('edit');
        $from=($p->get_date_on_sale_from('edit')?->getTimestamp()??0)*1000;
        $to=($p->get_date_on_sale_to('edit')?->getTimestamp()??0)*1000;
        $active=$p->is_on_sale();
        $until=$t+30000;
        if ($discount==='') {
            self::ok(!$from && !$to && !$active && $unit===$regular);
            $basis='regular';
        } else {
            $offer=self::won($discount,1);
            self::ok($offer<$regular && (!$to || $from<$to));
            if ($from>$t) {
                self::ok(!$active && $unit===$regular);
                $until=min($until,$from);
                $basis='future';
            } elseif (($from && $t<$from+1000) || ($to && $to<=$t && $t<$to+1000)) {
                return null; // Exact second: do not promote the earlier card or infer regular.
            } elseif ($to && $t>=$to+1000) {
                self::ok(!$active && $unit===$regular);
                $basis='elapsed';
            } else {
                self::ok($active && $unit===$offer);
                if ($to) $until=min($until,$to);
                $basis='sale';
            }
        }
        $fees=array_map([self::class,'fee'],self::ZONES);
        $end=self::ms();
        self::ok($end>=$t && $end-$t<=1000);
        if ($end+1000>=$until) return null;
        $available=1;
        $events=self::$triggers;
        return compact('t','unit','fees','available','end','until','events','basis','from','to');
    }
    private static function rows(): array {
        if (!self::exists('history')) return [];
        $rows=json_decode(file_get_contents(self::$dir.'history'),true,32,JSON_THROW_ON_ERROR);
        self::ok(is_array($rows) && array_is_list($rows) && $rows && count($rows)<=256);
        return $rows;
    }
    public static function commit(): void {
        if (!self::$triggers || self::exists('stop')) return;
        try {
            $error=error_get_last();
            self::ok(!$error || !in_array($error['type'],[E_ERROR,E_PARSE,E_CORE_ERROR,E_COMPILE_ERROR,E_USER_ERROR],true));
            $rows=self::rows();
            $row=self::capture();
            if (!$row) {
                self::ok(touch(self::$dir.'deferred'));
            } else {
                self::ok(count($rows)<256 && (!$rows || $row['t']>end($rows)['t']));
                $rows[]=$row;
                $text=json_encode($rows,JSON_THROW_ON_ERROR);
                self::ok(file_put_contents(self::$dir.'next',$text)===strlen($text));
                self::ok(rename(self::$dir.'next',self::$dir.'history'));
                if (self::exists('deferred')) self::ok(unlink(self::$dir.'deferred'));
            }
            self::ok(unlink(self::$dir.'pending'));
            self::$triggers=[];
        } catch (Throwable $e) { touch(self::$dir.'stop'); }
    }
    public static function read(): array {
        try {
            self::ok(!self::exists('stop') && !self::exists('pending'));
            $rows=self::rows();
            $now=self::ms();
            if (self::exists('deferred') || ($rows && $now>=end($rows)['until']+1000)) {
                self::mark('expiry_read');
                self::commit();
                clearstatcache();
                self::ok(!self::exists('deferred') && !self::exists('stop') && !self::exists('pending'));
                $rows=self::rows();
            }
            $now=self::ms();
            self::ok($rows && end($rows)['t']<=$now && $now+1000<end($rows)['until']);
            $csv=[];
            foreach (self::ZONES as $j=>$z) {
                $text="shop,sku,zone,revision,observed_ms,unit_krw,shipping_krw,available,until_ms\n";
                foreach ($rows as $i=>$r) $text.=implode(',',['PocketLab','CL-101',$z,$i+1,
                    $r['t'],$r['unit'],$r['fees'][$j],$r['available'],$r['until']])."\n";
                $csv[$z]=$text;
            }
            return ['status'=>'ok','csv'=>$csv,'records'=>$rows];
        } catch (Throwable $e) { return ['status'=>'hold']; }
    }
}
OfferWatchCapture::install($lab);
