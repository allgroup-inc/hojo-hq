"""障がいのページ(life/shogai/)のまとまりと「障害者手帳が必要です」の表示。

2026-12-19: 対象の文に「手帳」の語があるだけで「手帳が必要です」と添えていたため、
手帳がなくても使える制度(補装具=難病でも可/障害者控除=申請中でも可/NHK受信料の免除=公的扶助の世帯も可)
にまで付いていた。人が確かめて名指しした制度だけに付ける。
"""
import json
import os
import sys

BASE = os.path.join(os.path.dirname(__file__), "..")
sys.path.insert(0, os.path.join(BASE, "scripts"))

import generate_life_pages as glp  # noqa: E402


def _items():
    with open(os.path.join(BASE, "data", "fukugiiro", "seido.json"), encoding="utf-8") as f:
        d = json.load(f)
    return {it["id"]: it for it in (d["items"] if isinstance(d, dict) else d)}


def test_techo_tag_only_where_required():
    items = _items()
    # 手帳が条件の制度には付く
    assert glp.needs_techo(items["fk-kuni-yuryodoro-shogai-waribiki"])
    # 手帳以外の道がある制度には付けない(負例。語があるだけで付けていたのが今回の誤り)
    for i in ("fk-kuni-hosougu", "fk-kuni-shogaisha-kojo", "fk-kuni-nhk-menjo"):
        assert "手帳" in items[i]["target_household"], i  # 文に「手帳」はある
        assert not glp.needs_techo(items[i]), i


def test_techo_required_ids_exist():
    items = _items()
    for i in glp.TECHO_REQUIRED:
        assert i in items, f"{i} が制度データに無い(名指しの表が古い)"


def test_display_order_differs_from_matching_order():
    items = _items()
    cards = [it for it in items.values()
             if "障がい" in (it.get("life_events") or []) and it.get("area") in ("全国", "沖縄県")]
    groups = glp.shogai_groups(cards)
    labels = [g[0] for g in groups]
    shown = [l for l in glp.SHOGAI_DISPLAY_ORDER if l in labels]
    assert labels[:len(shown)] == shown
    # 振り分けは今までどおり: 扶養共済は「将来への備え」(年金のまとまりに入らない)
    future = dict((g[0], g[2]) for g in groups).get("将来への備え", [])
    assert any("共済" in it["name"] for it in future)
    assert labels[-1] in ("将来への備え", "そのほかの支援")
