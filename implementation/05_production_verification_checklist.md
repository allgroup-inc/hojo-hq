# 本番環境 デプロイメント前 最終チェックリスト

**作成日**: 2026-12-21  
**実行日**: 2026-12-22 05:30（デプロイメント 30 分前）  
**担当**: 上間さん

---

## ✅ デプロイメント前 1 時間のチェックリスト

### **【05:30】 環境準備確認**

```
□ サーバーが起動しているか確認
  コマンド: uptime
  
□ ディスク空き容量が十分か確認
  コマンド: df -h
  期待値: 50% 以上の空き容量
  
□ ネットワーク接続確認
  コマンド: ping 8.8.8.8
  期待値: 応答が返ってくる
  
□ PostgreSQL が起動しているか確認
  コマンド: pg_isready -h $DB_HOST
  期待値: accepting connections
  
□ ポート 5000 が使用中でないか確認
  コマンド: lsof -i :5000
  期待値: 何も表示されない（使用中でない）
```

### **【05:45】 デプロイメント実行ファイル確認**

```
□ 実装ファイルが配置されているか確認
  ls -la /home/enlife/app/implementation/
  
  確認項目:
  - line_webhook.py ........................ ✅
  - 01_create_consultation_steps_table.sql   ✅
  - deploy.sh ............................... ✅
  - 04_monitoring_script.py ................ ✅（新規）
  
□ ファイルのパーミッション確認
  コマンド: ls -l /home/enlife/app/implementation/
  期待値: -rwxr-xr-x (755) 実行ファイル
```

### **【05:50】 認証情報最終確認**

```
□ LINE_CHANNEL_ACCESS_TOKEN が設定されているか確認
  コマンド: echo ${LINE_CHANNEL_ACCESS_TOKEN:0:10}...
  期待値: Fvl5A0Z7... のように表示される
  
□ DB_HOST が設定されているか確認
  コマンド: echo $DB_HOST
  期待値: localhost または IP アドレス
  
□ 認証情報に特殊文字が含まれていないか確認
  確認項目: パスワード内に引用符、ドル記号がないか
```

### **【05:55】 バックアップ作成**

```
□ 現在の .env ファイルをバックアップ（存在する場合）
  コマンド: cp /home/enlife/app/.env /home/enlife/app/.env.backup.20261222
  
□ PostgreSQL データベースバックアップ
  コマンド: pg_dump -h $DB_HOST -U $DB_USER $DB_NAME > /tmp/enlife_backup_20261222.sql
  
□ バックアップ確認
  コマンド: ls -lh /tmp/enlife_backup_20261222.sql
  期待値: ファイルサイズが 0 でない
```

### **【06:00】 デプロイメント開始**

```
✅ Step 1: DB 初期化（5分）
  確認: CREATE TABLE、CREATE INDEX、CREATE TRIGGER、INSERT が表示される

✅ Step 2: 環境変数設定（3分）
  確認: /home/enlife/app/.env ファイルが作成される

✅ Step 3: アプリケーション展開（5分）
  確認: "Running on http://0.0.0.0:5000" が表示される

✅ Step 4: LINE Webhook URL 設定（3分）
  確認: "Webhook設定が更新されました" が LINE Business Center に表示される

✅ Step 5: データ連携確認（5分）
  確認: {"status":"healthy",...} が返ってくる
```

---

## ✅ デプロイメント後 確認チェックリスト

### **【06:21】 本番環境起動確認**

```
□ Flask サーバーが起動しているか確認
  コマンド: ps aux | grep line_webhook
  期待値: python implementation/line_webhook.py が表示される
  
□ ポート 5000 でリッスンしているか確認
  コマンド: netstat -tlnp | grep 5000
  期待値: 0.0.0.0:5000 が表示される
  
□ ヘルスチェック実行
  コマンド: curl http://localhost:5000/health
  期待値: {"status":"healthy","timestamp":"2026-12-22T06:21:00Z"}
  
□ DB 接続確認
  コマンド: psql -h $DB_HOST -U $DB_USER -d $DB_NAME -c "SELECT COUNT(*) FROM consultation_steps;"
  期待値: count が表示される（例: 2）
```

### **【06:30】 ログ監視スタート**

```
□ ログファイルが作成されているか確認
  コマンド: ls -lh /var/log/enlife_webhook.log
  期待値: ファイルサイズが増加している
  
□ ログをリアルタイム監視開始
  コマンド: tail -f /var/log/enlife_webhook.log
  期待値: "INFO" ログが流れている
  
□ 監視スクリプトで統計情報確認
  コマンド: python /home/enlife/app/implementation/04_monitoring_script.py
  期待値: "✅ 異常なし - すべてのメトリクスが正常"
```

### **【06:45】 LINE Webhook テスト**

```
□ LINE Business Center で Webhook テスト実行
  LINE Manager → 設定 → Webhook → テスト
  期待値: "Webhook テストに成功しました"
  
□ ログで Webhook 受信を確認
  コマンド: tail /var/log/enlife_webhook.log | grep webhook
  期待値: Webhook 受信ログが表示される
```

---

## 🚨 トラブル対応フロー

### **エラーが発生した場合**

```
【Step 1: エラーの特定】

A) "DB接続失敗" エラーの場合
   → DB_HOST、DB_USER、DB_PASSWORD を再確認
   → PostgreSQL が起動しているか確認: pg_isready -h $DB_HOST
   → ファイアウォール設定確認: telnet $DB_HOST 5432

B) "ポート 5000 が使用中" エラーの場合
   → pkill -f line_webhook で既存プロセス停止
   → sleep 2 で 2秒待機
   → 再度起動を試みる

C) "LINE Webhook テスト失敗" の場合
   → LINE Business Center で Webhook URL を再確認
   → https://api.enlife.jp/webhook が正しく入力されているか確認
   → サーバーのファイアウォール設定確認

【Step 2: ロールバック】

エラーが解決しない場合、以下の手順でロールバック:

1. Flask サーバーを停止
   pkill -f line_webhook

2. バックアップから復元
   cp /home/enlife/app/.env.backup.20261222 /home/enlife/app/.env

3. DB をロールバック
   psql -h $DB_HOST -U $DB_USER -d $DB_NAME -c "DROP TABLE consultation_steps;"

4. Claude チャットで報告
   「デプロイメント失敗。ロールバック完了。サポート依頼」
```

---

## 📋 デプロイメント完了サイン

以下が**すべて**完了したら本番稼働確定：

```
✅ Step 1-5 がすべて完了
✅ ヘルスチェック: {"status":"healthy"}
✅ DB 接続確認: SELECT COUNT(*) が実行される
✅ ログが正常に記録されている
✅ LINE Webhook テスト: 成功
✅ 監視スクリプト実行結果: 異常なし
```

---

## 📞 緊急連絡先

```
技術サポート: Claude チャット
  → 本社 Claude チャットで即座にサポート

営業チーム: 長澤さん
  → テスト実施依頼

決裁者: 小柳さん
  → 最終確認・承認
```

---

**このチェックリストをプリントして、デプロイメント実行時に使用してください。**
