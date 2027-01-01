<?php
declare(strict_types=1);

// Deliberately offline. Emit aggregate model sizes, never product or customer data.
namespace OfferWatch\ChangePass;
if (PHP_SAPI !== 'cli') exit(1);
require_once __DIR__.'/publisher.php';

function block(): array {
    $raw = stream_get_contents(STDIN, 8388609);
    requireValue(is_string($raw) && strlen($raw) <= 8388608 && !str_contains($raw, "\0"));
    $lines = explode("\n", rtrim(str_replace("\r\n", "\n", $raw), "\n"));
    requireValue(count($lines) <= 65537);
    requireValue(array_shift($lines) === 'seq,at,sku,unit,shipping,fee,stock,held');
    $groups = [];
    $current = 0;
    foreach ($lines as $line) {
        $cells = explode(',', $line);
        requireValue(count($cells) === 8);
        foreach ($cells as $i=>$s) {
            if ($i === 2) continue;
            requireValue(preg_match('/^(0|[1-9][0-9]{0,14})$/D', $s) === 1 && (int)$s < 253402300799999);
            $cells[$i] = (int)$s;
        }
        [$seq,$at,$sku] = $cells;
        requireValue($seq > 0 && $at > 0 && $seq >= $current);
        if ($seq !== $current) {
            $current = $seq;
            $groups[$seq] = ['at'=>$at,'skus'=>[],'rows'=>[]];
        }
        requireValue($groups[$seq]['at'] === $at && count($groups[$seq]['skus']) < 64);
        $groups[$seq]['skus'][] = $sku;
        $groups[$seq]['rows'][] = array_slice($cells,3);
    }
    requireValue(count($groups) >= 2 && count($groups) <= 1024);
    return $groups;
}

function sizes(array $data): array {
    $text = json_encode($data, JSON_THROW_ON_ERROR | JSON_UNESCAPED_SLASHES);
    return ['json'=>strlen($text),'gzip'=>strlen(gzencode($text,6))];
}

try {
    $groups = block();
    $state = null;
    foreach ($groups as $seq=>$p) {
        if ($state === null) {
            $state = start('local-preview', $p['skus'], $seq, $p['at'], 253402300799999, $p['rows']);
            $initial = $p['rows'];
        } else {
            $state = advance($state,'local-preview',$p['skus'],$seq,$p['at'],$p['rows'],true);
        }
    }
    $changed = patchRows($state);
    $back = 0;
    foreach ($changed['changes'] as [$i,$row]) $back += (int)($initial[$i] === $row);
    $observed = count($changed['changes']);
    $complete = $state['signal']['complete'];
    $basis = ['head'=>$state['head'],'rows'=>$state['rows']];
    $bytes = ['head'=>sizes($state['head']),'bits'=>sizes($state['signal']),
        'patch'=>sizes($changed),'board'=>sizes($basis)];
    echo json_encode(['editions'=>count($groups),'products'=>count($initial),
        'consecutive'=>$complete,'observedChanges'=>$observed,'returned'=>$back,
        'verifyIfAllWatched'=>$complete?$observed:count($initial),'bytes'=>$bytes],
        JSON_PRETTY_PRINT | JSON_THROW_ON_ERROR),"\n";
} catch (\Throwable $e) {
    fwrite(STDERR,"CSV 행, 판 순서, 상품 배열과 숫자 범위를 확인하세요.\n");
    exit(2);
}
