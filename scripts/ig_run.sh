#!/usr/bin/env bash
# IG投稿案を一度に作る(黒い画面で実行する用)。
#
#   bash scripts/ig_run.sh
#
# 1. 制度データに割当(ig_template / ig_priority)を付ける
# 2. 原文と照合する(ANTHROPIC_API_KEY が必要。無効・未設定なら止まって理由を出す)
# 3. 照合が一致したものだけで投稿案を作る → data/ig_posts_mikata_draft.json
#
# 照合が止まったら、ANTHROPIC_API_KEY を確認してから、もう一度このコマンドを実行する。
set -euo pipefail
cd "$(dirname "$0")/.."

echo "1/3 制度データに割当を付けます"
python3 scripts/assign_ig_fields.py

echo "2/3 原文と照合します(APIキーが必要です)"
if ! python3 scripts/verify_mikata_seido.py --only-ig; then
  echo ""
  echo "照合が止まりました。上のメッセージを確認してください。"
  echo "APIキーが無効な場合は、GitHub の Secret ANTHROPIC_API_KEY を更新してから、もう一度実行してください。"
  exit 1
fi

echo "3/3 投稿案を作ります"
python3 scripts/generate_ig_posts_mikata.py

echo ""
echo "完了しました。投稿案: data/ig_posts_mikata_draft.json"
