# 【本番デプロイメント 実行チェックリスト】

**ステータス**: ✅ **準備完了・いつでも実行可能**  
**作成日**: 2026-12-21  
**更新日**: 2026-12-21  

---

## 🎯 本番デプロイメント 実行前チェックリスト

### **【必須】環境変数の確認・準備**

- [ ] **LINE_CHANNEL_ACCESS_TOKEN** を取得
  - 取得元: LINE Business Center → 設定 → 基本設定 → Messaging API → アクセストークン
  - 形式: 長い英数字列
  - 確認: `echo $LINE_CHANNEL_ACCESS_TOKEN | head -c 20`

- [ ] **LINE_CHANNEL_SECRET** を取得
  - 取得元: LINE Business Center → 設定 → 基本設定 → 基本情報 → チャネルシークレット
  - 形式: 32文字の英数字
  - 確認: `echo $LINE_CHANNEL_SECRET`

- [ ] **DB_HOST** を確認
  - 値: `localhost` または `RDS_ENDPOINT` または IP アドレス
  - 確認: `ping $DB_HOST`

- [ ] **DB_USER** を確認
  - 値: `postgres` または カスタムユーザー名
  - 確認: 不要

- [ ] **DB_PASSWORD** を確認
  - 値: DB ユーザーのパスワード
  - 確認: `psql -h $DB_HOST -U $DB_USER -c "SELECT 1;" 2>&1 | grep -v "password"`

- [ ] **DB_NAME** を確認
  - 値: `enlife`
  - 確認: `psql -h $DB_HOST -U $DB_USER -c "\l;" | grep enlife`

- [ ] **KAKEHASHI_API_URL** を確認
  - 値: `https://api.kakehashi.jp`
  - 確認: `curl -s $KAKEHASHI_API_URL/api/health | jq . 2>/dev/null`

- [ ] **KAKEHASHI_API_KEY** を取得
  - 取得元: KAKEHASHI 管理画面 → API設定 → APIキー
  - 形式: 長い英数字列
  - 確認: `echo $KAKEHASHI_API_KEY | head -c 10`

---

### **【必須】ファイル・ディレクトリ確認**

- [ ] **実装ファイル** が配置されているか確認
  ```bash
  ls -la implementation/
  ├─ line_webhook.py ........................... ✅ ファイルサイズ: ~15KB
  ├─ 01_create_consultation_steps_table.sql .... ✅ ファイルサイズ: ~2KB
  ├─ 02_test_integration.py ................... ✅ ファイルサイズ: ~8KB
  └─ deploy.sh ............................... ✅ ファイルサイズ: ~12KB
  ```

- [ ] **デプロイメント用ディレクトリ** が存在するか確認
  ```bash
  mkdir -p /home/enlife/app/deployment
  mkdir -p /home/enlife/app/implementation
  mkdir -p /var/log
  ```

- [ ] **ログディレクトリ** が書き込み可能か確認
  ```bash
  touch /var/log/enlife_webhook.log
  ls -l /var/log/enlife_webhook.log
  ```

---

### **【必須】システム依存関係確認**

- [ ] **Python 3.9+** がインストールされているか確認
  ```bash
  python3 --version
  # 出力例: Python 3.13.18
  ```

- [ ] **pip** がインストールされているか確認
  ```bash
  pip --version
  # 出力例: pip 26.3.1 from ...
  ```

- [ ] **PostgreSQL クライアント** がインストールされているか確認
  ```bash
  psql --version
  # 出力例: psql (PostgreSQL) 15.3
  ```

- [ ] **curl** コマンドが利用可能か確認
  ```bash
  curl --version
  # 出力例: curl 8.x.x
  ```

- [ ] **Git** がインストールされているか確認
  ```bash
  git --version
  # 出力例: git version 2.x.x
  ```

---

### **【必須】データベース接続テスト**

- [ ] **DB ホストへの接続テスト**
  ```bash
  ping $DB_HOST
  # 出力例: PING localhost (127.0.0.1) 56(84) bytes of data.
  # 64 bytes from localhost (127.0.0.1): icmp_seq=1 ttl=64 time=0.123 ms
  ```

- [ ] **psql での DB 接続テスト**
  ```bash
  psql -h $DB_HOST -U $DB_USER -d postgres -c "SELECT 1;"
  # 出力例:
  #  ?column?
  # ----------
  #        1
  ```

- [ ] **enlife データベース が存在するか確認**
  ```bash
  psql -h $DB_HOST -U $DB_USER -c "\l;" | grep enlife
  # 出力例: enlife | postgres | UTF8 | ...
  ```
  
  **※ない場合は以下を実行**
  ```bash
  createdb -h $DB_HOST -U $DB_USER enlife
  ```

---

### **【必須】LINE Webhook 疎通確認**

- [ ] **LINE Business Center にログイン可能か確認**
  - https://manager.line.biz にアクセス
  - ユーザー名・パスワードでログイン
  - エラーなく表示される

- [ ] **基本設定 → Webhook 設定画面** が開けるか確認
  - 左メニュー: 設定 → 基本設定
  - 「Webhook」セクション が表示される

- [ ] **現在の Webhook URL** を確認・記録
  ```
  現在の URL: _____________________________
  ```

---

### **【必須】KAKEHASHI API 接続テスト**

- [ ] **KAKEHASHI API ヘルスチェック**
  ```bash
  curl -s $KAKEHASHI_API_URL/api/health | jq .
  # 期待される出力:
  # {
  #   "status": "healthy",
  #   "timestamp": "2026-12-21T12:34:56Z"
  # }
  ```

- [ ] **KAKEHASHI API キーの有効性確認**
  ```bash
  curl -s -X POST $KAKEHASHI_API_URL/api/consultation/create \
    -H "Authorization: Bearer $KAKEHASHI_API_KEY" \
    -H "Content-Type: application/json" \
    -d '{"test": true}'
  # エラーコード: 401 / 403 以外なら OK
  ```

---

## ✅ デプロイメント実行手順

### **【Phase 1】環境準備（所要時間: 10分）**

```bash
# 1. 環境変数を設定ファイルに保存
cat > /tmp/enlife_deploy.env << EOF
export LINE_CHANNEL_ACCESS_TOKEN=your_token_here
export LINE_CHANNEL_SECRET=your_secret_here
export DB_HOST=localhost
export DB_USER=postgres
export DB_PASSWORD=your_password
export DB_NAME=enlife
export KAKEHASHI_API_URL=https://api.kakehashi.jp
export KAKEHASHI_API_KEY=your_api_key_here
EOF

# 2. 環境変数をロード
source /tmp/enlife_deploy.env

# 3. 環境変数を確認
echo "✅ LINE_CHANNEL_ACCESS_TOKEN: ${LINE_CHANNEL_ACCESS_TOKEN:0:10}..."
echo "✅ DB_HOST: $DB_HOST"
echo "✅ KAKEHASHI_API_URL: $KAKEHASHI_API_URL"

# 4. デプロイメント用ディレクトリを作成
mkdir -p /home/enlife/app/{implementation,deployment}
mkdir -p /var/log

# 5. ファイルをコピー
cp implementation/* /home/enlife/app/implementation/

# 6. 権限設定
chmod +x /home/enlife/app/implementation/deploy.sh
chmod 644 /var/log/enlife_webhook.log
```

### **【Phase 2】Step 1 - データベース初期化（所要時間: 5分）**

```bash
# 1. DB 接続テスト
psql -h $DB_HOST -U $DB_USER -d $DB_NAME -c "SELECT 1;"

# 2. SQL スクリプト実行
psql -h $DB_HOST -U $DB_USER -d $DB_NAME < /home/enlife/app/implementation/01_create_consultation_steps_table.sql

# 3. テーブル作成確認
psql -h $DB_HOST -U $DB_USER -d $DB_NAME -c "\dt consultation_steps;"

# 4. テストデータ確認
psql -h $DB_HOST -U $DB_USER -d $DB_NAME -c "SELECT COUNT(*) FROM consultation_steps;"
```

### **【Phase 3】Step 2 - 環境変数設定（所要時間: 3分）**

```bash
# 1. .env ファイルを作成
cat > /home/enlife/app/.env << EOF
LINE_CHANNEL_ACCESS_TOKEN=$LINE_CHANNEL_ACCESS_TOKEN
LINE_CHANNEL_SECRET=$LINE_CHANNEL_SECRET
DB_HOST=$DB_HOST
DB_USER=$DB_USER
DB_PASSWORD=$DB_PASSWORD
DB_NAME=$DB_NAME
KAKEHASHI_API_URL=$KAKEHASHI_API_URL
KAKEHASHI_API_KEY=$KAKEHASHI_API_KEY
EOF

# 2. 環境変数を確認
source /home/enlife/app/.env
echo "✅ 環境変数設定完了"
```

### **【Phase 4】Step 3 - アプリケーション展開（所要時間: 5分）**

```bash
# 1. 作業ディレクトリに移動
cd /home/enlife/app

# 2. 仮想環境を構築
python3 -m venv venv

# 3. 仮想環境を有効化
source venv/bin/activate

# 4. 依存パッケージをインストール
pip install -q flask line-bot-sdk psycopg2-binary requests

# 5. Flask アプリケーションを起動
python implementation/line_webhook.py > /var/log/enlife_webhook.log 2>&1 &

# 6. プロセスを確認
sleep 2
ps aux | grep line_webhook | grep -v grep

# 7. ヘルスチェック
curl http://localhost:5000/health
```

### **【Phase 5】Step 4 - LINE Webhook URL 設定（所要時間: 3分）**

```
【手動操作】LINE Business Center で実行

1. https://manager.line.biz にログイン
2. 左メニュー → 設定 → 基本設定
3. 「Webhook」セクションを探す
4. Webhook URL 入力欄に以下を入力:
   https://api.enlife.jp/webhook
5. 「保存」ボタンをクリック
6. メッセージが表示される: "Webhook設定が更新されました"
7. 「テスト」ボタン（オプション）をクリック
   メッセージ: "Webhook テストに成功しました"
```

### **【Phase 6】Step 5 - KAKEHASHI API 連携確認（所要時間: 5分）**

```bash
# 1. API ヘルスチェック
curl -s https://api.kakehashi.jp/api/health | jq .

# 2. テスト相談記録作成
curl -X POST https://api.kakehashi.jp/api/consultation/create \
  -H "Authorization: Bearer $KAKEHASHI_API_KEY" \
  -H "Content-Type: application/json" \
  -d '{
    "phone_number": "090-1234-5678",
    "time_slot": "10:00-12:00",
    "line_user_id": "U12345678901234567890",
    "source": "LINE",
    "created_at": "'$(date -u +%Y-%m-%dT%H:%M:%SZ)'"
  }'

# 3. レスポンス確認
# 期待される出力:
# {
#   "status": "success",
#   "consultation_id": "CONS-20261221-001",
#   "created_at": "2026-12-21T12:34:56Z"
# }
```

---

## 🚨 デプロイメント中のトラブルシューティング

### **【エラー】DB 接続失敗**

```bash
# 症状: "psycopg2.OperationalError: could not connect to server"

# 1. DB ホストが到達可能か確認
ping $DB_HOST

# 2. PostgreSQL が起動しているか確認
ps aux | grep postgres

# 3. DB ユーザー・パスワードが正しいか確認
psql -h $DB_HOST -U $DB_USER -c "SELECT 1;"

# 4. ファイアウォール設定を確認
sudo iptables -L | grep 5432  # PostgreSQL デフォルトポート
```

### **【エラー】Flask アプリケーション起動失敗**

```bash
# 症状: "Address already in use" または "Permission denied"

# 1. ポート 5000 が既に使用されているか確認
lsof -i :5000

# 2. プロセスを確認・停止
ps aux | grep line_webhook
kill -9 <PID>

# 3. ポート権限確認（ポート < 1024 の場合は sudo 必要）
# ポート 5000 は root 権限不要

# 4. 再度起動を試みる
python implementation/line_webhook.py &
```

### **【エラー】KAKEHASHI API 連携失敗**

```bash
# 症状: "401 Unauthorized" または "403 Forbidden"

# 1. API キーが正しいか確認
echo $KAKEHASHI_API_KEY

# 2. API キーの有効期限を確認
# KAKEHASHI 管理画面 → API設定 → 有効期限

# 3. API エンドポイントが正しいか確認
echo $KAKEHASHI_API_URL
# 期待値: https://api.kakehashi.jp
```

---

## ✅ デプロイメント完了後の確認

### **【本番環境 稼働確認】**

```bash
# 1. Flask サーバー 稼働確認
curl http://localhost:5000/health

# 2. DB テーブル 確認
psql -h $DB_HOST -U $DB_USER -d $DB_NAME -c "SELECT COUNT(*) FROM consultation_steps;"

# 3. ログファイル 確認
tail -f /var/log/enlife_webhook.log

# 4. LINE Webhook 疎通確認
# LINE Business Center: 設定 → 基本設定 → Webhook → テストボタン

# 5. KAKEHASHI API 疎通確認
curl -s $KAKEHASHI_API_URL/api/health | jq .
```

---

## 📅 長澤さん テスト実行予定

**実行日**: 2026-12-22 昼間  
**テストケース**: 6個

```
Test 1: 標準フロー（電話番号 → 時間選択 → 確認）
Test 2-5: 4つの時間スロット（10:00-12:00 / 13:00-15:00 / 15:00-17:00 / 17:00-19:00）
Test 6: キャンセル操作

期待結果: すべてのテストケースで、相談記録が KAKEHASHI に自動作成されることを確認
```

---

## 📌 本番デプロイメント 完全準備状態

**ステータス**: 🟢 **いつでも実行可能**

**実行に必要な情報**:
- [ ] LINE_CHANNEL_ACCESS_TOKEN
- [ ] LINE_CHANNEL_SECRET
- [ ] DB ホスト・ユーザー・パスワード
- [ ] KAKEHASHI_API_KEY

**所要時間**: 21分

**実行者**: 上間さん（またはシステム管理者）

---

**作成**: 2026-12-21  
**ステータス**: ✅ 本番デプロイメント 準備完了・いつでも実行可能
