#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
data/subsidies.json に IG 投稿の割当(ig_template / ig_priority)を毎回自動で付ける。

背景: 計画書 docs/superpowers/plans/2026-09-28-mikata-ig-automation.md の Task 2〜4 は
一度きりのデータ編集として書かれ、自動化されていなかった。そのため ig_template /
ig_priority は一度も入らず、IG投稿案は 0 件のまま止まっていた(2026-12-25 確認)。
この script を日次の更新(update.yml)の後に走らせ、割当を毎回再計算する。

規則(計画書どおり・基準日は実行日):
  template1: 金額(max_amount)1,000,000円以上 かつ 締切まで30日以上(締切なしは可)
             順位 = 金額の降順 → 締切までの日数の降順。最大40件。
  template2: 沖縄県の制度(target_area に「沖縄」) または 金額0(無料支援)。template1 を除く。
             順位 = 沖縄 > 無料 > 締切の早い順。最大10件。
  template3: 金額50,000,000円以上 または 名称に「転換」「事業再構築」「GX」「DX」。
             template1/2 を除く。順位 = 金額の降順。最大5件。

手作業で付けた ig_exclude(投稿から外す)と ig_example_industry は残す。
割当の正否は照合(verify_mikata_seido.py)と投稿案の生成側で別に止める。

使い方:
  python scripts/assign_ig_fields.py            # data/subsidies.json を書き換える
  python scripts/assign_ig_fields.py --dry-run  # 件数だけ表示
  python scripts/assign_ig_fields.py --today 2026-12-25
"""
import argparse
import datetime as dt
import json
import os
import sys

SCRIPTS_DIR = os.path.dirname(os.path.abspath(__file__))
DEFAULT_SUBSIDIES = os.path.join(SCRIPTS_DIR, "..", "data", "subsidies.json")

SNS_MIN_DAYS = 30                 # 締切3層ルール(CLAUDE.md)
TEMPLATE1_MIN_AMOUNT = 1_000_000
TEMPLATE1_MAX = 40
TEMPLATE2_MAX = 10
TEMPLATE3_MIN_AMOUNT = 50_000_000
TEMPLATE3_MAX = 5
TEMPLATE3_KEYWORDS = ("転換", "事業再構築", "GX", "DX")
NO_DEADLINE_DAYS = 10**9          # 締切なしは「最長」扱いで並べる


def _amount(item):
    v = item.get("max_amount")
    if isinstance(v, bool) or not isinstance(v, int):
        return None
    return v


def days_to_deadline(item, today):
    d = item.get("deadline")
    if not d:
        return None
    try:
        return (dt.date.fromisoformat(str(d)[:10]) - today).days
    except ValueError:
        return None


def _sns_ok(item, today):
    """締切3層ルール: 締切なし(通年)か、残り30日以上。"""
    days = days_to_deadline(item, today)
    return days is None or days >= SNS_MIN_DAYS


def is_template1(item, today):
    amt = _amount(item)
    return amt is not None and amt >= TEMPLATE1_MIN_AMOUNT and _sns_ok(item, today)


def is_template2(item, today):
    if "沖縄" in str(item.get("target_area") or ""):
        return _sns_ok(item, today)
    return _amount(item) == 0 and _sns_ok(item, today)


def is_template3(item, today):
    name = str(item.get("name") or "")
    amt = _amount(item) or 0
    if not (amt >= TEMPLATE3_MIN_AMOUNT or any(k in name for k in TEMPLATE3_KEYWORDS)):
        return False
    return _sns_ok(item, today)


def _key_t1(item, today):
    days = days_to_deadline(item, today)
    return (-_amount(item), -(days if days is not None else NO_DEADLINE_DAYS))


def _key_t2(item, today):
    okinawa = "沖縄" in str(item.get("target_area") or "")
    days = days_to_deadline(item, today)
    return (0 if okinawa else 1, 0 if _amount(item) == 0 else 1,
            days if days is not None else NO_DEADLINE_DAYS)


def _key_t3(item, today):
    return (-(_amount(item) or 0), item.get("id") or "")


def assign(items, today):
    """items の ig_template / ig_priority を計算し直す(その場で書き換える)。

    戻り値: テンプレートごとの件数の dict。
    """
    for it in items:
        it["ig_template"] = None
        it["ig_priority"] = None

    counts = {}
    taken = set()

    def run(name, pred, key, limit):
        cands = [it for it in items
                 if id(it) not in taken and not it.get("ig_exclude") and pred(it, today)]
        cands.sort(key=lambda it: key(it, today))
        picked = cands[:limit]
        for rank, it in enumerate(picked, start=1):
            it["ig_template"] = name
            it["ig_priority"] = rank
            taken.add(id(it))
        counts[name] = len(picked)

    run("template1", is_template1, _key_t1, TEMPLATE1_MAX)
    run("template2", is_template2, _key_t2, TEMPLATE2_MAX)
    run("template3", is_template3, _key_t3, TEMPLATE3_MAX)
    return counts


def _load(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--subsidies", default=DEFAULT_SUBSIDIES)
    ap.add_argument("--today", help="基準日 YYYY-MM-DD(省略時は今日・JST)")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args(argv)

    today = (dt.date.fromisoformat(args.today) if args.today
             else dt.datetime.now(dt.timezone(dt.timedelta(hours=9))).date())
    data = _load(args.subsidies)
    items = data.get("items") if isinstance(data, dict) else data
    if not isinstance(items, list):
        print("[error] subsidies.json の形式を読めません", file=sys.stderr)
        return 2

    counts = assign(items, today)
    print(f"[assign] 基準日 {today.isoformat()} / 割当 " +
          " ".join(f"{k}={v}" for k, v in counts.items()))
    if args.dry_run:
        return 0
    with open(args.subsidies, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
        f.write("\n")
    print(f"[ok] 書き出しました → {args.subsidies}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
