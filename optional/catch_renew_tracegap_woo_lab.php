<?php
// Only loaded after the isolated shelf harness has verified its environment.
shelf_need($role==='clerk' && WP_HOME==='http://offerwatch.invalid');
if ($input['op']==='trace') {
    require_once '/lab/tools/offerwatch_renew_tracegap_woo.php';
    $dir=$input['dir'];
    shelf_need(is_dir($dir) && str_starts_with($dir,'/tmp/'));
    $target=get_option('shelf_ids')['OW-C'];
    $draft=wc_get_order(get_option('shelf_drafts')['OW-C']);
    $rate=get_option('shelf_rates')[$input['zone']];
    $path=$dir.'/events';
    $phase=0;
    $observer=new OfferWatchTraceGap($target,$rate,static function(string $signal) use ($path,$target,$rate,&$phase) {
        global $wpdb;
        $begin=hrtime(true);
        $before=$wpdb->num_queries;
        $p=wc_get_product($target);
        shelf_need($p && $p->get_sku()==='OW-C' && $p->managing_stock() && !$p->backorders_allowed());
        $unit=(int)$p->get_price();
        $shipping=(int)get_option($rate)['cost'];
        $stock=(int)$p->get_stock_quantity();
        $held=(int)wc_get_held_stock_quantity($p);
        $in=$p->is_in_stock();
        $total=($in && $stock>$held) ? $unit+$shipping : null;
        $queries=$wpdb->num_queries-$before;
        $end=hrtime(true);
        $line=compact('phase','signal','begin','end','queries','unit','shipping','stock','in','held','total');
        return file_put_contents($path,json_encode($line,JSON_THROW_ON_ERROR)."\n",FILE_APPEND)!==false;
    });
    $actions=[];
    foreach($input['steps'] as $step) {
        $phase++;
        $a=hrtime(true);
        switch ($step) {
            case 'raise':
            case 'lower':
                $value=($step==='raise')?'96001':'96000';
                $p=wc_get_product($target);
                $p->set_sale_price($value);
                $p->set_price($value);
                $p->save();
                break;
            case 'zero':
            case 'refill':
                wc_update_product_stock($target,$step==='zero'?0:1,'set');
                break;
            case 'higher':
            case 'lowerRate':
                $cfg=get_option($rate);
                $cfg['cost']=$step==='higher'?'4001':'4000';
                shelf_need(update_option($rate,$cfg));
                WC_Cache_Helper::get_transient_version('shipping',true);
                break;
            case 'hold': wc_reserve_stock_for_order($draft); break;
            case 'release': wc_release_stock_for_order($draft); break;
            case 'checkout': do_action('woocommerce_checkout_order_created',$draft); break;
            case 'exception': do_action('woocommerce_checkout_order_exception',$draft); break;
            default: throw new RuntimeException('Unknown lab operation');
        }
        if (in_array($step,['hold','release'],true)) $observer->afterReservationChange();
        $b=hrtime(true);
        shelf_need(touch($dir.'/ready'.$phase));
        while (!is_file($dir.'/next'.$phase)) {
            shelf_need(hrtime(true)-$b<15000000000);
            usleep(1000);
        }
        $c=hrtime(true);
        $actions[]=compact('step','a','b','c');
    }
    shelf_need(!$observer->incomplete());
    ow_reply($actions);
}
