"""
LINE Webhook Handler - エンライフ相談申込フロー段階式
"""
import os
import json
import uuid
from datetime import datetime
from flask import Flask, request, abort
from linebot import LineBotApi, WebhookHandler
from linebot.exceptions import InvalidSignatureError
from linebot.models import (
    MessageEvent, TextMessage, PostbackEvent,
    TextSendMessage, ButtonsTemplate, MessageAction,
    TemplateSendMessage, URIAction
)
import psycopg2
from psycopg2.extras import RealDictCursor

app = Flask(__name__)

LINE_CHANNEL_ACCESS_TOKEN = os.getenv('LINE_CHANNEL_ACCESS_TOKEN')
LINE_CHANNEL_SECRET = os.getenv('LINE_CHANNEL_SECRET')
KAKEHASHI_API_URL = os.getenv('KAKEHASHI_API_URL')
KAKEHASHI_API_KEY = os.getenv('KAKEHASHI_API_KEY')
DB_HOST = os.getenv('DB_HOST', 'localhost')
DB_NAME = os.getenv('DB_NAME', 'enlife_crm')
DB_USER = os.getenv('DB_USER', 'postgres')
DB_PASSWORD = os.getenv('DB_PASSWORD')

line_bot_api = LineBotApi(LINE_CHANNEL_ACCESS_TOKEN)
handler = WebhookHandler(LINE_CHANNEL_SECRET)

def get_db_connection():
    return psycopg2.connect(
        host=DB_HOST,
        database=DB_NAME,
        user=DB_USER,
        password=DB_PASSWORD
    )

def validate_phone(phone):
    """電話番号形式検証（09X-XXXX-XXXX など）"""
    phone_clean = phone.replace('-', '')
    if len(phone_clean) < 10 or len(phone_clean) > 11:
        return False
    if not phone_clean.isdigit():
        return False
    return True

def save_step(line_user_id, step_number, phone=None, time_slot=None, confirmed=None):
    """ステップ情報を consultation_steps に保存"""
    conn = get_db_connection()
    cur = conn.cursor()

    try:
        step_id = str(uuid.uuid4())

        cur.execute("""
            INSERT INTO consultation_steps
            (step_id, line_user_id, step_number, phone_number, preferred_time_slot,
             confirmation_yes_no, created_at, updated_at, status)
            VALUES (%s, %s, %s, %s, %s, %s, NOW(), NOW(), %s)
            ON CONFLICT (line_user_id) DO UPDATE SET
                step_number = EXCLUDED.step_number,
                phone_number = COALESCE(EXCLUDED.phone_number, consultation_steps.phone_number),
                preferred_time_slot = COALESCE(EXCLUDED.preferred_time_slot, consultation_steps.preferred_time_slot),
                confirmation_yes_no = COALESCE(EXCLUDED.confirmation_yes_no, consultation_steps.confirmation_yes_no),
                updated_at = NOW()
        """, (step_id, line_user_id, step_number, phone, time_slot, confirmed, 'pending'))

        conn.commit()
        return True
    except Exception as e:
        print(f"DB Error: {e}")
        conn.rollback()
        return False
    finally:
        cur.close()
        conn.close()

def get_step(line_user_id):
    """現在のステップ情報を取得"""
    conn = get_db_connection()
    cur = conn.cursor(cursor_factory=RealDictCursor)

    try:
        cur.execute("""
            SELECT * FROM consultation_steps
            WHERE line_user_id = %s
            ORDER BY created_at DESC LIMIT 1
        """, (line_user_id,))

        result = cur.fetchone()
        return result
    except Exception as e:
        print(f"DB Error: {e}")
        return None
    finally:
        cur.close()
        conn.close()

def create_kakehashi_consultation(phone, time_slot, line_user_id):
    """KAKEHASHI に相談申込レコードを作成"""
    import requests

    time_slot_map = {
        '1': '午前（9～12時）',
        '2': '昼（12～15時）',
        '3': '午後（15～18時）',
        '4': 'いつでも可'
    }

    payload = {
        'phone_number': phone,
        'preferred_time_slot': time_slot_map.get(time_slot, 'いつでも可'),
        'line_user_id': line_user_id,
        'source': 'LINE_step_flow',
        'created_at': datetime.now().isoformat()
    }

    try:
        response = requests.post(
            f"{KAKEHASHI_API_URL}/api/consultation/create",
            json=payload,
            headers={'Authorization': f'Bearer {KAKEHASHI_API_KEY}'},
            timeout=10
        )

        if response.status_code == 201:
            return True
        else:
            print(f"KAKEHASHI API Error: {response.status_code} {response.text}")
            return False
    except Exception as e:
        print(f"KAKEHASHI API Exception: {e}")
        return False

@app.route('/webhook', methods=['POST'])
def webhook():
    """LINE Webhook エンドポイント"""
    signature = request.headers.get('X-Line-Signature')
    body = request.get_data(as_text=True)

    try:
        handler.handle(body, signature)
    except InvalidSignatureError:
        abort(400)

    return 'OK', 200

@handler.add(MessageEvent, message=TextMessage)
def handle_text_message(event):
    """テキストメッセージハンドラー（Step 1: 電話番号入力）"""
    line_user_id = event.source.user_id
    text = event.message.text.strip()

    step = get_step(line_user_id)
    current_step = step['step_number'] if step else 1

    if current_step == 1:
        # Step 1: 電話番号検証
        if not validate_phone(text):
            line_bot_api.reply_message(
                event.reply_token,
                TextSendMessage(text='電話番号の形式が違うようです。もう一度お願いします。\n例：09012345678')
            )
            return

        # 電話番号保存・Step 2 へ
        save_step(line_user_id, 2, phone=text)

        line_bot_api.reply_message(
            event.reply_token,
            TemplateSendMessage(
                alt_text='都合のよい時間帯は？',
                template=ButtonsTemplate(
                    text='都合のよい時間帯は？',
                    actions=[
                        MessageAction(label='午前（9～12時）', text='1'),
                        MessageAction(label='昼（12～15時）', text='2'),
                        MessageAction(label='午後（15～18時）', text='3'),
                        MessageAction(label='いつでも可', text='4')
                    ]
                )
            )
        )

    elif current_step == 2:
        # Step 2: 時間帯選択（テキスト入力対応）
        if text in ['1', '2', '3', '4']:
            step = get_step(line_user_id)
            phone = step['phone_number']

            time_slot_map = {
                '1': '午前（9～12時）',
                '2': '昼（12～15時）',
                '3': '午後（15～18時）',
                '4': 'いつでも可'
            }

            # Step 3 へ
            save_step(line_user_id, 3, time_slot=text)

            line_bot_api.reply_message(
                event.reply_token,
                TemplateSendMessage(
                    alt_text='確認してください',
                    template=ButtonsTemplate(
                        text=f'{phone}さん / 希望時間 {time_slot_map[text]}に折り返しさせていただきます。\nよろしいですか？',
                        actions=[
                            MessageAction(label='Yes', text='yes'),
                            MessageAction(label='No', text='no')
                        ]
                    )
                )
            )
        else:
            line_bot_api.reply_message(
                event.reply_token,
                TextSendMessage(text='1〜4の番号から選んでください。')
            )

@handler.add(PostbackEvent)
def handle_postback(event):
    """ポストバックイベントハンドラー（Step 2-3）"""
    line_user_id = event.source.user_id
    postback_data = event.postback.data

    step = get_step(line_user_id)
    current_step = step['step_number'] if step else 1

    if current_step == 2:
        # Step 2: 時間帯ボタン選択
        if postback_data in ['1', '2', '3', '4']:
            step = get_step(line_user_id)
            phone = step['phone_number']

            time_slot_map = {
                '1': '午前（9～12時）',
                '2': '昼（12～15時）',
                '3': '午後（15～18時）',
                '4': 'いつでも可'
            }

            save_step(line_user_id, 3, time_slot=postback_data)

            line_bot_api.reply_message(
                event.reply_token,
                TemplateSendMessage(
                    alt_text='確認してください',
                    template=ButtonsTemplate(
                        text=f'{phone}さん / 希望時間 {time_slot_map[postback_data]}に折り返しさせていただきます。\nよろしいですか？',
                        actions=[
                            PostbackAction(label='Yes', data='confirm_yes'),
                            PostbackAction(label='No', data='confirm_no')
                        ]
                    )
                )
            )

    elif current_step == 3:
        # Step 3: 最終確認（Yes/No）
        if postback_data == 'confirm_yes':
            step = get_step(line_user_id)
            phone = step['phone_number']
            time_slot = step['preferred_time_slot']

            # KAKEHASHI API 呼び出し
            if create_kakehashi_consultation(phone, time_slot, line_user_id):
                # 成功
                save_step(line_user_id, 0, confirmed=True)

                line_bot_api.reply_message(
                    event.reply_token,
                    TextSendMessage(text='ありがとうございます！営業チームより間もなく折り返しさせていただきます。')
                )
            else:
                # KAKEHASHI 連携エラー
                line_bot_api.reply_message(
                    event.reply_token,
                    TextSendMessage(text='申し訳ございません。お手数ですが、直接お電話ください。')
                )

        elif postback_data == 'confirm_no':
            # キャンセル
            save_step(line_user_id, 1)

            line_bot_api.reply_message(
                event.reply_token,
                TextSendMessage(text='かしこまりました。またお気軽にお問い合わせください。')
            )

if __name__ == '__main__':
    app.run(host='0.0.0.0', port=5000, debug=False)
