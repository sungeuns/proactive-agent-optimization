"""Measure seller costs to recover sale boundaries in a cold PHP process."""

import json
import socket
import sys
import tempfile
from hashlib import sha256
from pathlib import Path
from unittest.mock import patch

from . import catch_renew_firstrelay_native_live as lab

ROOT, need, runtime = lab.ROOT, lab.need, lab.live.runtime
PLAN = ROOT / "research/catch-renew-firstrelay-native-meta-plan.ko.md"
RUNNER = lab.HERE / "catch_renew_firstrelay_native_meta_run.sh"
MODES = ["row", "cache", "dates"]
WIDTHS = [1, 10, 100, 205]
CODE = """
if ($op==='relay_retime') {
    $ids=get_option('ow_ib_ids');
    $base=time()+3600;
    foreach($ids as $index=>$id) {
        if ($index%7===0 || $index%11===0) {
            $p=wc_get_product($id);
            if ($index%7===0) {
                $p->set_date_on_sale_from($base+$index);
                $p->set_date_on_sale_to($base+600+$index);
            } else {
                $p->set_date_on_sale_to(null);
            }
            ib_ok($p->save()===$id);
        }
    }
    ow_reply([$base]);
}
if ($op==='relay_metadata') {
    $n=$input['width'];
    ib_ok(in_array($n,[1,10,100,205],true));
    $ids=array_slice(get_option('ow_ib_ids'),0,$n);
    $mode=$input['mode'];
    $values=array_fill_keys($ids,[0,0]);
    $base=$wpdb->num_queries;
    if ($mode==='dates') {
        $placeholders=implode(',',array_fill(0,$n,'%d'));
        $query="SELECT post_id,meta_key,meta_value FROM {$wpdb->postmeta} WHERE post_id IN ($placeholders) AND meta_key IN ('_sale_price_dates_from','_sale_price_dates_to')";
        $rows=$wpdb->get_results($wpdb->prepare($query,$ids));
        ib_ok(!$wpdb->last_error);
        $touched=count($rows);
        foreach($rows as $row) {
            $id=(int)$row->post_id;
            $f=$row->meta_key==='_sale_price_dates_from'?0:1;
            ib_ok(isset($values[$id]) && $values[$id][$f]===0);
            $values[$id][$f]=(int)$row->meta_value;
        }
    } else {
        ib_ok(in_array($mode,['row','cache'],true));
        if ($mode==='cache') update_meta_cache('post',$ids);
        foreach($ids as $id) $values[$id]=relay_dates($id);
        $touched=0;
        foreach($ids as $id) {
            $meta=wp_cache_get($id,'post_meta');
            ib_ok(is_array($meta));
            foreach($meta as $items) $touched+=count($items);
        }
    }
    $queries=$wpdb->num_queries-$base;
    $cached=0;
    foreach($ids as $id) if (is_array(wp_cache_get($id,'post_meta'))) $cached++;
    ow_reply(compact('mode','n','queries','cached','touched')+['dates'=>array_values($values)]);
}
"""


def pins():
    return lab.pins() | {
        str(p.relative_to(ROOT)): sha256(p.read_bytes()).hexdigest()
        for p in (Path(__file__), PLAN, RUNNER)
    }


def run(ask):
    version = ask("versions")
    seed = ask("firstinbox", op="relay_init")
    base = ask("firstinbox", op="relay_retime")[0]
    checks = [
        ask("firstinbox", op="relay_metadata", width=n, mode=k)
        for n in WIDTHS
        for k in MODES
    ]
    return {
        "version": version,
        "base": base,
        "end": seed["end"],
        "checks": checks,
        "orders": ask("firstinbox", op="end"),
    }


if __name__ == "__main__":
    need(socket.if_nameindex() == [(1, "lo")] and Path.cwd() == Path("/lab"))
    need(len(sys.argv) == 2 and sys.argv[1] in ("UTC", "Asia/Seoul"))
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        lab.setup(folder)
        helper = folder / "relay.php"
        helper.write_text(helper.read_text() + CODE)
        with (
            patch.object(runtime, "HERE", folder),
            runtime.store(sys.argv[1], bytecode=True) as ask,
        ):
            result = run(ask)
        print(json.dumps({"sources": pins(), "store": result}, separators=(",", ":")))
