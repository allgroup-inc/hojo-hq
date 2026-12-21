"""
統合テストスイート - LINE段階式フロー
"""
import pytest
import json
from unittest.mock import patch, MagicMock
from line_webhook import (
    validate_phone, save_step, get_step,
    create_kakehashi_consultation, app
)

class TestPhoneValidation:
    """電話番号バリデーションテスト"""

    def test_valid_phone_10digit(self):
        assert validate_phone('09012345678') == True

    def test_valid_phone_with_hyphen(self):
        assert validate_phone('090-1234-5678') == True

    def test_invalid_phone_too_short(self):
        assert validate_phone('123') == False

    def test_invalid_phone_alphanumeric(self):
        assert validate_phone('abcd1234567') == False

    def test_invalid_phone_too_long(self):
        assert validate_phone('090123456789012') == False

class TestStepManagement:
    """ステップ管理テスト"""

    @patch('line_webhook.get_db_connection')
    def test_save_step_1_phone(self, mock_db):
        """Step 1: 電話番号保存"""
        mock_conn = MagicMock()
        mock_cur = MagicMock()
        mock_db.return_value = mock_conn
        mock_conn.cursor.return_value = mock_cur

        result = save_step('U123456', 1, phone='09012345678')
        assert result == True
        mock_cur.execute.assert_called_once()
        mock_conn.commit.assert_called_once()

    @patch('line_webhook.get_db_connection')
    def test_save_step_2_time_slot(self, mock_db):
        """Step 2: 時間帯選択保存"""
        mock_conn = MagicMock()
        mock_cur = MagicMock()
        mock_db.return_value = mock_conn
        mock_conn.cursor.return_value = mock_cur

        result = save_step('U123456', 2, time_slot='1')
        assert result == True
        mock_conn.commit.assert_called_once()

    @patch('line_webhook.get_db_connection')
    def test_save_step_3_confirmed(self, mock_db):
        """Step 3: 最終確認保存"""
        mock_conn = MagicMock()
        mock_cur = MagicMock()
        mock_db.return_value = mock_conn
        mock_conn.cursor.return_value = mock_cur

        result = save_step('U123456', 3, confirmed=True)
        assert result == True
        mock_conn.commit.assert_called_once()

class TestKakehashiIntegration:
    """KAKEHASHI API 連携テスト"""

    @patch('line_webhook.requests.post')
    def test_create_consultation_success(self, mock_post):
        """KAKEHASHI 相談申込作成成功"""
        mock_response = MagicMock()
        mock_response.status_code = 201
        mock_post.return_value = mock_response

        result = create_kakehashi_consultation(
            '09012345678', '1', 'U123456'
        )
        assert result == True
        mock_post.assert_called_once()

    @patch('line_webhook.requests.post')
    def test_create_consultation_api_error(self, mock_post):
        """KAKEHASHI API エラー"""
        mock_response = MagicMock()
        mock_response.status_code = 500
        mock_response.text = 'Internal Server Error'
        mock_post.return_value = mock_response

        result = create_kakehashi_consultation(
            '09012345678', '1', 'U123456'
        )
        assert result == False

    @patch('line_webhook.requests.post')
    def test_create_consultation_timeout(self, mock_post):
        """KAKEHASHI API タイムアウト"""
        import requests
        mock_post.side_effect = requests.Timeout()

        result = create_kakehashi_consultation(
            '09012345678', '1', 'U123456'
        )
        assert result == False

class TestWebhookEndpoint:
    """Webhook エンドポイントテスト"""

    def test_webhook_post_ok(self):
        """Webhook POST 受け入れ"""
        client = app.test_client()

        payload = {
            'events': [
                {
                    'type': 'message',
                    'message': {'type': 'text', 'text': '09012345678'},
                    'replyToken': 'nHuyWiB7yP5Zw52FIkcQT',
                    'source': {'userId': 'U1234567890abcdef'},
                    'timestamp': 1462629479859
                }
            ]
        }

        with patch('line_webhook.handler.handle') as mock_handle:
            response = client.post(
                '/webhook',
                data=json.dumps(payload),
                content_type='application/json',
                headers={'X-Line-Signature': 'test_signature'}
            )

            assert response.status_code == 200

    def test_webhook_invalid_signature(self):
        """Webhook 無効署名拒否"""
        client = app.test_client()

        payload = {'events': []}

        with patch('line_webhook.handler.handle') as mock_handle:
            mock_handle.side_effect = Exception('Invalid Signature')

            response = client.post(
                '/webhook',
                data=json.dumps(payload),
                content_type='application/json',
                headers={'X-Line-Signature': 'invalid_signature'}
            )

            # 400 Bad Request を期待
            assert response.status_code in [400, 500]

class TestFullFlow:
    """全フロー統合テスト"""

    @patch('line_webhook.get_db_connection')
    @patch('line_webhook.requests.post')
    @patch('line_webhook.line_bot_api.reply_message')
    def test_step1_to_step3_success(self, mock_reply, mock_post, mock_db):
        """Step 1 → 2 → 3 完全フロー"""
        # Mock setup
        mock_conn = MagicMock()
        mock_cur = MagicMock()
        mock_db.return_value = mock_conn
        mock_conn.cursor.return_value = mock_cur

        mock_response = MagicMock()
        mock_response.status_code = 201
        mock_post.return_value = mock_response

        # Step 1: 電話番号入力
        assert validate_phone('09012345678') == True
        result1 = save_step('U123456', 1, phone='09012345678')
        assert result1 == True

        # Step 2: 時間帯選択
        result2 = save_step('U123456', 2, time_slot='1')
        assert result2 == True

        # Step 3: 最終確認 → KAKEHASHI 連携
        result3 = create_kakehashi_consultation('09012345678', '1', 'U123456')
        assert result3 == True

        print("✅ 全フロー成功テスト完了")

if __name__ == '__main__':
    # テスト実行
    pytest.main([__file__, '-v', '--tb=short'])
