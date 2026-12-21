# LINE Bot 段階式フロー 技術仕様書 v1.0

**プロジェクト**: エンライフ SNS・顧客開拓 CRM  
**フロー名**: 相談申込フロー（段階式）  
**作成日**: 2026-12-21  
**実装期限**: 2026-12-22 朝〜昼  
**ステータス**: 🟢 開発着手準備完了

---

## システムアーキテクチャ

```
【ユーザー】LINE で「相談申込」クリック
   ↓
【LINE Messaging API】
   ↓
【Webhook Receiver】（エンライフ自社 API）
   ↓
【Step Manager】（consultation_steps テーブル）
   ↓
【KAKEHASHI API】自動作成
```

---

## テーブル設計

### consultation_steps テーブル

```sql
CREATE TABLE consultation_steps (
  step_id UUID PRIMARY KEY,
  line_user_id VARCHAR(100) NOT NULL,
  
  -- Step管理
  step_number INT NOT NULL (1=電話待機, 2=時間帯待機, 3=確認待機),
  
  -- ユーザー入力値
  phone_number VARCHAR(20),
  preferred_time_slot VARCHAR(20), -- '1' or '2' or '3' or '4'
  confirmation_yes_no BOOLEAN,
  
  -- タイムスタンプ
  created_at TIMESTAMP,
  updated_at TIMESTAMP,
  completed_at TIMESTAMP,
  
  -- ステータス
  status VARCHAR(20) DEFAULT 'pending' (pending / completed / cancelled),
  
  -- LINE連携
  line_message_id VARCHAR(100),
  
  INDEX(line_user_id, created_at)
);
```

---

## Webhook 処理フロー

### 【受信】Step 1: 電話番号入力

```
トリガー: ユーザーが LINE にテキスト入力
┌─────────────────────────────────┐
│ POST /webhook/consultation/step1 │
│ Body: {                          │
│   line_user_id: "U12345...",     │
│   user_text: "09012345678"       │
│ }                                │
└─────────────────────────────────┘
     ↓
┌─────────────────────────────────┐
│ バリデーション                   │
│ - 電話番号形式チェック           │
│   (09X-XXXX-XXXX など)         │
│ - 長さ: 10-11字                 │
└─────────────────────────────────┘
     ↓
✅ 正常系:
  - consultation_steps に保存
  - step_number = 2 に更新
  - LINE へ Step 2 メッセージ送信
  
❌ エラー系:
  - LINE へ「形式が違います」メッセージ
  - step_number = 1 のまま（再入力待機）
```

**Step 2 送信内容**:
```
「都合のよい時間帯は？」
1️⃣ 午前（9～12時）
2️⃣ 昼（12～15時）
3️⃣ 午後（15～18時）
4️⃣ いつでも可

📌 番号をタップしてください
```

---

### 【受信】Step 2: 時間帯選択

```
トリガー: ユーザーが LINE のボタン選択
┌─────────────────────────────────┐
│ POST /webhook/consultation/step2 │
│ Body: {                          │
│   line_user_id: "U12345...",     │
│   postback_data: "1" or "2"...   │
│   (or) user_text: "1" / "2" ...  │
│ }                                │
└─────────────────────────────────┘
     ↓
┌─────────────────────────────────┐
│ バリデーション                   │
│ - 1 / 2 / 3 / 4 いずれか        │
└─────────────────────────────────┘
     ↓
✅ 正常系:
  - consultation_steps に保存
  - step_number = 3 に更新
  - LINE へ Step 3（確認画面）送信
  
❌ エラー系:
  - LINE へ「選択肢から選んでください」
  - step_number = 2 のまま（再選択待機）
```

**Step 3 送信内容**:
```
「{名前}さん（{電話}）/ 希望時間 {時間帯}に折り返しさせていただきます。
よろしいですか？」

[Yes] [No]
```

**時間帯マッピング**:
```
1 → 午前（9～12時）
2 → 昼（12～15時）
3 → 午後（15～18時）
4 → いつでも可
```

---

### 【受信】Step 3: 最終確認

```
トリガー: ユーザーが Yes / No ボタン選択
┌─────────────────────────────────┐
│ POST /webhook/consultation/step3 │
│ Body: {                          │
│   line_user_id: "U12345...",     │
│   postback_data: "yes" or "no"   │
│ }                                │
└─────────────────────────────────┘
     ↓
✅ Yes の場合:
  - consultation_steps.status = 'completed'
  - 【KAKEHASHI API Call】
    POST /api/consultation/create
    {
      phone: {phone_number},
      preferred_time: {time_slot},
      line_user_id: {line_user_id},
      source: 'LINE_step_flow'
    }
  - LINE へ完了メッセージ送信
    「ありがとうございます！営業チームより間もなく折り返しさせていただきます」
  
❌ No の場合:
  - consultation_steps.status = 'cancelled'
  - consultation_steps.step_number = 1 にリセット
  - LINE へリスタートメッセージ
    「かしこまりました。またお気軽にお問い合わせください」
```

---

## エラーハンドリング

### Timeout 処理

| シナリオ | 待機時間 | 対応 |
|---|---|---|
| Step 1 未入力 | 24h | Reminder: 「お電話番号をお返信ください」 |
| Step 2 未選択 | 24h | Reminder: 「時間帯をお選びください」 |
| Step 3 無応答 | 24h | キャンセル・リスタート案内 |

### KAKEHASHI API 失敗

```
シナリオ: POST /api/consultation/create が 500 エラー

対応:
1. ユーザーへ: 「お電話でお問い合わせください」
2. 管理者へ: Slack alert
   「KAKEHASHI API エラー｜Line User: U12345...」
3. consultation_steps.status = 'kakehashi_error'
4. 管理者が手動で KAKEHASHI に作成
5. 後で LINE ユーザーへ確認メッセージ送信
```

---

## テスト項目

### 【正常系】

- [ ] Step 1: 電話番号「09012345678」入力 → Step 2 フロー送信確認
- [ ] Step 2: 時間帯「1」選択 → Step 3（確認画面）送信確認
- [ ] Step 2: 時間帯「2/3/4」すべてテスト
- [ ] Step 3: Yes クリック → KAKEHASHI に相談申込レコード自動作成確認
  - phone: 09012345678
  - time_slot: 1（午前）
  - line_user_id: 正しく記録されているか
- [ ] Step 3: No クリック → キャンセルメッセージ表示 / Step 1 リセット確認

### 【エラー系】

- [ ] Step 1: 形式エラー「abcd」入力 → エラーメッセージ + Step 1 再待機
- [ ] Step 1: 短すぎる「123」入力 → エラーメッセージ
- [ ] Step 2: 範囲外「5」入力 → エラーメッセージ + Step 2 再待機
- [ ] Step 1: 24h 以上入力なし → Reminder メッセージ送信確認

### 【KAKEHASHI 連携】

- [ ] Step 3 Yes 後、KAKEHASHI に相談申込レコード作成確認
- [ ] 電話番号・時間帯が正しく転送されているか
- [ ] 営業割当が自動でされているか（KAKEHASHI ルール確認）
- [ ] 折り返し予約カレンダーに反映されているか

---

## 実装工数

| 作業 | 工数 |
|---|---|
| Webhook エンドポイント開発（3つ） | 2h |
| consultation_steps テーブル作成 | 0.5h |
| バリデーション・エラーハンドリング | 1.5h |
| KAKEHASHI API 連携 | 1h |
| テスト実施 | 1.5h |
| **合計** | **6.5h** |

---

## 本番反映

**リリース日時**: 2026-12-22 15:00  
**フォールバック**: 旧フロー（リッチメニューボタン）に即座にロールバック可能  
**監視期間**: 1 週間（2026-12-22～12-29）

---

**実装責任者**: Claude  
**テスト担当**: 長澤さん（喜屋武菜々子EN）  
**リリース責任**: 上間さん
