-- consultation_steps テーブル作成スクリプト
-- エンライフ LINE 段階式相談申込フロー用

-- テーブルが存在したら削除（テスト用）
DROP TABLE IF EXISTS consultation_steps CASCADE;

-- テーブル作成
CREATE TABLE consultation_steps (
    step_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    line_user_id VARCHAR(100) NOT NULL,

    -- ステップ管理
    step_number INTEGER NOT NULL DEFAULT 1
        CHECK (step_number IN (1, 2, 3, 0)), -- 0 = completed

    -- ユーザー入力値
    phone_number VARCHAR(20),
    preferred_time_slot VARCHAR(20), -- '1' = 午前, '2' = 昼, '3' = 午後, '4' = いつでも可
    confirmation_yes_no BOOLEAN,

    -- タイムスタンプ
    created_at TIMESTAMP DEFAULT NOW(),
    updated_at TIMESTAMP DEFAULT NOW(),
    completed_at TIMESTAMP,

    -- ステータス
    status VARCHAR(20) DEFAULT 'pending'
        CHECK (status IN ('pending', 'completed', 'cancelled', 'kakehashi_error')),

    -- LINE 連携
    line_message_id VARCHAR(100),

    -- メタデータ
    error_message TEXT,
    retry_count INTEGER DEFAULT 0,

    -- インデックス
    INDEX idx_line_user_id (line_user_id),
    INDEX idx_created_at (created_at),
    UNIQUE KEY unique_active_step (line_user_id, step_number)
        WHERE status IN ('pending', 'kakehashi_error')
);

-- インデックス明示的作成
CREATE INDEX idx_consultation_steps_line_user_created
    ON consultation_steps(line_user_id, created_at DESC);

CREATE INDEX idx_consultation_steps_status
    ON consultation_steps(status, created_at DESC);

-- テーブルコメント
COMMENT ON TABLE consultation_steps IS 'LINE 段階式相談申込フロー - ステップ管理テーブル';
COMMENT ON COLUMN consultation_steps.step_number IS '1=電話待機, 2=時間帯待機, 3=確認待機, 0=完了';
COMMENT ON COLUMN consultation_steps.status IS 'pending=進行中, completed=完了, cancelled=キャンセル, kakehashi_error=API連携エラー';

-- トリガー: updated_at 自動更新
CREATE TRIGGER trigger_consultation_steps_updated_at
    BEFORE UPDATE ON consultation_steps
    FOR EACH ROW
    SET NEW.updated_at = NOW();

-- ストアドプロシージャ: 24h以上放置されたステップをタイムアウト処理
CREATE PROCEDURE mark_consultation_steps_timeout()
BEGIN
    UPDATE consultation_steps
    SET status = 'cancelled'
    WHERE status = 'pending'
      AND updated_at < DATE_SUB(NOW(), INTERVAL 24 HOUR);
END;

-- テスト用ダミーレコード挿入（開発環境のみ）
INSERT INTO consultation_steps
(line_user_id, step_number, phone_number, preferred_time_slot, status, created_at)
VALUES
('U1234567890abcdef1234567890abcdef', 1, NULL, NULL, 'pending', NOW());

COMMIT;
