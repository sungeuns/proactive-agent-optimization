<?php
// Exercise only the actual plugin's stack update, without WordPress or a network.
if (PHP_SAPI !== 'cli' || defined('ABSPATH')) exit(1);
define('ABSPATH', __DIR__);
function add_action($hook, $handler, $priority=10) {}
require dirname(__DIR__).'/woocommerce/offerwatch-ledger/offerwatch-ledger.php';

function verify_summary($prices, $step) {
    $book = ['since'=>1,'closed'=>[]];
    $full = [];
    foreach ($prices as $i=>$price) {
        $at = 4 + intdiv($i,$step)*4;
        $full[$at] = min($price, $full[$at] ?? PHP_INT_MAX);
        $book['live'] = ['at'=>$at,'low'=>$price];
        \OfferWatch\Ledger\close_episode($book);
    }
    $expected = [];
    foreach ($full as $stamp=>$price) {
        foreach ($full as $later=>$low) {
            if ($later>$stamp && $low<=$price) continue 2;
        }
        $expected[] = [$stamp,$price];
    }
    if (count($book['closed'])>64 || $book['closed']!==array_slice($expected,-64)
        || $book['live']!==null || $book['since']!==($expected[count($expected)-65][0] ?? 1)) exit(2);
}

$checked=0;
foreach ([1,2] as $step) {
    for ($length=1; $length<=8; $length++) {
        for ($i=0; $i<3**$length; $i++) {
            $digits=str_pad(base_convert((string)$i,10,3),$length,'0',STR_PAD_LEFT);
            verify_summary(array_map(static fn($x)=>97500+(int)$x,str_split($digits)),$step);
            $checked++;
        }
    }
}
foreach ([63,64,65,128,256] as $n) {
    verify_summary(range(1,$n),1);
    verify_summary(range($n,1),1);
    verify_summary(array_fill(0,$n,97500),1);
    $checked+=3;
}
echo $checked." sequences passed\n";
