"""Measure merchant publication of synthetic unfamiliar sentences, one Woo product."""

import argparse
import json
import tempfile
from collections import Counter
from contextlib import contextmanager
from datetime import datetime, timezone
from html.parser import HTMLParser
from pathlib import Path
from unittest.mock import patch

from tools import sale_card as card

from . import unseen_readers as r
from .unseen import locked_bytes, sources
from .unseen_hint import change
from .woo import runtime
from .woo.native_feed import digest

OUT = runtime.ROOT / "results/unseen-store.json"
ARMS = ("plain", "both", "cue")
PHASES = ("start", "cut")
FIELDS = {phase: r.values("tie", phase) for phase in PHASES}
ORIGINAL = card.render(FIELDS["start"])
# New temporary branch only. The existing store_return role's product allowlist stays unchanged.
ROLE = r"""
if ($role==='unseen_offer') {
    require __DIR__.'/store_return.php';
    $p=wc_get_product(wc_get_product_id_by_sku('LT-83'));
    if (!$p || !$p->is_type('simple') || $p->get_status()!=='publish' ||
        $p->get_sku()!=='LT-83' || $p->get_regular_price()!=='150000') exit(1);
    $id=$p->get_id();
    if ($input['op']==='setup') {
        update_option('woocommerce_coming_soon','no');
        ow_reply(['id'=>$id,'url'=>get_permalink($id),'identity'=>sr_select('manager')]);
    }
    if ($input['op']==='write') {
        $identity=sr_select('manager');
        if ($identity['unfiltered'] || !$identity['filter'] || !current_user_can('edit_post',$id)) exit(1);
        $raw=$input['html'];
        if (strlen($raw)>4096 || !str_contains($raw,'LT-83') || !str_starts_with($raw,'<p')
            || preg_match('/<(?!\/?(?:p|span|time)\b)/i',$raw)) exit(1);
        $start=match($input['phase']) {'start'=>true,'cut'=>false};
        $result=sr_write($p,[
            'description'=>$raw,'sale_price'=>$start?'105000':'95000',
            'date_on_sale_from_gmt'=>'2027-03-01T09:00:00',
            'date_on_sale_to_gmt'=>$start?'2027-03-02T11:00:10':'2027-03-02T12:00:00',
        ]);
        ow_reply(['id'=>$id]+$result);
    }
    if ($input['op']!=='read' || get_current_user_id()!==0) exit(1);
    $response=rest_do_request(new WP_REST_Request('GET','/wc/store/v1/products/'.$id));
    $row=json_decode(wp_json_encode($response->get_data()),true,64,JSON_THROW_ON_ERROR);
    if ($response->get_status()!==200 || $row['id']!==$id || $row['sku']!=='LT-83'
        || $row['prices']['currency_code']!=='KRW' || get_current_user_id()!==0) exit(1);
    ow_reply(['id'=>$id,'sku'=>$row['sku'],'html'=>$row['description'],
        'stored_same'=>get_post($id)->post_content===$row['description'],
        'price'=>$row['prices']['price'],'on_sale'=>$row['on_sale'],
        'stored_price'=>$p->get_sale_price('edit'),
        'from'=>$p->get_date_on_sale_from()->getTimestamp(),
        'until'=>$p->get_date_on_sale_to()->getTimestamp()]);
}
"""


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


@contextmanager
def shop():
    original = runtime.HERE
    entry = (original / "bootstrap.php").read_text()
    flag = "if ($role==='store_return')"
    require(entry.count(flag) == 1, "Unexpected lab entry point")
    php_path = str(original).replace("\\", "\\\\").replace("'", "\\'")
    code = entry.replace(flag, ROLE + flag).replace("__DIR__", "'" + php_path + "'")
    with tempfile.TemporaryDirectory(prefix="ow-cards-", dir="/tmp") as path:
        root = Path(path)
        (root / "bootstrap.php").write_text(code)
        with (
            patch.object(runtime, "HERE", root),
            runtime.store(zone="Asia/Seoul", bytecode=True) as ask,
        ):
            yield ask


class Visible(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.chunks = []

    def handle_data(self, text):
        self.chunks.append(text)


def sentence(markup):
    parser = Visible()
    parser.feed(markup)
    parser.close()
    return "".join(parser.chunks).strip()


def render(template, arm, phase):
    form = change(template, "both") if arm == "cue" else template
    return sources(form, FIELDS[phase])[arm == "both"]


def capture(ask, pid, markup, phase):
    write = ask("unseen_offer", op="write", html=markup, phase=phase)
    expected = FIELDS[phase]
    require(
        write
        == {
            "id": pid,
            "status": 200,
            "can_edit": True,
            "sale": expected["price"],
            "end_gmt": expected["validThrough"][:-1],
        },
        "Manager edit failed",
    )
    guest = ask("unseen_offer", op="read")
    require(
        guest["id"] == pid
        and guest["sku"] == r.SKU
        and guest["stored_price"] == expected["price"],
        "Not the published product",
    )
    for key, field in (("from", "validFrom"), ("until", "validThrough")):
        require(
            datetime.fromtimestamp(guest[key], timezone.utc).strftime(
                "%Y-%m-%dT%H:%M:%SZ"
            )
            == expected[field],
            "Schedule not saved",
        )
    return {k: guest[k] for k in ("html", "stored_same", "price", "on_sale")}


def measure(forms):
    with shop() as ask:
        pid = ask("seed", items=[{"sku": r.SKU, "price": 150000}])["ids"][r.SKU]
        setup = ask("unseen_offer", op="setup")
        require(setup["id"] == pid, "Wrong product")
        rows = {}
        for slug, template in forms.items():
            rows[slug] = {
                arm: {
                    phase: capture(ask, pid, render(template, arm, phase), phase)
                    for phase in PHASES
                }
                for arm in ARMS
            }
            print(slug, flush=True)
        return {
            "versions": ask("versions"),
            "setup": setup,
            "orders": ask("orders")["count"],
            "corpus": digest(json.dumps(forms, sort_keys=True, ensure_ascii=False)),
            "rows": rows,
        }


LOCK = "b04a2822e121aebd5ba33a8388befb3d6ca3c07a9401389af5c2e42f0b88f507"


def locked():
    source = Path(__file__).with_name("unseen_extra.py")
    require(
        digest(locked_bytes(source).decode("utf8")) == LOCK, "Unexpected corpus version"
    )
    from .unseen_extra import templates

    forms = dict(templates())
    require(len(forms) == 28, "Expected all templates")
    return forms


def recover(arm, first, cut):
    current = sentence(cut)
    if arm == "plain":
        pattern = r.attempt(r.plain_example, first, r.SKU)
        return r.attempt(pattern.read, current) if pattern else None
    result = r.attempt(card.reread, ORIGINAL, first, current)
    return result["public_offer"] if result else None


def score(report):
    forms = locked()
    require(
        report["orders"] == 0 and set(report["rows"]) == set(forms), "Partial capture"
    )
    require(
        report["corpus"]
        == digest(json.dumps(forms, sort_keys=True, ensure_ascii=False)),
        "Different corpus",
    )
    require(
        report["setup"]["identity"]
        == {"roles": ["shop_manager"], "unfiltered": False, "filter": True}
        and report["setup"]["id"] > 0,
        "Wrong shop manager",
    )
    counts = {}
    for arm in ARMS:
        total = Counter()
        failures = []
        for slug, template in forms.items():
            row = report["rows"][slug]
            require(
                set(row) == set(ARMS) and set(row[arm]) == set(PHASES),
                "Incomplete pair",
            )
            before = []
            after = []
            for phase in PHASES:
                data = row[arm][phase]
                authored = render(template, arm, phase)
                published = data["html"]
                require(
                    isinstance(published, str)
                    and len(published.encode()) <= 4096
                    and r.SKU in published
                    and FIELDS[phase]["validThrough"] in published,
                    "Wrong public product",
                )
                total["writes"] += 1
                plain_size = len(render(template, "plain", phase).encode())
                total["extra_input_bytes"] += len(authored.encode()) - plain_size
                total["extra_public_bytes"] += len(published.encode()) - plain_size
                total["literal"] += published == authored
                total["stored_matches_public"] += data["stored_same"]
                total["visible_matches"] += sentence(authored) == sentence(published)
                total["labels"] += (
                    'data-ow-card="1"' in published
                    and published.count("data-ow-field=") == 6
                )
                total["micro"] += (
                    "itemscope" in published and published.count("itemprop=") == 6
                )
                total["cue"] += "#<span>105000</span>" in published
                total["regular_price"] += (
                    data["price"] == "150000" and data["on_sale"] is False
                )
                before.append(authored)
                after.append(published)
            total["pairs"] += 1
            total["before"] += recover(arm, *before) == FIELDS["cut"]
            got = recover(arm, *after)
            total["after"] += got == FIELDS["cut"]
            total["abstain"] += got is None
            total["wrong"] += got is not None and got != FIELDS["cut"]
            if got != FIELDS["cut"]:
                failures.append(slug)
        counts[arm] = {"counts": dict(total), "not_recovered": failures}
    return counts


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--measure", action="store_true")
    args = parser.parse_args()
    data = measure(locked()) if args.measure else json.loads(OUT.read_bytes())
    totals = score(data)
    if args.measure:
        data.update(sha256=LOCK, summary=totals)
        OUT.write_text(
            json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf8"
        )
    else:
        require(
            totals == data["summary"] and data["sha256"] == LOCK,
            "Mismatching scored results",
        )
    print(json.dumps(totals))


if __name__ == "__main__":
    main()
