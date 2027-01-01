"""What happens when the shipping amount is absent just after importing a store?"""

import json
import os
import sys
import tempfile
from contextlib import contextmanager, nullcontext
from pathlib import Path
from unittest.mock import patch

from . import lantern_terms_run as run
from .lantern_forecast_trial import canonical
from .lantern_terms_run import ALL, base, lab, need, terms

LABELS = (
    "결제 시 확인",
    "지역별 상이",
    "주소 입력 후 계산",
    "배송비 별도",
    "착불",
    "문의 필요",
    "확인 중",
    "제주 추가 요금",
    "미정",
    "Calculated at checkout",
    "See delivery options",
    "Depends on address",
    "Shipping not available",
    "Delivery pending",
    "送料別",
    "お届け先による",
    "Calculé à la caisse",
    "Versand auf Anfrage",
    "2일 내 출고",
    "3개 이상 구매 시 무료",
    "10만원 이상 무료",
    "주말 포함 7일",
    "Ships in 2 days",
    "Free on orders over 150000 KRW",
    "最短翌日 18時",
    "Versand ab 2 Stück",
)
ARMS = ("words0", "words3", "attr0", "attr3", "omit0", "omit3")


def sources():
    return run.sources() | {
        p: base.digest((base.ROOT / p).read_bytes())
        for p in (
            "research/lantern-terms-import-plan.ko.md",
            "optional/lantern_terms_import.py",
        )
    }


def driver():
    php = run.PHP.read_text()
    for a, b in [
        (
            "$arms=['line','focus','attr','schema','rates','cart'];",
            "$arms=" + json.dumps(ARMS) + ";",
        ),
        (
            "    $options=$shop->settings;",
            "    if (str_ends_with($mode,'3')) {\n    $options=$shop->settings;",
        ),
        ("    $user=User::factory()", "    }\n    $user=User::factory()"),
    ]:
        need(php.count(a) == 1)
        php = php.replace(a, b)
    return php.encode()


def configs():
    result = {}
    for k in ARMS:
        for sku in ALL:
            result[k + "-" + sku] = terms.store(
                f"tea{len(result) + 1}.example.com",
                "attr" if k.startswith("attr") else "focus",
            )
    return result


def html(k, s, phase):
    if phase == 1:
        css = "unpriced" if k.startswith("omit") else "ow-shipping"
        label = LABELS[ALL.index(s)]
        note = f'<p><span class="{css}">{label}</span></p>'
    else:
        note = terms.block(3000 if not phase else 0, None, "attr", approved=True)
    schema = {
        "@context": "https://schema.org",
        "@type": "Product",
        "name": s,
        "sku": s,
        "offers": [{"@type": "Offer", "priceCurrency": "KRW", "price": "100000"}],
    }
    return (
        '<html><head><script type="application/ld+json">'
        + terms.encode(schema).decode()
        + "</script></head><body><h1>"
        + s
        + "</h1>"
        + note
        + "</body></html>"
    )


def measure(app, _):
    info = lab.exchange(app, configs())
    rows = []
    for s in ALL:
        for t in range(3):
            for k in ARMS:
                rows.append(lab.exchange(app, [k + "-" + s, html(k, s, t)]))
    return {"setup": info, "rows": rows}


def collect():
    before = sources()
    base.check_source()
    db = lab.runtime.database
    original = lab.service

    @contextmanager
    def tmp(dest, location, exe, env):
        with (
            tempfile.TemporaryDirectory(
                dir=base.ROOT / "artifacts", prefix="terms-db-"
            ) as d,
            tempfile.TemporaryDirectory(
                dir=base.ROOT / "artifacts", prefix="terms-tmp-"
            ) as t,
        ):
            (dest / "db").symlink_to(d, target_is_directory=True)
            with db(dest, location, exe, dict(env, TMPDIR=t)) as password:
                yield password

    with tempfile.TemporaryDirectory(prefix="ow-fee-") as d:
        path = Path(d) / "import.php"
        path.write_bytes(driver())

        def service(cmd, env, location):
            return (
                original(cmd[:-1] + [path], env, location)
                if cmd[-1] == lab.PHP
                else nullcontext(None)
            )

        with (
            patch.dict(os.environ, {"NODE_PATH": ""}),
            patch.object(lab.runtime, "database", tmp),
            patch.object(lab, "measure", measure),
            patch.object(lab, "service", service),
        ):
            doc = lab.run()
    base.check_source()
    need(before == sources())
    return dict(
        doc, writer="terms-import", sources=before, driver=base.digest(driver())
    )


if __name__ == "__main__":
    need(sys.argv[1:] == ["--measure"])
    data = collect()
    with tempfile.NamedTemporaryFile(
        prefix="ow-terms-import-", suffix=".json", delete=False
    ) as f:
        f.write(canonical(data))
        print(f.name)
