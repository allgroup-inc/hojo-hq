# -*- coding: utf-8 -*-
"""もらいわすれ堂: 改善台帳(施策ごとの「ねらい → 変えたこと → 前後の数字 → 続ける/戻す」)

2026-12-31 代表者承認(「自動点検と改善台帳のPR」)。台帳は data/fukugiiro/kaizen_daicho.json。
人が書く欄(施策・ねらい・判定)は人が決める。このスクリプトは**検査と週次レポートへの表示だけ**をし、
施策を勝手に足したり判定したりしない。

決まり(yui.md・CLAUDE.md):
- 施策は1か月に1つしか変えない → 同じ月に「実施中」が2つあれば検査で落とす
- 判定の日を過ぎても「実施中」のままなら、週次レポートで「判定待ち」と出す(結果を見ずに続けない)
- 「続ける」「戻す」と書いたら、結果(前後の数字)を必ず書く(何を見て決めたかを残す)
- 「実施中」には、やめる条件(stop_if)を書く(悪い影響が出たら判定の日を待たずに戻すため)
- 人数が少なく数字の増減が偶然かもしれないときは「判断保留」にしてよい。その理由を result に書く
  (2026-12-31 ChatGPT・MUSE・Gemini の指摘を採用。Grok の「台帳は簡単に」も踏まえ、足す欄は1つだけ)
- 迷ったら「受給完了に近づくか」で判断する

使い方:
  python scripts/fg_kaizen_daicho.py              台帳を検査して、週次レポート用の表を表示
  python scripts/fg_kaizen_daicho.py --self-test  検査そのものを試す
"""
import argparse
import json
import os
import sys
from datetime import date, datetime, timedelta, timezone

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
PATH = os.path.join("data", "fukugiiro", "kaizen_daicho.json")
JST = timezone(timedelta(hours=9))

STATUSES = ("計画", "実施中", "続ける", "戻す", "判断保留", "中止")
REQUIRED = ("id", "month", "title", "aim", "metric", "status")
NEEDS_RESULT = ("続ける", "戻す", "判断保留")


def load(root=ROOT):
    with open(os.path.join(root, PATH), encoding="utf-8") as f:
        return json.load(f)


def _d(s):
    try:
        return date.fromisoformat(str(s)[:10])
    except (TypeError, ValueError):
        return None


def validate(db):
    """台帳の決まりの違反を返す(空なら合格)。"""
    errs = []
    entries = db.get("entries")
    if not isinstance(entries, list):
        return ["entries が配列ではありません"]
    seen = set()
    running = {}
    for i, e in enumerate(entries):
        tag = e.get("id") or f"{i + 1}件目"
        for k in REQUIRED:
            if not str(e.get(k) or "").strip():
                errs.append(f"{tag}: {k} が空です")
        if e.get("id") in seen:
            errs.append(f"{tag}: id が重複しています")
        seen.add(e.get("id"))
        st = e.get("status")
        if st and st not in STATUSES:
            errs.append(f"{tag}: status は {'/'.join(STATUSES)} のどれか(いま「{st}」)")
        m = str(e.get("month") or "")
        if m and not (len(m) == 7 and m[4] == "-" and m[:4].isdigit() and m[5:].isdigit()):
            errs.append(f"{tag}: month は YYYY-MM(いま「{m}」)")
        if st == "実施中":
            if not _d(e.get("started")) or not _d(e.get("judge_on")):
                errs.append(f"{tag}: 実施中なら started と judge_on(YYYY-MM-DD)が要ります")
            if not str(e.get("stop_if") or "").strip():
                errs.append(f"{tag}: 実施中なら stop_if(やめる条件)を書きます")
            running.setdefault(m, []).append(tag)
        if st in NEEDS_RESULT and not str(e.get("result") or "").strip():
            errs.append(f"{tag}: 「{st}」と決めたら result(前後の数字と見たもの)を書きます")
        s, j = _d(e.get("started")), _d(e.get("judge_on"))
        if s and j and j < s:
            errs.append(f"{tag}: judge_on が started より前です")
    for m, tags in running.items():
        if len(tags) > 1:
            errs.append(f"{m}: 実施中の施策が{len(tags)}つあります({', '.join(tags)})。施策は1か月に1つ")
    return errs


def markdown(db, today):
    entries = db.get("entries", [])
    month = today.strftime("%Y-%m")
    now = [e for e in entries if e.get("month") == month and e.get("status") in ("計画", "実施中")]
    waiting = [e for e in entries if e.get("status") == "実施中" and _d(e.get("judge_on")) and _d(e.get("judge_on")) < today]
    lines = []
    if now:
        for e in now:
            lines.append(f"- **今月({month})の施策**: {e['title']}({e['status']})— ねらい: {e['aim']} / "
                         f"見る数字: {e['metric']} / 判定の日: {e.get('judge_on') or '未定'}"
                         + (f" / やめる条件: {e['stop_if']}" if e.get("stop_if") else ""))
    else:
        lines.append(f"- **今月({month})の施策**: 未登録。代表者が1つ決めて `{PATH}` に書く"
                     "(施策は1か月に1つ。迷ったら「受給完了に近づくか」)")
    for e in waiting:
        lines.append(f"- ⚠️ **判定待ち**: {e['title']}(判定の日 {e['judge_on']} を過ぎています)→ 数字を見て「続ける」か「戻す」を決める")
    done = [e for e in entries if e.get("status") in ("続ける", "戻す", "判断保留", "中止")][-3:]
    if done:
        lines.append("- これまでの結果(新しい3件): " + " / ".join(f"{e['month']} {e['title']} → {e['status']}" for e in done))
    errs = validate(db)
    if errs:
        lines.append("- ⚠️ 台帳の書き方の誤り: " + " / ".join(errs[:5]))
    return "\n".join(lines)


def self_test():
    bad = 0

    def expect(name, cond):
        nonlocal bad
        bad += not cond
        print(f"  {'OK' if cond else 'NG'} {name}")

    base = {"id": "K1", "month": "2027-01", "title": "x", "aim": "y", "metric": "z", "status": "実施中",
            "started": "2027-01-05", "judge_on": "2027-01-31", "stop_if": "誤案内が1件でも出たら戻す"}
    expect("正しい台帳は合格", validate({"entries": [base]}) == [])
    expect("空の台帳も合格", validate({"entries": []}) == [])
    two = [base, dict(base, id="K2")]
    expect("同じ月に実施中が2つあれば落とす", any("1か月に1つ" in e for e in validate({"entries": two})))
    expect("月が違えば実施中が2つでも合格", validate({"entries": [base, dict(base, id="K2", month="2027-02",
                                                                     started="2027-02-01", judge_on="2027-02-28")]}) == [])
    expect("続ける・戻すで結果が空なら落とす", any("result" in e for e in validate({"entries": [dict(base, status="戻す")]})))
    expect("知らない status を落とす", any("status" in e for e in validate({"entries": [dict(base, status="完了")]})))
    expect("実施中でやめる条件が無ければ落とす", any("stop_if" in e for e in validate({"entries": [dict(base, stop_if="")]})))
    expect("判断保留で理由が空なら落とす", any("result" in e for e in validate({"entries": [dict(base, status="判断保留")]})))
    expect("判断保留で理由があれば合格", validate({"entries": [dict(base, status="判断保留", result="人数が少ない")]}) == [])
    expect("実施中で判定の日が無ければ落とす", any("judge_on" in e for e in validate({"entries": [dict(base, judge_on="")]})))
    expect("id の重複を落とす", any("重複" in e for e in validate({"entries": [dict(base, status="計画"), dict(base, status="計画")]})))
    md = markdown({"entries": [base]}, date(2027, 2, 3))
    expect("判定の日を過ぎた実施中を「判定待ち」と出す", "判定待ち" in md)
    md = markdown({"entries": []}, date(2027, 1, 10))
    expect("今月の施策が無ければ「未登録」と出す", "未登録" in md)
    print(f"[self-test] 改善台帳 NG {bad}")
    return 1 if bad else 0


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--self-test", action="store_true")
    a = ap.parse_args(argv)
    if a.self_test:
        return self_test()
    db = load()
    errs = validate(db)
    print(markdown(db, datetime.now(JST).date()))
    if errs:
        print("\n".join("NG " + e for e in errs), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
