#!/usr/bin/env python3
"""
LINE Webhook 監視スクリプト
本番環境でのログ監視・異常検知・アラート機能
"""

import os
import sys
import time
import json
import re
import psycopg2
from datetime import datetime, timedelta
from pathlib import Path

# ログファイルパス
LOG_FILE = "/var/log/enlife_webhook.log"

# 設定
ALERT_THRESHOLD = {
    "error_rate": 0.05,  # エラー率 5% 以上でアラート
    "response_time": 5,  # 応答時間 5秒以上でアラート
    "db_connection_errors": 3,  # DB 接続エラー 3回以上でアラート
}

class WebhookMonitor:
    """Webhook 監視クラス"""

    def __init__(self):
        self.log_file = LOG_FILE
        self.stats = {
            "total_requests": 0,
            "successful": 0,
            "errors": 0,
            "db_errors": 0,
            "api_errors": 0,
            "response_times": [],
        }

    def parse_log_line(self, line):
        """ログ行をパース"""
        try:
            # 形式: [2026-12-21 23:59:59] - Level - Message
            if " - " not in line:
                return None

            parts = line.split(" - ", 2)
            if len(parts) < 3:
                return None

            timestamp_str = parts[0].strip("[]")
            level = parts[1].strip()
            message = parts[2].strip()

            return {
                "timestamp": timestamp_str,
                "level": level,
                "message": message,
            }
        except Exception:
            return None

    def analyze_logs(self, minutes=10):
        """ログを分析（直近N分）"""
        cutoff_time = datetime.now() - timedelta(minutes=minutes)

        if not os.path.exists(self.log_file):
            print(f"❌ ログファイルが見つかりません: {self.log_file}")
            return False

        try:
            with open(self.log_file, "r") as f:
                for line in f:
                    parsed = self.parse_log_line(line)
                    if not parsed:
                        continue

                    try:
                        log_time = datetime.strptime(
                            parsed["timestamp"],
                            "%Y-%m-%d %H:%M:%S"
                        )
                    except ValueError:
                        continue

                    if log_time < cutoff_time:
                        continue

                    self.stats["total_requests"] += 1

                    if parsed["level"] == "ERROR":
                        self.stats["errors"] += 1

                        if "DB接続失敗" in parsed["message"] or "OperationalError" in parsed["message"]:
                            self.stats["db_errors"] += 1
                        elif "KAKEHASHI" in parsed["message"] or "API" in parsed["message"]:
                            self.stats["api_errors"] += 1

                    elif parsed["level"] == "INFO":
                        self.stats["successful"] += 1

                        # 応答時間を抽出（ログに含まれている場合）
                        response_time_match = re.search(
                            r"応答時間: ([\d.]+)秒",
                            parsed["message"]
                        )
                        if response_time_match:
                            response_time = float(response_time_match.group(1))
                            self.stats["response_times"].append(response_time)

            return True

        except Exception as e:
            print(f"❌ ログ解析エラー: {e}")
            return False

    def generate_report(self):
        """監視レポート生成"""
        total = self.stats["total_requests"]

        if total == 0:
            print("⚠️  直近のリクエストがありません")
            return

        success_rate = (self.stats["successful"] / total) * 100
        error_rate = (self.stats["errors"] / total) * 100

        print("\n" + "="*60)
        print("📊 Webhook 監視レポート")
        print("="*60)
        print(f"実行日時: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
        print()

        print("【リクエスト統計】")
        print(f"  総リクエスト数: {total}")
        print(f"  成功: {self.stats['successful']} ({success_rate:.1f}%)")
        print(f"  エラー: {self.stats['errors']} ({error_rate:.1f}%)")
        print()

        print("【エラー詳細】")
        print(f"  DB接続エラー: {self.stats['db_errors']}")
        print(f"  API エラー: {self.stats['api_errors']}")
        print()

        if self.stats["response_times"]:
            avg_response_time = sum(self.stats["response_times"]) / len(self.stats["response_times"])
            max_response_time = max(self.stats["response_times"])
            print("【応答時間】")
            print(f"  平均: {avg_response_time:.2f}秒")
            print(f"  最大: {max_response_time:.2f}秒")
            print()

        print("【アラート判定】")
        alerts = []

        if error_rate >= (ALERT_THRESHOLD["error_rate"] * 100):
            alerts.append(f"🔴 エラー率が高い: {error_rate:.1f}%（閾値: {ALERT_THRESHOLD['error_rate']*100:.1f}%）")

        if self.stats["db_errors"] >= ALERT_THRESHOLD["db_connection_errors"]:
            alerts.append(f"🔴 DB接続エラーが多い: {self.stats['db_errors']}回（閾値: {ALERT_THRESHOLD['db_connection_errors']}回）")

        if self.stats["response_times"] and max(self.stats["response_times"]) >= ALERT_THRESHOLD["response_time"]:
            alerts.append(f"🟠 応答時間が長い: {max(self.stats['response_times']):.2f}秒（閾値: {ALERT_THRESHOLD['response_time']}秒）")

        if not alerts:
            print("  ✅ 異常なし - すべてのメトリクスが正常")
        else:
            for alert in alerts:
                print(f"  {alert}")

        print()
        print("="*60)

    def db_health_check(self):
        """データベースヘルスチェック"""
        try:
            conn = psycopg2.connect(
                host=os.environ.get("DB_HOST"),
                user=os.environ.get("DB_USER"),
                password=os.environ.get("DB_PASSWORD"),
                database=os.environ.get("DB_NAME"),
            )
            cur = conn.cursor()
            cur.execute("SELECT COUNT(*) FROM consultation_steps")
            count = cur.fetchone()[0]
            conn.close()

            print(f"✅ DB ヘルスチェック: 正常（相談記録: {count}件）")
            return True

        except Exception as e:
            print(f"❌ DB ヘルスチェック失敗: {e}")
            return False

    def run_full_check(self, minutes=10):
        """完全チェック実行"""
        print("🔍 Webhook 監視スイート実行開始\n")

        # DB ヘルスチェック
        self.db_health_check()
        print()

        # ログ解析
        print(f"📋 ログ解析中（直近 {minutes} 分）...")
        if self.analyze_logs(minutes):
            self.generate_report()
        else:
            print("❌ ログ解析に失敗しました")

def main():
    """メイン処理"""
    monitor = WebhookMonitor()

    if len(sys.argv) > 1 and sys.argv[1] == "--watch":
        # 監視モード（継続実行）
        print("👁️  監視モード開始（Ctrl+C で終了）")
        try:
            while True:
                monitor.run_full_check(minutes=10)
                print("\n次の確認まで 5 分待機中...\n")
                time.sleep(300)  # 5分ごとに実行
        except KeyboardInterrupt:
            print("\n\n監視モード終了")
    else:
        # ワンショット実行
        monitor.run_full_check(minutes=10)

if __name__ == "__main__":
    main()
