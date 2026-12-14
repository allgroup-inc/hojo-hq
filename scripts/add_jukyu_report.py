#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
受給報告を台帳(data/fukugiiro/jukyu_reports.json)に安全に追加する補助ツール。

北極星・第0階層(❷ 受給できた報告 1,000件)の運用を、手編集の事故なく回すための入口。
generate_jukyu_counter.py の検証器をそのまま使い、追加のたびに次を保証する:
  - 必須フィールド・語彙(status/source)・月の形式(YYYY-MM)を検証
  - 個人が特定される情報(氏名・住所・電話・生年月日・メール)と、公開台帳で人が絞れる項目
    (市町村・金額・世帯の種類・日単位の日付・ひとこと)は持たない(守り部・2026-12-14)
  - status=計上 は verified=true のときだけ(未検証の計上を禁止=正確性最優先)
  - seido_id は制度DB(seido.json)に存在するもののみ(検証済み前提)
検証に通らなければ台帳には一切書き込まない。通れば追記し、summary/phase を自動再計算する。

使い方(検証部ケンショウが、LINEで届いた自己申告を公式制度と突合したうえで実行):
  python scripts/add_jukyu_report.py \
      --seido-id fk-kuni-shussan-ichijikin --seido-name "出産育児一時金" \
      --status 計上 --verified
  # まだ突合できていない/対象外なら:
  python scripts/add_jukyu_report.py ... --status 保留            (verified無し)
  # 実行せず内容だけ確認:
  python scripts/add_jukyu_report.py ... --dry-run

注意:
  - 金額は聞かない・入れない。市町村やひとことは照合のために LINE の画面で読むだけで、台帳には写さない。
  - household_key は同一世帯の重複計上を避けたいときだけ、個人を特定しない匿名キー(例: 端末ハッシュ)を渡す。
"""
import argparse
import json
import os
import sys
from datetime import date

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import generate_jukyu_counter as gjc  # noqa: E402

DATA_PATH = gjc.DATA_PATH
# 引数として受け取ってはいけない個人情報の気配(値の中身も軽く走査する)
PII_HINT = ("氏名", "電話", "住所", "口座", "生年月日", "@")


def _this_month():
    return date.today().strftime("%Y-%m")


def _next_id(reports):
    month = _this_month()
    n = sum(1 for r in reports if str(r.get("id", "")).startswith(f"jr-{month}-")) + 1
    return f"jr-{month}-{n:03d}"


def build_record(args):
    rec = {
        "id": args.id or None,  # 後で採番
        "reported_month": args.reported_month or _this_month(),
        "seido_id": args.seido_id,
        "seido_name": args.seido_name,
        "source": "自己申告",
        "verified": bool(args.verified),
        "status": args.status,
    }
    if args.verified:
        rec["verified_month"] = args.verified_month or _this_month()
    if args.household_key:
        rec["household_key"] = args.household_key
    return rec


def _pii_guard(rec):
    """値の中に個人情報の気配があれば止める(フィールド名は検証器が禁止済み。ここは値の保険)。"""
    hits = []
    for k, v in rec.items():
        if isinstance(v, str) and any(h in v for h in PII_HINT):
            hits.append(f"{k}={v!r}")
    return hits


def main():
    p = argparse.ArgumentParser(description="受給報告を台帳に安全に追加する")
    p.add_argument("--seido-id", required=True, help="制度ID(seido.json に存在するもの)")
    p.add_argument("--seido-name", required=True, help="制度名(表示用)")
    p.add_argument("--status", required=True, choices=sorted(gjc.STATUSES), help="計上 / 保留 / 対象外")
    p.add_argument("--verified", action="store_true", help="検証部が公式制度と突合できた場合に付ける")
    p.add_argument("--verified-month", default=None, help="検証した月 YYYY-MM(既定: 今月。--verified のときだけ記録)")
    p.add_argument("--reported-month", default=None, help="報告を受けた月 YYYY-MM(既定: 今月)")
    p.add_argument("--household-key", default=None, help="匿名の世帯キー(任意・重複排除用。個人特定情報は不可)")
    p.add_argument("--id", default=None, help="ID を明示指定(既定: 自動採番 jr-YYYY-MM-NNN)")
    p.add_argument("--dry-run", action="store_true", help="書き込まず内容と検証結果のみ表示")
    args = p.parse_args()

    with open(DATA_PATH, encoding="utf-8") as f:
        ledger = json.load(f)

    rec = build_record(args)
    if not rec["id"]:
        rec["id"] = _next_id(ledger.get("reports", []))

    pii = _pii_guard(rec)
    if pii:
        print("[中止] 個人情報の気配を検知しました(値を修正してください):")
        for h in pii:
            print("   -", h)
        return 2

    candidate = json.loads(json.dumps(ledger))  # deep copy
    candidate.setdefault("reports", []).append(rec)

    errors = gjc.validate(candidate, gjc._load_seido_ids())
    if errors:
        print("[中止] 検証に失敗したため台帳には書き込みません:")
        for e in errors:
            print("   -", e)
        return 1

    print("追加する報告:")
    print(json.dumps(rec, ensure_ascii=False, indent=2))
    if args.dry_run:
        print("(--dry-run のため書き込みませんでした)")
        return 0

    with open(DATA_PATH, "w", encoding="utf-8") as f:
        json.dump(candidate, f, ensure_ascii=False, indent=2)
        f.write("\n")

    # summary / phase を検証器で正規に再計算(0件なら準備中のまま・計上があれば公開中へ)
    rc = gjc.run(write=True)
    return rc


if __name__ == "__main__":
    raise SystemExit(main())
