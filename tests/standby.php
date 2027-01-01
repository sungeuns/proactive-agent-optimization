<?php
declare(strict_types=1);
require dirname(__DIR__).'/tools/standby.php';

$checks = 0;
function confirm(bool $ok): void {
    global $checks;
    if (!$ok) throw new RuntimeException('Unexpected result for '.($checks + 1));
    $checks++;
}
foreach (['ok','changed','during','absent','invalid','deadline','late','rollback','nested','error','readError'] as $case) {
    $v = 'one';
    $time = 10;
    $reads = 0;
    $serve = offerwatch_standby(['A','B'], 'one', 40,
        static function () use (&$time) { return $time; },
        static function () use (&$v,$case) {
            if ($case === 'error') throw new LogicException('unavailable');
            return $v;
        },
        static function (string $sku) use (&$v, &$time, &$reads, &$serve, $case) {
            $reads++;
            if ($case === 'during') $v = 'two';
            if ($case === 'late') $time = 40;
            if ($case === 'rollback') $time--;
            if ($case === 'nested') confirm($serve('one','B') === null);
            if ($case === 'readError') throw new LogicException('unavailable');
            return ['sku'=>$sku];
        }
    );
    confirm($serve('two','A') === null && $serve('one','C') === null && !$reads);
    if ($case === 'changed') $v = 'two';
    if ($case === 'deadline') $time = 40;
    if ($case === 'absent') $v = null;
    if ($case === 'invalid') $time = '10';
    try {
        $result = $serve('one','A');
        confirm(!in_array($case,['error','readError'],true));
    } catch (LogicException $e) {
        confirm(in_array($case,['error','readError'],true));
        $result = null;
    }
    $ok = in_array($case,['ok','nested'],true);
    confirm($result === ($ok ? ['sku'=>'A'] : null));
    confirm($reads === (int)in_array($case,['ok','during','late','rollback','nested','readError'],true));
    $v = 'one';
    $time = 15;
    confirm($serve('one','A') === null);
    confirm($serve('one','B') === ($ok ? ['sku'=>'B'] : null));
}
foreach ([[[],'one',20],[['A','A'],'one',20],[['A'],'one',10],[['A'],'one',3011],
          [['A'],'',20],[['A B'],'one',20], [range('A','I'),'one',20], [[1],'one',20]] as [$items,$id,$until]) {
    try {
        offerwatch_standby($items,$id,$until,static fn()=>10,static fn()=>'one',static fn()=>[]);
        confirm(false);
    } catch (InvalidArgumentException $e) {
        confirm(true);
    }
}
echo $checks," checks passed\n";
