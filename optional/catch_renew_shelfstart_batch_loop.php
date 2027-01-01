<?php
// Isolated comparison. Re-run the unmodified Clerk observation for each SKU in one CLI.
if (PHP_SAPI!=='cli' || !defined('WP_CLI') || WP_CLI!==true || !defined('ABSPATH')) exit(1);
try {
    $lines=file($args[0],FILE_IGNORE_NEW_LINES);
    if(array_shift($lines)!=='shop,sku,zone,id')throw new RuntimeException();
    $rev=(int)$args[1];
    $output=["shop,sku,zone,revision,observed_ms,unit_krw,shipping_krw,available,until_ms"];
    foreach($lines as $i=>$line) {
        [$shop,$sku,$zone,$id]=explode(',',$line);
        if ((string)wc_get_product_id_by_sku($sku)!==$id)throw new RuntimeException();
        $args=[$shop,$sku,$zone];
        if(!$i){
            ob_start();
            require '/lab/tools/offerwatch_renew_clerk.php';
            $row=json_decode(trim(ob_get_clean()),true,16,JSON_THROW_ON_ERROR);
        }else $row=ow_clerk_read($args);
        array_splice($row,3,0,[$rev]);
        $output[]=implode(',',$row);
    }
    echo implode("\n",$output)."\n";
} catch (Throwable $error) {
    WP_CLI::error('Loop: hold');
}
