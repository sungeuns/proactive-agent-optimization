<?php
// Included by this lab's two PHP roles in one disposable shop.
function lease_read(): array {
    $file=__DIR__.'/term.json';
    gate_assert(is_file($file));
    $state=json_decode(file_get_contents($file),true,8,JSON_THROW_ON_ERROR);
    gate_assert(is_int($state['version']) && is_int($state['term']) && is_int($state['until']));
    return $state;
}
function lease_write(int $version,int $term,int $until): void {
    $file=__DIR__.'/term.json';
    $data=json_encode(compact('version','term','until'),JSON_THROW_ON_ERROR);
    gate_assert(file_put_contents($file.'.new',$data)===strlen($data));
    gate_assert(rename($file.'.new',$file));
}
function lease_guard(int $version): array {
    $entered=gate_now();
    $state=lease_read();
    gate_assert($state['version']===$version);
    $until=$state['until'];
    gate_assert($until<=$entered+650);
    while (($remaining=$until-gate_now())>0) usleep($remaining*1000);
    $left=gate_now();
    return compact('entered','until','left');
}
function lease_grant(array $q): array {
    $s=lease_read();
    $term=$s['term'];
    if ($term && $s['version']===$q['version'] && $q['amount']===105000) {
        $until=$q['end']+$term;
        lease_write($q['version'],0,$until);
        $q['grant']=$until;
    } else $q['grant']=null;
    return $q;
}
