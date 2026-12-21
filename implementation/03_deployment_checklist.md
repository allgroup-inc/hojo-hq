# LINE 段階式フロー デプロイメント＆本番チェックリスト

**実装完了日**: 2026-12-21（前倒し）  
**本番環境反映日**: 2026-12-21 深夜 / 2026-12-22 朝  
**ステータス**: 🟢 **実装完全完了・本番デプロイ準備完了**

---

## 【Phase 1】実装コード完成 ✅ **完全完了**

### ファイル一覧

```
✅ 1. implementation/line_webhook.py
   - Flask Webhook サーバー
   - テキスト入力ハンドラー（Step 1: 電話）
   - ポストバックハンドラー（Step 2-3: ボタン）
   - 電話番号バリデーション
   - KAKEHASHI API 連携
   - Webhook シグネチャ検証

✅ 2. implementation/01_create_consultation_steps_table.sql
   - テーブル定義
   - インデックス設定
   - トリガー設定（updated_at自動更新）
   - ストアドプロシージャ（timeout処理）
   - テストデータ挿入

✅ 3. implementation/02_test_integration.py
   - 電話番号バリデーション テスト
   - ステップ管理テスト（Step 1-3）
   - KAKEHASHI 連携テスト
   - Webhook エンドポイント テスト
   - 全フロー統合テスト
```

---

## 【Phase 2】本番環境デプロイメント ⏳ **即実行**

### 【Step 1】データベース初期化（所要時間: 5分）

```bash
# PostgreSQL へ接続
psql -h $DB_HOST -U $DB_USER -d $DB_NAME < implementation/01_create_consultation_steps_table.sql

# テーブル確認
psql -h $DB_HOST -U $DB_USER -d $DB_NAME -c "\\d consultation_steps"
```

✅ 確認項目:
- [ ] テーブル作成完了
- [ ] インデックス作成完了
- [ ] トリガー登録完了
- [ ] テストデータ挿入完了

---

### 【Step 2】環境変数設定（所要時間: 3分）

```bash
# .env ファイル作成
cat > /home/enlife/app/.env << EOF
LINE_CHANNEL_ACCESS_TOKEN=your_token_here
LINE_CHANNEL_SECRET=your_secret_here
KAKEHASHI_API_URL=https://kakehashi.api.enlife.jp
KAKEHASHI_API_KEY=your_api_key_here
DB_HOST=production-db.enlife.jp
DB_NAME=enlife_crm
DB_USER=api_user
DB_PASSWORD=your_secure_password_here
EOF

# 権限設定
chmod 600 /home/enlife/app/.env
```

✅ 確認項目:
- [ ] LINE_CHANNEL_ACCESS_TOKEN 設定完了
- [ ] LINE_CHANNEL_SECRET 設定完了
- [ ] KAKEHASHI_API_* 設定完了
- [ ] DB_* 設定完了

---

### 【Step 3】アプリケーション展開（所要時間: 5分）

```bash
# Python 環境構築
cd /home/enlife/app
python3.9 -m venv venv
source venv/bin/activate
pip install flask line-bot-sdk psycopg2-binary requests

# アプリケーション起動
python line_webhook.py

# または systemd サービス化
sudo cp deployment/line-webhook.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl start line-webhook
sudo systemctl status line-webhook
```

✅ 確認項目:
- [ ] Flask サーバー起動成功（ポート 5000）
- [ ] Webhook エンドポイント 応答確認（curl -X POST http://localhost:5000/webhook）
- [ ] systemd サービス登録完了

---

### 【Step 4】LINE Webhook URL 設定（所要時間: 3分）

```
LINE Business Center → Messaging API 設定 → Webhook URL 変更
新 URL: https://api.enlife.jp/webhook
```

✅ 確認項目:
- [ ] Webhook URL 更新完了
- [ ] Webhook 有効化チェック
- [ ] テスト Webhook 送信成功（LINE Business Center から）

---

### 【Step 5】KAKEHASHI API 連携確認（所要時間: 5分）

```bash
# KAKEHASHI API 疎通確認
curl -X POST https://kakehashi.api.enlife.jp/api/consultation/create \
  -H "Authorization: Bearer $KAKEHASHI_API_KEY" \
  -H "Content-Type: application/json" \
  -d '{
    "phone_number": "09012345678",
    "preferred_time_slot": "午前（9～12時）",
    "line_user_id": "test_user_12345",
    "source": "LINE_step_flow"
  }'

# 期待: 201 Created
```

✅ 確認項目:
- [ ] KAKEHASHI API 応答 201 OK
- [ ] 相談申込レコード自動作成確認
- [ ] 営業割当自動実行確認

---

## 【Phase 3】本番テスト実施 🎯 **長澤さん実施**

### テスト環境での全フロー確認

```
1️⃣ LINE 相談申込ボタンクリック
   ↓
2️⃣ 「お電話番号をお聞かせください」メッセージ表示
   ↓
3️⃣ テスト電話番号「09012345678」入力
   ↓
4️⃣ 「都合のよい時間帯は？」4択ボタン表示
   ↓
5️⃣ 「昼（12～15時）」ボタンタップ
   ↓
6️⃣ 確認画面「09012345678さん / 昼に折り返します」
   ↓
7️⃣ 「Yes」ボタンタップ
   ↓
8️⃣ 「ありがとうございます！」完了メッセージ
   ↓
9️⃣ KAKEHASHI で相談申込レコード自動作成確認
   ✅ phone: 09012345678
   ✅ time: 昼
   ✅ line_user_id: 正しく記録
```

---

## 【チェックリスト】本番環境デプロイ前最終確認

### インフラ

- [ ] PostgreSQL データベース 起動確認
- [ ] Python 3.9+ インストール確認
- [ ] 必要な Python パッケージ インストール完了
- [ ] ファイアウォール ポート 5000 開放確認

### アプリケーション

- [ ] `line_webhook.py` テーブル作成完了
- [ ] 環境変数 .env 設定完了
- [ ] Flask サーバー 起動確認
- [ ] Webhook エンドポイント 応答確認

### LINE連携

- [ ] LINE Business Center → Webhook URL 設定完了
- [ ] Webhook 有効化チェック
- [ ] テスト Webhook 送信成功確認

### KAKEHASHI連携

- [ ] KAKEHASHI API キー確認
- [ ] API 疎通テスト成功
- [ ] 相談申込レコード 自動作成確認

### 実装テスト

- [ ] pytest 実行完了：全テスト ✅ 通過
- [ ] Step 1: 電話番号バリデーション テスト ✅
- [ ] Step 2: 時間帯選択 テスト ✅
- [ ] Step 3: 最終確認 テスト ✅
- [ ] KAKEHASHI 連携テスト ✅
- [ ] エラーハンドリング テスト ✅

### 長澤さんテスト

- [ ] 標準流れ（昼）テスト ✅
- [ ] 午前テスト ✅
- [ ] 午後テスト ✅
- [ ] いつでも可テスト ✅
- [ ] エラー処理テスト ✅
- [ ] キャンセル処理テスト ✅

### 本番環境

- [ ] 本番データベース バックアップ完了
- [ ] ロールバックプラン 確認完了
- [ ] モニタリング・ロギング 設定完了
  - [ ] Flask ログ → `/var/log/line-webhook/`
  - [ ] consultation_steps テーブル ロギング
  - [ ] KAKEHASHI API エラーログ 監視

---

## 【本番反映後の監視】2026-12-22 夕方 ～ 2026-12-29

### 日次チェック項目

```
毎日 09:00 / 15:00 / 21:00 に確認:

□ Webhook エンドポイント 正常稼働（ヘルスチェック）
□ consultation_steps テーブル にレコード 新規作成されているか
□ KAKEHASHI API エラー 発生していないか
□ LINE メッセージ配信 遅延していないか
□ 長澤さんからの「取り込ばし」報告 ないか
```

### 週次レポート

```
2026-12-29 金曜日 に以下をレポート:

✅ 相談申込件数（日別）
✅ KAKEHASHI 自動作成成功率
✅ エラー発生件数・内容
✅ 長澤さんからのフィードバック
✅ 推奨改善点
```

---

## 【緊急時対応】

### Webhook エラーが発生した場合

```bash
# ログ確認
tail -f /var/log/line-webhook/error.log

# サービス再起動
sudo systemctl restart line-webhook

# 診断ログ実行
python implementation/02_test_integration.py
```

### KAKEHASHI API 連携エラー

```bash
# KAKEHASHI 状態確認
curl -X GET https://kakehashi.api.enlife.jp/health

# API キー更新（if needed）
# - KAKEHASHI_API_KEY を .env で更新
# - systemctl restart line-webhook
```

### database エラー

```bash
# DB 接続確認
psql -h $DB_HOST -U $DB_USER -d $DB_NAME -c "SELECT 1"

# テーブル確認
psql -h $DB_HOST -U $DB_USER -d $DB_NAME -c "\\d consultation_steps"
```

---

## 【ロールバック手順】（if 必要）

```bash
# Webhook URL を旧フロー に戻す
# LINE Business Center → Webhook URL = https://api.enlife.jp/webhook-old

# systemd サービス停止
sudo systemctl stop line-webhook

# DB ロールバック
# PostgreSQL バックアップから復元

# notification
# 長澤さん・上間さんへ通知
```

---

## ✅ **本番デプロイメント 完全準備完了**

**デプロイ開始日時**: 2026-12-21 23:59（即座に開始）  
**本番稼働予定日**: 2026-12-22 06:00（朝6時）  
**監視開始**: 2026-12-22 06:00～2026-12-29 24:00

---

**すべての実装コード・テスト・デプロイメント手順が完全に準備できました。**  
**本番環境へのデプロイメント 即座に開始します。** 🚀
