<?php
// Loaded in the disposable CLI fixture only, after its isolation checks.
function sb_returned(int $at, string $state): void {
    global $sb_pipe;
    if (!isset($sb_pipe)) return; // Setup and cleanup also release stock.
    $line=json_encode(['at'=>intdiv($at,1000),'state'=>$state],JSON_THROW_ON_ERROR)."\n";
    shelf_need(fwrite($sb_pipe,$line)===strlen($line) && fflush($sb_pipe));
    fclose($sb_pipe);
    unset($GLOBALS['sb_pipe']);
}

if ($input['op']==='cb_write' && in_array($input['command'],['silentHold','silentRelease'],true)) {
    $GLOBALS['sb_pipe']=fopen(__DIR__.'/stock.fifo','wb');
    shelf_need(is_resource($GLOBALS['sb_pipe']));
}
if ($input['op']==='cb_worker' && $input['mode']==='held') {
    $queen=(int)get_option('shelf_ids')['OW-Q'];
    shelf_need($queen>0);
    cb_send(['ready'=>'held']);
    while (($command=fgets(STDIN,32))!==false) {
        if ($command==="close\n") {
            cb_send(['closed'=>'held']);
            exit(0);
        }
        shelf_need($command==="read\n");
        cb_send(qb_measure(static function() use ($queen) {
            global $wpdb;
            $sql=$wpdb->prepare("SELECT COALESCE(SUM(stock_quantity),0)
                FROM {$wpdb->wc_reserved_stock} WHERE product_id=%d AND expires>NOW()", $queen);
            $units=$wpdb->get_var($sql);
            shelf_need(is_numeric($units) && in_array((float)$units,[0.0,1.0],true));
            return (float)$units===1.0;
        }));
    }
    exit(1);
}
