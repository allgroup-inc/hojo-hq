#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
もらいわすれ堂: 学び(教育)の制度が、どの学校段階のお子さん向けかを決める。

収集(fetch_fukugiiro.py)が seido.json の各制度に `school_stages` として書き、
診断(site/fukugiiro/shindan/logic.js)と「子どもの学び・進学」のページ(generate_life_pages.py)が同じ値を読む。
段階の名前は診断の「お子さんの年齢」の選択肢と同じ: 未就学 / 小学生 / 中学生 / 高校生 / 大学・専門。
議事: docs/議事_20261218_子どもの学びの入口と診断.md

決め方: 制度名と対象の文に出てくる言葉から決める。言葉で決められない・誤るものは OVERRIDES で名指しする。
どの段階にも当てはまらないときは空にする(診断は従来の判定に戻る。推測で段階を足さない)。
"""
import re
import sys

STAGES = ["未就学", "小学生", "中学生", "高校生", "大学・専門"]

# (段階, 制度名・対象の文に出てくる言葉)
_RULES = [
    (["未就学"], r"幼稚園|保育|未就学|入園|幼児"),
    (["小学生", "中学生"], r"小・中|小中|就学援助|給食|義務教育|児童生徒|学用品"),
    (["小学生"], r"小学"),
    (["中学生"], r"中学"),
    (["高校生"], r"高校|高等学校|高等専門|特別支援学校高等部"),
    (["大学・専門"], r"大学|専門学校|高等教育|短大|専修"),
]

# 言葉では決められない・誤るもの(2026-12-18 掲載文を読んで決めた)
OVERRIDES = {
    # 特別支援学校・学級(小学部〜高等部)
    "fk-kuni-tokushi-shorei": ["小学生", "中学生", "高校生"],
    # 対象の文に「中学校から」とあるが、対象は島外の高校へ進学した生徒の保護者
    "fk-yonaguni-rito-kokosei-hogosha": ["高校生"],
    # 対象の文の「就学援助」は条件(中3の3月時点で認定)。制度自体は高校入学時の端末購入の補助
    # (2026-12-18 教育39件の全件照合で検出。語だけでは小学生まで付いていた)
    "fk-yonabaru-gakushu-tanmatsu": ["中学生", "高校生"],
}


def school_stages(item):
    """教育の制度の段階の一覧(STAGES の順)。教育以外・決められないものは []。"""
    if item.get("category") != "教育":
        return []
    if item.get("id") in OVERRIDES:
        return list(OVERRIDES[item["id"]])
    if isinstance(item.get("school_stages"), list) and item["school_stages"]:
        return [s for s in STAGES if s in item["school_stages"]]
    text = f'{item.get("name", "")} {item.get("target_household", "")}'
    found = set()
    for stages, pattern in _RULES:
        if re.search(pattern, text):
            found.update(stages)
    return [s for s in STAGES if s in found]


def _self_test():
    cases = [
        ({"category": "教育", "name": "就学援助", "target_household": "小・中学校に通う"}, ["小学生", "中学生"]),
        ({"category": "教育", "name": "高校生等奨学給付金", "target_household": "高校生等のお子さん"}, ["高校生"]),
        ({"category": "教育", "name": "高等教育の修学支援新制度", "target_household": "大学・短大・高専・専門学校"}, ["大学・専門"]),
        ({"category": "教育", "name": "無料塾", "target_household": "小学1年生〜中学3年生"}, ["小学生", "中学生"]),
        ({"category": "教育", "name": "給食費無償化", "target_household": "村立の幼稚園・小学校・中学校"}, ["未就学", "小学生", "中学生"]),
        ({"category": "教育", "name": "奨学金基金", "target_household": "進学にあたり学資の支援が必要"}, []),
        ({"category": "医療・健康", "name": "こども医療費", "target_household": "中学校卒業まで"}, []),
        ({"category": "教育", "id": "fk-yonaguni-rito-kokosei-hogosha", "name": "x", "target_household": "中学校から島外の高校"}, ["高校生"]),
        ({"category": "教育", "name": "x", "target_household": "", "school_stages": ["高校生", "小学生"]}, ["小学生", "高校生"]),
    ]
    ok = 0
    for item, want in cases:
        got = school_stages(item)
        print(("OK " if got == want else "NG ") + f"{item.get('name')} → {got}(期待 {want})")
        ok += got == want
    print(f"self-test: {ok}/{len(cases)}")
    return 0 if ok == len(cases) else 1


if __name__ == "__main__":
    if "--self-test" in sys.argv:
        sys.exit(_self_test())
