<?php
/**
 * Plugin Name: OfferWatch Capture Lab
 * Description: Offline CLI fixture only. Record one public KR product and two flat rates per changed request.
 */
if (!defined('ABSPATH')) exit;
$ow_lab = getenv('OW_LAB');
if (PHP_SAPI !== 'cli' || !$ow_lab || $ow_lab !== getcwd()
    || !preg_match('~^/tmp/ow-wc-[a-zA-Z0-9_-]+$~D', $ow_lab)
    || ABSPATH !== $ow_lab.'/wordpress/' || DB_HOST !== 'localhost:'.$ow_lab.'/store.sock'
    || WP_HOME !== 'http://offerwatch.invalid' || wp_get_environment_type() !== 'local'
    || !WP_HTTP_BLOCK_EXTERNAL || !DISABLE_WP_CRON || !is_dir($ow_lab.'/capture')) return;

final class OfferWatchCapture {
    private const AREAS = ['63122','04524'];
    private const HEADER = "shop,sku,zone,revision,observed_ms,unit_krw,shipping_krw,available,until_ms\n";
    private static array $events = [];
    private static int $first = 0;
    private static string $root;

    public static function start(string $dir): void {
        self::$root = $dir;
        foreach (['added_option', 'updated_option', 'deleted_option'] as $tag)
            add_action($tag, [self::class,'rate'], 20, 1);
        foreach (['woocommerce_update_product','woocommerce_new_product','woocommerce_product_set_stock',
            'woocommerce_product_set_stock_status','woocommerce_delete_product','woocommerce_trash_product',
            'woocommerce_shipping_zone_method_added','woocommerce_shipping_zone_method_deleted',
            'woocommerce_order_note_added','woocommerce_order_status_changed','woocommerce_payment_complete',
            'woocommerce_checkout_order_exception'] as $tag)
            add_action($tag, [self::class,'dirty'], 20, 0);
        add_filter('woocommerce_order_hold_stock_minutes',[self::class,'hold'],20,1);
        add_action('shutdown',[self::class,'finish'],PHP_INT_MAX);
    }

    private static function need($ok): void {
        if (!$ok) throw new RuntimeException('Capture unavailable');
    }
    private static function file(string $name): string { return self::$root.'/'.$name; }
    private static function now(): int { return (int)floor(microtime(true)*1000); }
    private static function stop(): void { touch(self::file('stop')); }

    // A marker survives a missing shutdown callback. A second writer is unsupported.
    private static function mark(string $tag): void {
        if (!self::$events) {
            self::$first = self::now();
            $file = @fopen(self::file('pending'), 'xb');
            if (!$file) {
                self::stop();
                return;
            }
            fclose($file);
        }
        self::$events[$tag] = (self::$events[$tag] ?? 0) + 1;
    }
    public static function rate($name): void {
        if (preg_match('/^woocommerce_flat_rate_[0-9]+_settings$/D',$name))
            self::mark(current_filter());
    }
    public static function dirty(): void { self::mark(current_filter()); }
    public static function hold($minutes) {
        self::mark(current_filter());
        return $minutes;
    }
    public static function refresh(): void { self::mark('refresh'); }
    private static function won($value, int $min=0): int {
        self::need(is_string($value) && preg_match('/^(0|[1-9][0-9]{0,9})$/D',$value) && (int)$value >= $min);
        return (int)$value;
    }

    private static function fee(string $area): int {
        $z = WC_Shipping_Zones::get_zone_matching_package([
            'destination'=>['country'=>'KR','state'=>'','city'=>'','postcode'=>$area],
        ]);
        self::need($z && $z->get_id()>0);
        $locations=[];
        foreach ($z->get_zone_locations() as $loc) $locations[]=$loc->type.':'.$loc->code;
        sort($locations);
        self::need($locations===['country:KR','postcode:'.$area]);
        $methods=array_values($z->get_shipping_methods(true));
        self::need(count($methods)===1 && get_class($methods[0])==='WC_Shipping_Flat_Rate');
        $cfg=get_option($methods[0]->get_instance_option_key());
        self::need(is_array($cfg) && ($cfg['tax_status']??null)==='none' && ($cfg['type']??null)==='order');
        foreach ($cfg as $k=>$v) {
            if (in_array($k,['cost','title','type','tax_status'],true)) continue;
            self::need(($k==='no_class_cost' || preg_match('/^class_cost_[0-9]+$/D',$k)) && $v==='');
        }
        return self::won($cfg['cost']??null);
    }

    private static function snapshot(): array {
        self::need(did_action('woocommerce_init') && WC_VERSION==='11.4.1' && !get_current_user_id()
            && get_option('active_plugins')===['woocommerce/woocommerce.php']
            && wp_get_mu_plugins()===[__FILE__] && get_woocommerce_currency()==='KRW'
            && wc_get_price_decimals()===0 && !wc_tax_enabled() && wc_shipping_enabled()
            && get_option('woocommerce_coming_soon')==='no'
            && isset(WC()->countries->get_shipping_countries()['KR'])
            && isset(WC()->countries->get_allowed_countries()['KR']));
        $t=self::now();
        $p=wc_get_product(wc_get_product_id_by_sku('CL-101'));
        self::need($p && get_class($p)==='WC_Product_Simple' && $p->get_sku()==='CL-101'
            && $p->get_status()==='publish' && $p->get_catalog_visibility()==='visible'
            && !post_password_required($p->get_id()) && !$p->is_virtual() && !$p->is_downloadable()
            && $p->needs_shipping() && !$p->get_shipping_class_id() && $p->get_tax_status()==='none'
            && $p->managing_stock() && !$p->backorders_allowed() && $p->is_purchasable()
            && $p->get_min_purchase_quantity()===1);
        $unit=self::won($p->get_price(),1);
        $regular=self::won($p->get_regular_price(),1);
        $until=$t+30000;
        if ($p->get_sale_price()!=='') {
            self::need($p->is_on_sale() && $unit===self::won($p->get_sale_price(),1) && $unit<$regular);
            if ($p->get_date_on_sale_to()) $until=min($until,$p->get_date_on_sale_to()->getTimestamp()*1000);
        } else self::need($unit===$regular);
        $fees=array_map([self::class,'fee'],self::AREAS);
        $q=$p->get_stock_quantity();
        $held=wc_get_held_stock_quantity($p);
        self::need(is_int($q) && $q>=0 && is_numeric($held) && $held>=0 && (float)$held===(float)(int)$held);
        $available=(int)($p->is_in_stock() && $q>$held);
        $recheck=($held>0);
        $end=self::now();
        self::need($t<=$end && $end-$t<=1000 && $end+1000<$until);
        return compact('t','unit','fees','available','until','recheck','end');
    }

    private static function records(): array {
        $file=self::file('history');
        if (!is_file($file)) return [];
        $rows=json_decode(file_get_contents($file),true,16,JSON_THROW_ON_ERROR);
        self::need(is_array($rows) && array_is_list($rows) && count($rows)>0 && count($rows)<=256);
        return $rows;
    }

    public static function finish(): void {
        global $wpdb;
        $start=hrtime(true);
        $calls=$wpdb->num_queries;
        try {
            if (is_file(self::file('stop'))) return;
            $err=error_get_last();
            self::need(!$err || !in_array($err['type'], [E_ERROR,E_PARSE,E_CORE_ERROR,E_COMPILE_ERROR,E_USER_ERROR],true));
            if (!self::$events && is_file(self::file('pending'))) return;
            $rows=self::records();
            $last=$rows ? end($rows) : null;
            // Woo's direct release only deletes the reservation row. During a
            // known hold we must re-read the product even on an unmarked request.
            if (!self::$events && !($last['recheck']??false)) return;
            $row=self::snapshot();
            if (!self::$events) {
                if ($row['recheck']===$last['recheck'] && $row['available']===$last['available']
                    && $row['unit']===$last['unit'] && $row['fees']===$last['fees']) return;
                self::mark('recheck');
            }
            self::need(count($rows)<256 && (!$last || $row['t']>$last['t']) && !is_file(self::file('stop')));
            $row['events']=self::$events;
            $row['first']=self::$first;
            $row['queries']=$wpdb->num_queries-$calls;
            $row['read_us']=(int)((hrtime(true)-$start)/1000);
            $rows[]=$row;
            $bytes=json_encode($rows,JSON_THROW_ON_ERROR);
            $temp=self::file('next');
            self::need(file_put_contents($temp,$bytes)===strlen($bytes));
            self::need(rename($temp,self::file('history')));
            self::need(unlink(self::file('pending')));
        } catch (Throwable $e) {
            self::stop();
        }
    }

    public static function read(): array {
        try {
            self::need(!is_file(self::file('stop')) && !is_file(self::file('pending')));
            $records=self::records();
            self::need($records);
            $last=end($records);
            $now=self::now();
            self::need($last['t']<=$now && $now+1000<$last['until']);
            $csv=[];
            foreach (self::AREAS as $k=>$z) {
                $csv[$z]=self::HEADER;
                foreach ($records as $i=>$r) {
                    $line=['PocketLab','CL-101',$z,$i+1,$r['t'],$r['unit'],$r['fees'][$k],$r['available'],$r['until']];
                    $csv[$z].=implode(',',$line)."\n";
                }
            }
            clearstatcache();
            self::need(!is_file(self::file('stop')) && !is_file(self::file('pending')));
            return ['status'=>'ok','csv'=>$csv,'records'=>$records];
        } catch (Throwable $e) {
            return ['status'=>'hold'];
        }
    }
}
OfferWatchCapture::start($ow_lab.'/capture');
