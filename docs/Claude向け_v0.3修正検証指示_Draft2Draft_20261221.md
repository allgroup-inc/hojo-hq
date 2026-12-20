# 【Claude向け実行指示】Draft v0.2 → v0.3 技術論理監査・修正案作成
**対象**: エンライフ SNS・顧客開拓完全再設計プロジェクト（Draft v0.2 → v0.3）  
**実行者**: Claude（技術論理・データ整合性監査）  
**返却期限**: 本番着手前  
**決定権**: 代表・関係者（提案段階）  

---

## 📋 【速報】Gemini検証から逆流した重大指摘5個

### 🔴 【最優先】1. LINE配信費の桁ズレ
**問題箇所**:
```
§P1費用見積: 月¥200,000（月200万通）
§P3計測検査: 月100万通 × ¥0.00015 = ¥150/月
§季節カレンダー: 月¥25-80K
§逆算例（本文）: 月¥500K

すべて矛盾
```

**v0.3での対応**:
1. 単一定義表（SSOT）を P1冒頭に配置
2. `【参照テーブル】LINE配信費 単一定義`
3. 以下を記入欄に統一:
   ```
   LINE登録者数: [TBD ← kakei-crm実績値Q2]
   月間配信回数: [TBD ← 推測/実績確認]
   単価/通: [TBD ← 契約内容確認]
   月額LINE費 = MAX(MIN_TIER, 登録者 × 配信回 × 単価)
   
   現状推測: ¥150-600/月（要確認）
   ```
4. 3年TCO・季節カレンダー・損益分岐例 → すべてこの定義を参照

---

### 🔴 【最優先】2. 月間SNS広告費の前提矛盾
**問題箇所**:
```
§3年TCO A案: 月¥160,000
§3年TCO B案: 月¥110,000
§3年TCO C案: 月¥95,000
§季節カレンダー: 月¥25-80K（基準¥50K）
§ヒアリングQ8: 「月¥50-100万」
§逆算例: 月¥500K

乖離: 20倍以上
```

**v0.3での対応**:
```
【参照テーブル】SNS広告費 単一定義

年間予算（基準）: [TBD ← kakei-crm実績値Q8]
月間平均: 年間 ÷ 12 = ¥XXK/月
季節倍率:
  - 低オフシーズン: 月平均 × 0.5
  - 通常月: 月平均 × 1.0
  - 需要ピーク月（3-4月・7月・12月）: 月平均 × 1.5-2.0

例: 年間予算 ¥600K なら
  月平均 ¥50K
  オフ ¥25K / 通常 ¥50K / ピーク ¥75-100K
```

---

### 🔴 【最優先】3. 70%/30%手数料配分の根拠が未確定
**問題箇所**:
```
§P3収益構造: 「保険代理店 70% / エンライフ 30%」と記載のみ

根拠が一切ない
```

**v0.3での対応**:
```
【参照テーブル】手数料配分 単一定義

対象契約先: [TBD ← 代理店契約書確認]
配分比率（初年度）: [TBD ← 契約書 確認]
  - 保険代理店: XX%
  - エンライフ: XX%

配分比率（Year 2以降）: [TBD ← 継続手数料規程確認]
  - 保険代理店: XX%
  - エンライフ: XX%

商品別変動: [TBD ← 火災/生命/その他]
解約・返戻時: [TBD ← 返戻金配分ルール]

現状推測: 70%/30% ← 未確定
```

---

### 🔴 【最優先】4. LINE自動フロー内のgBizID文脈混入
**問題箇所**:
```
§P2 LINE自動フロー Day 10:
「書類の準備は進みましたか？まずは無料相談で確認しましょう」
「書類準備に7-11日」「gBizID」

家計相談に無関係
```

**v0.3での対応**:
```
【修正】Day X フロー テンプレート全面置換

Day 0: 「いらっしゃいませ。3つの質問で、あなたの改善ポイントが分かります」
       + 「15分無料 / 売り込みなし / 秘密厳守」明示

Day 2: 診断結果 + 「今すぐやらなくていいこと」（信頼獲得）

Day 5: 家族構成別の失敗事例（重複加入・特約過多）

Day 10: ⭐️【gBizID削除】
        「保障と家計のバランスはいかがですか？」
        「短時間ヒアリング（15分）で優先順位をお伝えします」
        + 日程選択枠（15分/30分）
        + 「証券写メ送付OK」

Day 15/21/30: 売り込みではなく季節トピック / Q&Aアーカイブ
```

**理由**: 補助金（gBizID）と家計相談は全く別ドメイン

---

### 🔴 【最優先】5. 営業SLA・法令確認の欠落
**問題箇所**:
```
§P3保全フロー: 月別接点は定義されているが、
  - 相談申込→初回連絡の所要時間: 未定義
  - 初回連絡→初面談までのSLA: 未定義
  - 成約率の目標: 未定義
  - 法令チェック（保険業法・景表法）: 未実施
```

**v0.3での対応**:
```
【追加セクション】営業SLA・法令基準

## 相談申込→成約のSLA定義

応募受付後:
  - 初回連絡（LINE返信 or 架電）: 5分以内
  - 初面談予約日時提示: 当日中（平日 / 翌営業日）
  - 初面談実施: 予約から3営業日以内
  - 初面談→成約面談: 2週間以内（標準）

成約率・品質指標:
  - 相談申込→成約率: 50%以上（目標）
  - Net Promoter Score（NPS）: 50以上（相談満足度）
  - 初回連絡までの平均時間: 月次ダッシュボード監視

## 事前ヒアリング標準項目（営業が確認すべき）
  1. 相談者属性（年齢・家族構成・職業）
  2. 保障状況（生命/火災/共済の有無・加入年）
  3. 相談の緊急度（今すぐ / 3ヶ月以内 / 情報収集）
  4. 相談テーマ（教育費・住宅費・ライフプラン・保障棚卸し・相続対策）

## 法令・コンプライアンス確認（本番投入前）
  ⚠️ 保険業法上の募集規制
      → 「誰が勧誘者」か明記し、個人営業か法人か確定
      → 代理店契約との関係を法務確認
  
  ⚠️ 景表法（大げさな訴求）
      → 「月◎万円削減」等の具体数字の根拠を提示
      → LINE配信文案のコンプライアンスレビュー
  
  ⚠️ 保険各社のガイドライン
      → 契約先保険会社へ「代理店マーケティング」ルール確認
      → Instagram/Facebook ポリシーの金融広告ルール確認
  
  ⚠️ 紹介施策の価値提供
      → 金銭インセンティブではなく以下に寄せる
      → 「家族分の保障マップ作成」（無料）/ 「ライフイベント別チェックシート」

```

---

## 🎯 【必須タスク1】数値・計算ロジックの単一ソース化（SSOT）設計

### **矛盾抽出マトリクス**

| 項目 | 該当箇所 | 現状値 | 論理的欠陥 | v0.3修正案 |
|---|---|---|---|---|
| **LINE配信単価** | P1費用 / P3計測 / 季節カレンダー / 逆算例 | ¥0.10/通 vs ¥0.00015/通 vs ¥25-80K vs ¥500K | 20倍以上の乖離。単価・通数・月額が未確定のまま計算 | 【参照テーブル】LINE配信費 単一定義 → すべてここを参照 |
| **月間広告費** | 3案TCO / 季節カレンダー / Q8 / 逆算例 | 月¥50K vs ¥25-80K vs ¥50-100万 vs ¥500K | 最大20倍の乖離。年間予算が未確定 | 【参照テーブル】SNS広告費 単一定義 → 年間予算[TBD]から逆算 |
| **70%/30%配分** | P3収益構造 | 「70% / 30%」のみ記載 | 根拠が一切ない。商品別・初年度・継続年での変動が不明 | 【参照テーブル】手数料配分 単一定義 → 契約書から[TBD]確認 |
| **LTV・解約率** | P3 / 採算分岐 / テンプレート例 | 未確定のまま「必要成約11件/月」を例示 | 1件あたり手数料 × エンライフ取分 × 継続率80%（仮定）が未確定 | 【参照テーブル】顧客LTV 単一定義 → kakei-crm実績値Q7から確定 |
| **成約単価** | テンプレート例 / v0.1比較 | IG 34成約/342登録 vs 全体 18成約/2,345登録 | 成約率12倍の乖離。ベースが何かが不明 | テンプレート例 → kakei-crm実績値（過去6月IG成約率）に置き換え |

### **v0.3で追加する「参照テーブル」セクション（P1冒頭）**

```markdown
---
## 【P0.5：単一ソース定義（SSOT）】

このドキュメント内のすべての計算・集計・シミュレーションは、
以下の「参照テーブル」から値を引用します。
値に [TBD] タグがある場合、kakei-crm ヒアリング実績値が返却されるまで、
該当ドキュメント箇所は暫定値（灰色表示）のままです。

### 【参照テーブル】LINE配信費 単一定義
| 項目 | 値 | ステータス |
|---|---|---|
| LINE登録者数 | [TBD] | 要確認: kakei-crm Q2 |
| 月間配信回数 | [TBD] | 要確認: 実績確認 |
| 単価/通 | [TBD] | 要確認: LINE料金体系 |
| **月額LINE費** | MAX(MIN_TIER, 登録者 × 配信回 × 単価) | 計算式 |
| 現状推測 | ¥150-600/月 | 暫定（灰色） |

**使用箇所**:
- P1費用見積（3案TCO）
- P3季節カレンダー
- P3採算分岐例
- 月次ダッシュボード契約

---

### 【参照テーブル】SNS広告費 単一定義
| 項目 | 値 | ステータス |
|---|---|---|
| 年間予算（実績ベース） | [TBD] | 要確認: kakei-crm Q8 |
| 月間平均 | 年間 ÷ 12 | 計算式 |
| **オフシーズン倍率** | ×0.5 | 月平均 ×0.5 |
| **通常月倍率** | ×1.0 | 月平均 ×1.0 |
| **ピーク月倍率** | ×1.5-2.0 | 3-4月・7月・12月 |

**使用箇所**:
- P1費用見積（3案TCO）
- P3季節カレンダー
- P3採算分岐例
- 月次ダッシュボード契約

---

### 【参照テーブル】手数料配分 単一定義
| 項目 | 値 | ステータス |
|---|---|---|
| 配分（初年度） | [TBD] | 要確認: 代理店契約書 |
| 配分（Year 2+） | [TBD] | 要確認: 継続手数料規程 |
| 商品別変動 | [TBD] | 要確認: 火災/生命/その他 |
| **LTV（3年初期手数料合計）** | [TBD] | 要確認: kakei-crm Q7 |

**使用箇所**:
- P3収益構造
- P3採算分岐（必要成約数の逆算）
- LTV / CPA 比率シミュレーション

---

### 【参照テーブル】顧客成約単価 単一定義
| 項目 | 値 | ステータス |
|---|---|---|
| 1件成約初期手数料 | [TBD] | 要確認: kakei-crm Q5 |
| エンライフ取分率 | [TBD] | 要確認: kakei-crm Q6 |
| **エンライフ1件あたり手数料** | 初期手数料 × 取分率 | 計算式 |
| Year 2-3継続率 | [TBD] | 要確認: kakei-crm実績 |
| **LTV（3年合計）** | 初年度 + Year2 + Year3 | 計算式 |

**使用箇所**:
- P3採算分岐（必要成約数）
- LTV / CPA シミュレーション
- ビジネス効果再評価

---

### 【参照テーブル】チャネル別成約率 単一定義
| チャネル | 月間登録 | 月間成約 | **成約率** | サンプルサイズ | 信頼度 |
|---|---|---|---|---|---|
| **Instagram** | [TBD] | [TBD] | [TBD] | N≥50? | ⚠️ 要確認 |
| **Facebook** | [TBD] | [TBD] | [TBD] | N≥50? | ⚠️ 要確認 |
| **YouTube** | [TBD] | [TBD] | [TBD] | N≥50? | ⚠️ 要確認 |
| **TikTok** | [TBD] | [TBD] | [TBD] | N<50? | ⚠️ 計測困難 |
| **LINE紹介** | [TBD] | [TBD] | [TBD] | N≥50? | ⚠️ 要確認 |
| **直接流入** | [TBD] | [TBD] | [TBD] | N≥50? | ⚠️ 要確認 |

**使用箇所**:
- P2 SNS流入経路追跡（テンプレート例）
- P3季節性カレンダー（月別成約率ピーク）
- 広告予算配分最適化
- 月次ダッシュボード計測

---

### 【参照テーブル】月間固定費 単一定義
| 項目 | 月額 | ステータス |
|---|---|---|
| CRM・API・外部SaaS | [TBD] | 要確認: kakei-crm Q9 |
| 人件費（データ分析＋LINE管理） | ¥150,000 | 仮定（案件別） |
| その他運用費 | [TBD] | 要確認: 実績確認 |
| **月間固定費合計** | 合計 | 計算式 |

**使用箇所**:
- P3採算分岐（必要成約数）
- LTV / CPA 効率判定

---
```

---

## 🎯 【必須タスク2】ID・異常系・マルチタッチ帰属の論理監査

### **スキーマ・異常系パッチ案**

#### **【修正】主キー・外部キー設計**

```sql
【現行】
flow_tracking (PK: flow_id)
line_registration (PK: line_user_id)
customer_master (PK: customer_id)
contact_history (PK: contact_id)

【問題】
- flow_tracking と line_registration の N:1 関係が明示的でない
- customer_master と line_registration の N:N 関係（複数電話・複数LINE）
  が「追跡可能な状態」になっていない

【v0.3修正案】
```

```sql
-- 修正1: flow_tracking のスコープ明確化
CREATE TABLE flow_tracking (
  flow_id UUID PRIMARY KEY,
  campaign_name VARCHAR(100),
  channel VARCHAR(20) CHECK (channel IN ('instagram','facebook','youtube','tiktok','line_referral','direct')),
  utm_source VARCHAR(50),
  utm_medium VARCHAR(50),
  utm_campaign VARCHAR(100),
  created_at TIMESTAMP,
  flow_counts INT DEFAULT 0,
  -- ↑ このフロー経由の累積LINE登録数
  
  UNIQUE(utm_source, utm_medium, utm_campaign) -- 同一キャンペーン重複排除
);

-- 修正2: line_registration の複数登録対応
CREATE TABLE line_registration (
  line_registration_id UUID PRIMARY KEY,  -- ← 新規（Webhook/登録イベントのユニークID）
  line_user_id VARCHAR(100) NOT NULL,    -- ← LINE固有ID（複数登録可）
  flow_id UUID NOT NULL,
  
  FOREIGN KEY (flow_id) REFERENCES flow_tracking(flow_id),
  
  registered_at TIMESTAMP,
  phone_number VARCHAR(20),              -- ← 本人確認時に入力
  customer_id UUID,                      -- ← 本人確認時に紐付け
  blocked_at TIMESTAMP,                  -- ← ブロック検知時刻
  unsubscribed_at TIMESTAMP,
  
  -- 重複排除: 同じ line_user_id で 1秒以内の登録は無視
  UNIQUE(line_user_id, DATE(registered_at), HOUR(registered_at), MINUTE(registered_at))
);

-- 修正3: customer_master の複数ライン対応
CREATE TABLE customer_master (
  customer_id UUID PRIMARY KEY,
  phone_number VARCHAR(20) NOT NULL,
  email VARCHAR(100),
  
  -- ↓ 複数LINE登録対応（配列 or 複数行？設計）
  line_user_ids TEXT[],  -- PostgreSQL: ARRAY型 / MySQL: JSON配列
  
  instagram_account VARCHAR(100),
  tiktok_account VARCHAR(100),
  
  first_line_registration_id UUID,       -- ← 初回登録（複数LINE中の最初）
  first_flow_id UUID,
  
  created_at TIMESTAMP,  -- 本人確認日
  
  UNIQUE(phone_number)  -- 1つの電話=1顧客（例外: 家族共有時の対応ルール別途定義）
);

-- 修正4: contact_history（マルチタッチ）
CREATE TABLE contact_history (
  contact_id UUID PRIMARY KEY,
  customer_id UUID NOT NULL,
  
  FOREIGN KEY (customer_id) REFERENCES customer_master(customer_id),
  
  line_user_id VARCHAR(100),             -- ← 追跡用
  first_flow_id UUID,                    -- ← 初回流入経路
  
  channel_sequence JSON,                 -- ← {"channels": ["instagram","tiktok","line"], "dates": [...]}
  first_touch_channel VARCHAR(20),
  last_touch_channel VARCHAR(20),
  
  first_touch_at TIMESTAMP,
  last_contact_at TIMESTAMP,
  
  -- ↓ 複数ファネル段階の日時記録
  line_registration_at TIMESTAMP,
  consultation_applied_at TIMESTAMP,
  consultation_completed_at TIMESTAMP,
  contract_signed_at TIMESTAMP,
  
  INDEX(customer_id, last_contact_at)
);
```

---

#### **【修正】異常系1-10の対応ロジック明文化**

**異常1: 同一電話複数顧客**
```sql
-- 検出クエリ:
SELECT phone_number, COUNT(*) 
FROM customer_master 
GROUP BY phone_number HAVING COUNT(*) > 1;

-- 対応ロジック:
-- 1. phone_number に UNIQUE制約をつけない（複数登録許可）
-- 2. 相談申込時に「本人確認」を再実施
-- 3. 相談者の属性（役職・給与・扶養親族数）で既登録者と区別
-- 4. 同一household_idを作成し、家族グループとして追跡
```

**異常2: 同一人物が複数電話**
```sql
-- 検出クエリ:
SELECT line_user_id, COUNT(DISTINCT phone_number)
FROM line_registration r 
JOIN customer_master c ON c.line_user_ids @> ARRAY[r.line_user_id]
GROUP BY line_user_id HAVING COUNT(DISTINCT phone_number) > 1;

-- 対応ロジック:
-- 1. line_user_id を主キーに、phone_number はサブ情報
-- 2. 相談申込時に「主の連絡先はどちらか？」を確認
-- 3. 統計時は line_user_id でユニーク化（複数電話は1人として集計）
-- 4. marketing_link に「preferred_phone」フラグを持たせ、折り返し優先順位を設定
```

**異常3: LINEの再登録（ブロック後復帰）**
```sql
-- 検出クエリ:
SELECT line_user_id, COUNT(*)
FROM line_registration
GROUP BY line_user_id HAVING COUNT(*) > 1;

-- 対応ロジック:
-- 1. 旧 line_registration.blocked_at != NULL
-- 2. 新 line_registration.registered_at > 旧.blocked_at
-- 3. 新レコード作成（NEW line_registration_id）
-- 4. customer_master.line_user_ids に新 line_user_id 追加
-- 5. 配信停止復帰フロー自動トリガー
--    Day 0: 「復帰ウェルカム」
--    Day 2: 「前回からのお知らせ（2ヶ月分ダイジェスト）」
```

**異常4: 既存顧客による新規登録**
```sql
-- 検出クエリ:
SELECT DISTINCT c.customer_id, r.line_user_id
FROM line_registration r
JOIN customer_master c ON c.phone_number = r.phone_number
WHERE c.created_at < r.registered_at - INTERVAL 30 DAY;

-- 対応ロジック:
-- 1. 本人確認時に既存customer_idを検出
-- 2. 新 line_user_id を既存 customer_master.line_user_ids に追加
-- 3. 配信セグメント切り替え: 「既契約者」枠
-- 4. 追加商品提案フロー自動トリガー
--    Day 3: 「他のご家族向けご提案」
```

**異常5-10: 【省略】同様ロジック**

---

## 🎯 【必須タスク3】計測整合性チェック①-⑩の確定仕様

### **計測精査チェックリスト（v0.3で月次運用可能な形に）**

```
## 月次計測精査チェックリスト（機械実行版）

✅ ① LINE登録数の整合性
   式: SUM(流入経路別LINE登録) =? LINE_official_account.total_followers の月間増加
   許容誤差: ±5% (手動登録・削除を考慮)
   ステータス: ____ OK / ____ NG → alert
   備考: ___________________

✅ ② SNS別流入の合計性
   式: 流入元(IG+FB+YT+TikTok+直接) =? GA4.total_sessions
   許容誤差: ±10% (クローラー等ノイズ)
   ステータス: ____ OK / ____ NG → alert
   備考: ___________________

✅ ③ 相談申込の二重受付検出
   式: COUNT(DISTINCT consultation_id) =? SUM(consultation_count)
   許容誤差: 0 (絶対一致)
   ステータス: ____ OK / ____ NG → alert / review
   備考: 重複検出時は最初の1件を有効、2件目以降は「重複」ステータス

✅ ④ 成約の基幹システム連携
   式: contracts_in_CRM =? contracts_in_基幹システム
   許容誤差: 0% (絶対一致)
   ステータス: ____ OK / ____ NG → escalate
   備考: 不一致時は「契約ID」「署名日」で突合し、どちらが正か判定

✅ ⑤ 配信停止（ブロック）の一貫性
   式: blocked_in_CRM.count =? LINE_official.block_count
   許容誤差: ±3% (タイムラグ考慮)
   ステータス: ____ OK / ____ NG → alert
   備考: LINE側ブロックをCRM側に反映するバッチを日次実行

✅ ⑥ LINE配信数の月間集計
   式: SUM(day_count) = total_messages_sent
   許容誤差: 0% (日計を足すと月計になるはず)
   ステータス: ____ OK / ____ NG → alert
   備考: ___________________

✅ ⑦ 相談申込→面談までの日数分布
   式: AVG(consultation_to_meeting_days) の前月比 ±30% 以上の変動 → alert
   現在月: ___ 日 / 前月: ___ 日 / 変動率: ____%
   ステータス: ____ OK / ____ 要調査
   備考: 営業のボトルネック検出用

✅ ⑧ 成約率の月間変動監視
   式: 成約率（今月）が前月比 ±20% 以上変動 → alert
   今月成約率: ___% / 前月: ___% / 変動率: ____%
   ステータス: ____ OK / ____ 要調査
   備考: 施策変更・競合動向などを確認

✅ ⑨ CPA の月間精度
   式: CPA_monthly = SNS_spend ÷ contracts_monthly
       CPA_ytd = SUM(SNS_spend) ÷ SUM(contracts_ytd)
   許容誤差: monthly との乖離 ±15%
   今月CPA: ¥____ / YTD CPA: ¥____ / 乖離: ____%
   ステータス: ____ OK / ____ 要調査
   備考: ___________________

✅ ⑩ LTV 計算の一貫性
   式: 初期手数料の85%がYear 2に継続（通常仮定） → 実績値と比較
   仮定LTV: ¥____ / 実績LTV: ¥____ / 乖離: ____%
   許容誤差: ±10%
   ステータス: ____ OK / ____ 要調査
   備考: 解約率・継続率の前提が変わったかを確認
```

---

## 📋 【未確定事項一覧】

| # | 項目 | 確認先 | 優先度 | 期限 |
|---|---|---|---|---|
| **Q1** | LINE登録者数（現在） | kakei-crm | 🔴高 | 2026-12-23 |
| **Q2** | 月間LINE配信回数 | kakei-crm 実績 | 🔴高 | 2026-12-23 |
| **Q3** | SNS広告月予算（実績） | kakei-crm | 🔴高 | 2026-12-23 |
| **Q4** | 相談申込数（月平均） | kakei-crm | 🔴高 | 2026-12-23 |
| **Q5** | 1件成約初期手数料 | kakei-crm | 🔴高 | 2026-12-23 |
| **Q6** | エンライフ取分率 | 代理店契約書 | 🔴高 | 2026-12-24 |
| **Q7** | 顧客LTV（3年初期手数料） | kakei-crm 実績 | 🔴高 | 2026-12-23 |
| **Q8** | Line配信単価（1通いくら） | LINE公式料金体系 | 🔴高 | 2026-12-23 |
| **Q9** | 月間成約件数（過去12月） | kakei-crm | 🔴高 | 2026-12-23 |
| **Q10** | 月別成約率の季節パターン | kakei-crm 実績 | 🟡中 | 2026-12-24 |
| **Q11** | 相談申込→成約率 | kakei-crm | 🟡中 | 2026-12-24 |
| **法務1** | 70%/30%配分の契約根拠 | 代理店契約書 | 🔴高 | 2026-12-25 |
| **法務2** | 保険業法上の募集人確認 | 守り部 / 法務 | 🔴高 | 2026-12-25 |
| **法務3** | LINE配信文案のコンプライアンス | 守り部 / 法務 | 🟡中 | 2026-12-25 |
| **技術1** | C案 API監視・スキーマ保守ルール | 技術チーム | 🟡中 | 2027-01-05 |

---

## ✅ 【返却メモ】Claude → v0.3 修正・検証案

以下を Claude に返却してください：

```
【Gemini検証結果の逆流】Draft v0.2 → v0.3

## 重大指摘5個
1. LINE配信費の桁ズレ（¥200,000 vs ¥150）→ SSOT 参照テーブル設計
2. 月間広告費の前提矛盾（月¥25K-¥500K乖離）→ SSOT 参照テーブル設計  
3. 70%/30%配分の根拠不明 → kakei-crm 契約書確認待ち
4. gBizID文脈混入 → Day X フロー全面置換
5. 営業SLA・法令未確認 → 新セクション追加

## v0.3修正案の要点
- P0.5: 単一ソース定義（SSOT）参照テーブル追加
  → flow_tracking / line_registration / customer_master の主キー明確化
  → 異常系1-10の対応ロジック SQL化
  → 計測①-⑩の月次チェックリスト（機械実行可能な形）
  
- P2 LINE自動フロー: Day X テンプレート全面置換
  → gBizID削除 / 家計相談の心理ステップへ変更
  
- P3: 営業SLA・法令・コンプライアンス新セクション追加

## 未確定事項11+法務3
kakei-crm 返却待ち: Q1-Q11（2026-12-23）
法務確認待ち: 法務1-3（2026-12-25）

以上を反映して、v0.3修正案を作成してください。
```

---

**このメモは Claude へコピペで使用可能です** ✨
