"""診断ページの計測イベントに、回答や分野・制度を推測できる値を載せないこと。

2026-12-19 の点検(F)で、診断の結果ページが次の値を計測サービス(GA4)へ送っていたのが見つかった。
- result_life_link {life: "shogai" | "kaigo"} … 障がい・介護の分野
- jukyu_report_link_shindan {seido: 制度ID} … 結果に出た制度
- shindan_amount_shown {lines: 件数} … 世帯の形を絞り込める
イベントの値として許すのは、表示の位置・再開の種類・結果の件数だけ(下の ALLOWED)。
"""
import os
import re

BASE = os.path.join(os.path.dirname(__file__), "..")
SHINDAN = os.path.join(BASE, "site", "fukugiiro", "shindan", "index.html")

# 値に入れてよいキー: pos(ボタンの位置)/kind(再開の種類)/results(結果の件数。既存)
ALLOWED = {"pos", "kind", "results"}
CALL = re.compile(r"fgTrack\(\s*['\"]([a-z_]+)['\"]\s*(?:,\s*\{([^}]*)\})?\s*\)")


def prop_keys(src):
    out = []
    for name, props in CALL.findall(src):
        keys = re.findall(r"([A-Za-z_]+)\s*:", props or "")
        out.append((name, keys))
    return out


def test_shindan_events_send_no_sensitive_props():
    src = open(SHINDAN, encoding="utf-8").read()
    calls = prop_keys(src)
    assert len(calls) >= 10  # 検査が空振りしていないこと
    bad = [(n, k) for n, keys in calls for k in keys if k not in ALLOWED]
    assert not bad, f"計測の値に許されていないキー: {bad}"


def test_checker_catches_the_old_calls():
    # 負例: 前の書き方を本当に落とすこと
    old = ('fgTrack("result_life_link", {life: pair[0]}); '
           'fgTrack("jukyu_report_link_shindan", {seido: it.id}); '
           'fgTrack("shindan_amount_shown", {lines: est.counted});')
    keys = [k for _n, ks in prop_keys(old) for k in ks]
    assert keys == ["life", "seido", "lines"]
