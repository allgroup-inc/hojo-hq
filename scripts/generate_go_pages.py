#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
hojo-hq — /go/ 中間リンクページ生成
(.claude/skills/go-link-discipline 準拠: 計測イベント+channel → 約0.4秒 → 転送先へ)

- lin.ee は直接貼らず、必ず /go/<チャネル>/ を経由する
- 転送先の変更は下の CHANNELS を書き換えて本スクリプトを再実行(一括変更)
- 計測は fukugiiro と同じ GA4(2026-08-24 小柳さん決裁でPlausibleから切替。
  議事: docs/議事_20260824_計測GA4切替.md)。イベント名とチャネルのみ送信。
  GA4_MEASUREMENT_ID が空の間は計測タグを出さない(転送のみ・外部送信ゼロ)

使い方: python scripts/generate_go_pages.py
出力:   site/go/<channel>/index.html + site/go/README.md
"""
import json
import os
import sys

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

BASE_DIR = os.path.dirname(__file__)
GO_DIR = os.path.join(BASE_DIR, "..", "site", "go")

# GA4測定ID(analytics-config.js と同一の値にする)。空の間は計測なしで転送のみ。
GA4_MEASUREMENT_ID = "G-TQMX3MPFSR"
REDIRECT_MS = 400

# チャネル定義(転送先を変えるときはここだけ編集して再実行)
# 既定は「LINEへ転送」。転送先がLINEでないチャネルは event と dest_name を必ず上書きする
# (go-link-discipline: line_redirect のまま流用するとLINE登録数が水増しされ、KGIを見誤る)。
DEFAULT_EVENT = "line_redirect"
DEFAULT_DEST_NAME = "LINE"

CHANNELS = {
    # ── 沖縄企業のミカタ(@345pqedv) ──
    "site":       {"dest": "https://lin.ee/sh4bTUe", "label": "沖縄企業のミカタ: サイト最下部CTA"},
    "shindan":    {"dest": "https://lin.ee/sh4bTUe", "label": "沖縄企業のミカタ: 診断結果CTA"},
    "ig":         {"dest": "https://lin.ee/sh4bTUe", "label": "沖縄企業のミカタ: Instagramプロフィール"},
    "fb":         {"dest": "https://lin.ee/sh4bTUe", "label": "沖縄企業のミカタ: Facebookページ"},
    "card":       {"dest": "https://lin.ee/sh4bTUe", "label": "沖縄企業のミカタ: 紙配布(QRカード・催事・紹介)"},
    "insurance-shindan": {"dest": "https://lin.ee/sh4bTUe", "label": "沖縄企業のミカタ: 保険引き受け目安検索(LINE登録CTA)"},
    # ── もらいわすれ堂/フクギイロ(小柳遥さん・2026-07-24開設) ──
    "fg-top":     {"dest": "https://lin.ee/7fH7vDQ", "label": "フクギイロ: トップページ"},
    "fg-life":    {"dest": "https://lin.ee/7fH7vDQ", "label": "フクギイロ: ライフイベント別ページ"},
    "fg-area":    {"dest": "https://lin.ee/7fH7vDQ", "label": "フクギイロ: 市町村ページ"},
    "fg-kit":     {"dest": "https://lin.ee/7fH7vDQ", "label": "フクギイロ: 制度キットページ"},
    "fg-shindan": {"dest": "https://lin.ee/7fH7vDQ", "label": "フクギイロ: 診断ページ"},
    "fg-jukyu":   {"dest": "https://lin.ee/7fH7vDQ", "label": "フクギイロ: 受給報告(受け取れました)"},
    # Instagram(@moradou.okinawa)プロフィールのリンク。転送先はLINEではなく
    # 診断ページなので event を必ず変える(既定の line_redirect のままだと
    # プロフィールのタップがLINE登録として数えられ、❹の現在地を見誤る)。
    # 着地側でも経路が分かるよう utm を付ける(GA4のイベントと二重に取れる)。
    "fg-ig":      {"dest": "https://allgroup-inc.github.io/hojo-hq/fukugiiro/shindan/"
                           "?utm_source=instagram&utm_medium=social&utm_campaign=profile",
                   "label": "もらいわすれ堂: Instagramプロフィール → 3分診断",
                   "event": "shindan_redirect", "dest_name": "3分診断"},
    # プロフィールのリンク枠は2つある。2つめをLINEにする場合だけこちらを使う
    # (使わないなら CHANNELS から消して再実行すればページごと消える)。
    "fg-ig-line": {"dest": "https://lin.ee/7fH7vDQ",
                   "label": "もらいわすれ堂: Instagramプロフィール → LINE"},
    # ── もらいわすれ堂 山梨版(@630pbjqq・2026-09-03開設) ──
    # dest は当面ベーシックIDから作る正式な友だち追加リンク。lin.ee の短縮URLが
    # 発行されたらここを差し替えて再実行(docs/もらいわすれ堂_山梨版_LINE開設キット参照)。
    # 転送先はLINEなので event は既定(line_redirect)のまま。channel=ymn-* で沖縄版と分けて集計。
    "ymn-top":     {"dest": "https://line.me/R/ti/p/%40630pbjqq", "label": "フクギイロ山梨: トップページ"},
    "ymn-shindan": {"dest": "https://line.me/R/ti/p/%40630pbjqq", "label": "フクギイロ山梨: 診断ページ"},
    "ymn-area":    {"dest": "https://line.me/R/ti/p/%40630pbjqq", "label": "フクギイロ山梨: 市町村ページ"},
    "ymn-kit":     {"dest": "https://line.me/R/ti/p/%40630pbjqq", "label": "フクギイロ山梨: 準備シートページ"},
    "ymn-life":    {"dest": "https://line.me/R/ti/p/%40630pbjqq", "label": "フクギイロ山梨: ライフイベント別ページ"},
    "ymn-jukyu":   {"dest": "https://line.me/R/ti/p/%40630pbjqq", "label": "フクギイロ山梨: 受給報告(受け取れました)"},
    # ── 印刷物の固定QRコード(2026-10-30 福田さんの確認事項④: チラシ・QRスタンド・企業説明で使う) ──
    # QRはこの /go/ ページを指す(画像: site/assets/qr/<チャネル>.png、作り直し: scripts/generate_go_qr.py)。
    # 転送先がLINEでないので event は qr_redirect(line_redirect にするとLINE登録数が水増しされる)。
    # ミカタのLINEへのQRは既存の /go/card/(line_redirect, channel=card)を使う。
    "qr-mikata":  {"dest": "https://allgroup-inc.github.io/hojo-hq/?utm_source=qr&utm_medium=print&utm_campaign=fixed_qr",
                   "label": "固定QR: 沖縄企業のミカタ(サイト)", "event": "qr_redirect", "dest_name": "沖縄企業のミカタ"},
    "qr-yuntaku": {"dest": "https://allgroup-inc.github.io/yuntaku-lp/?utm_source=qr&utm_medium=print&utm_campaign=fixed_qr",
                   "label": "固定QR: ゆんたく経営相談室", "event": "qr_redirect", "dest_name": "ゆんたく経営相談室"},
    "qr-world":   {"dest": "https://glow-okinawa.jp/?utm_source=qr&utm_medium=print&utm_campaign=fixed_qr",
                   "label": "固定QR: 世界の架け橋", "event": "qr_redirect", "dest_name": "世界の架け橋"},
    "qr-ig":      {"dest": "https://www.instagram.com/okinawa_mikata/",
                   "label": "固定QR: Instagram(沖縄企業のミカタ)", "event": "qr_redirect", "dest_name": "Instagram"},
    "qr-fb":      {"dest": "https://www.facebook.com/p/%E6%B2%96%E7%B8%84%E4%BC%81%E6%A5%AD%E3%81%AE%E3%83%9F%E3%82%AB%E3%82%BF-61592241301048/",
                   "label": "固定QR: Facebook(沖縄企業のミカタ)", "event": "qr_redirect", "dest_name": "Facebook"},
    # ── 株式会社GLOW(@042wvrgo・2026-10-04開設) ──
    # ミカタのLINEとは別アカウント。line_redirect のまま数えるとミカタのKGI(LINE登録1,000社)に
    # 混ざるので、専用のイベント名にする。lin.ee の短縮URLが発行されたら dest を差し替えて再実行。
    "glow-lp": {"dest": "https://line.me/R/ti/p/%40042wvrgo", "label": "GLOW: 世界へ推進LP",
                "event": "glow_line_redirect"},
    "glow-ig": {"dest": "https://line.me/R/ti/p/%40042wvrgo", "label": "GLOW: Instagramプロフィール",
                "event": "glow_line_redirect"},
    "glow-fb": {"dest": "https://line.me/R/ti/p/%40042wvrgo", "label": "GLOW: Facebookページ",
                "event": "glow_line_redirect"},
    "glow-deck": {"dest": "https://line.me/R/ti/p/%40042wvrgo", "label": "GLOW: 提案資料のQRコード",
                  "event": "glow_line_redirect"},
}

TEMPLATE = """<!DOCTYPE html>
<html lang="ja">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<meta name="robots" content="noindex">
<title>{dest_name}へ移動中…</title>
{analytics}
<style>
  body{{font-family:'Noto Sans JP','Hiragino Kaku Gothic ProN','Yu Gothic',Meiryo,sans-serif;
    background:{bg};color:{fg};display:flex;flex-direction:column;gap:16px;
    align-items:center;justify-content:center;min-height:100vh;margin:0;text-align:center;padding:24px;}}
  a{{color:{link};font-weight:700;}}
</style>
</head>
<body>
<p>{dest_name}へ移動しています…</p>
<p>自動で切り替わらない場合は <a href="{dest}">こちらをタップ</a></p>
</body>
</html>
"""

# GA4計測つき: beacon送信+event_callbackで「送信でき次第すぐ転送」。
# gtag.jsが{ms}ms内に読み込めなくても必ず転送する(計測より転送優先)。
# 自動巡回(navigator.webdriver=true)は計測せず即転送(2026-09-04: 実訪問との混同防止)。
ANALYTICS_GA4 = """<script async src="https://www.googletagmanager.com/gtag/js?id={mid}"></script>
<script>
  var fgDone = false;
  function fgGo() {{ if (fgDone) return; fgDone = true; window.location.replace("{dest}"); }}
  if (navigator.webdriver) {{
    setTimeout(fgGo, 50);
  }} else {{
    window.dataLayer = window.dataLayer || [];
    function gtag() {{ dataLayer.push(arguments); }}
    gtag("js", new Date());
    gtag("config", "{mid}", {{ transport_type: "beacon" }});
    // 送るのはイベント名と channel のみ(個人識別子なし)
    gtag("event", "{event}", {{ channel: "{channel}", transport_type: "beacon",
      event_callback: fgGo, event_timeout: {ms} }});
    setTimeout(fgGo, {ms});
  }}
</script>"""

# ── もらいわすれ堂(fg-*)の計測(2026-12-21 プライバシー保護。代表者承認: 連携 第53号-R §3) ──
# GA4 を読み込むのは一般的な入口(トップ・Instagram プロフィール)だけ。
# 診断・受給報告・準備シート・市町村・場面別からの転送ページは、どのページから来たかで
# 使った経路(診断した・受け取れた・どの制度を見たか)が分かるため、GA4 を読み込まずに即転送する。
# ミカタ・GLOW・山梨版(ymn-*)の転送ページは今のまま(出力を1文字も変えない)。
FG_MEASURED = {"fg-top", "fg-ig", "fg-ig-line"}
# 計測してよいホスト。旧URLのホスト名は書かない(公開工程 deploy_moradou.py がホスト名を
# 書き換えるため、旧ホストで止める条件は moradou.jp 向けで逆さまになる)。
# 止めるとき: [] にして再実行(転送はそのまま動く)。
FG_MEASURE_HOSTS = ["moradou.jp"]

# 機微な経路: 計測なし・参照元なし・即転送。JavaScript が無効でも meta refresh で移る。
ANALYTICS_FG_NONE = """<meta name="referrer" content="no-referrer">
<meta http-equiv="refresh" content="0; url={dest}">
<script>
  window.location.replace("{dest}");
</script>"""

# 一般的な入口: 計測してよいホストでだけ GA4 を読み込む。送るのはイベント名と channel、
# クエリと # を落としたページの URL、オリジンだけの参照元。広告用の機能は使わない。
# GA4 が読み込めなくても {ms}ms で必ず転送する(計測より転送優先)。
ANALYTICS_FG_GA4 = """<meta name="referrer" content="strict-origin">
<noscript><meta http-equiv="refresh" content="0; url={dest}"></noscript>
<script>
  var fgDone = false;
  function fgGo() {{ if (fgDone) return; fgDone = true; window.location.replace("{dest}"); }}
  var fgHosts = {hosts};
  if (navigator.webdriver || fgHosts.indexOf(location.hostname) < 0) {{
    setTimeout(fgGo, 50);
  }} else {{
    var fgS = document.createElement("script");
    fgS.async = true;
    fgS.src = "https://www.googletagmanager.com/gtag/js?id={mid}";
    document.head.appendChild(fgS);
    window.dataLayer = window.dataLayer || [];
    window.gtag = function () {{ window.dataLayer.push(arguments); }};
    window.gtag("js", new Date());
    var fgRef = /^(https?:\\/\\/[^\\/?#]+)/i.exec(document.referrer || "");
    window.gtag("config", "{mid}", {{ transport_type: "beacon",
      allow_google_signals: false, allow_ad_personalization_signals: false,
      page_location: location.protocol + "//" + location.host + location.pathname,
      page_referrer: fgRef ? fgRef[1] : "" }});
    window.gtag("event", "{event}", {{ channel: "{channel}", transport_type: "beacon",
      event_callback: fgGo, event_timeout: {ms} }});
    setTimeout(fgGo, {ms});
  }}
</script>"""

# 計測なし(GA4_MEASUREMENT_ID未設定の間): 外部送信ゼロで即転送
ANALYTICS_NONE = """<script>
  setTimeout(function () {{ window.location.replace("{dest}"); }}, 50);
</script>"""

README = """# /go/ 中間リンク(lin.ee直貼り禁止)

各導線 → `/go/<チャネル>/` → GA4に計測イベント(+channel)を記録 → 転送先へ自動転送。
直貼りすると ①経路計測 ②転送先の一括変更 ができなくなるため、**lin.ee は必ずここを経由**する。

## チャネル一覧
{rows}

## 転送先を変えるとき
1. `scripts/generate_go_pages.py` の CHANNELS の dest を書き換える
2. `python scripts/generate_go_pages.py` を実行(全ページ再生成)
3. commit & push → デプロイ後、主要チャネルで実際に転送されるか確認

## チャネルを追加するとき
CHANNELS に1行足して再実行するだけ(計測→転送の構造は共通テンプレート)。
GA4 では計測イベントの `channel` パラメータで経路別に集計できる。

## プロフィールの1枠目を /go/ に通すかどうか(事業で型が違う)

| 事業 | プロフィール1枠目 | 理由 |
|---|---|---|
| 沖縄企業のミカタ | サイトへ **utm付きの直リンク** | `docs/決裁キュー.md` の既定 |
| もらいわすれ堂 | **`/go/fg-ig/` 経由** | ❸の計測がゼロで、utm だけだと着地前の離脱を取りこぼすため |

型が分かれているのは事故ではなく決定。**ミカタに合わせて直リンクへ戻さないこと。**
経緯と採用条件: `docs/議事_20260921_IGプロフィール導線をgo経由にする.md`

**転送先がLINEでないチャネルは `event` と `dest_name` を必ず指定する。**
既定のまま(`line_redirect`)にすると、その導線のクリックがLINE登録として集計され、
KGI(LINE登録1,000社)の現在地を見誤る。例:

```python
"yoyaku": {{"dest": "<予約ページURL>", "label": "面談予約(LINE内)",
           "event": "yoyaku_click", "dest_name": "予約ページ"}},
```
"""


def main():
    made = []
    for ch, cfg in CHANNELS.items():
        d = os.path.join(GO_DIR, ch)
        os.makedirs(d, exist_ok=True)
        if ch.startswith("fg-") and ch not in FG_MEASURED:
            analytics = ANALYTICS_FG_NONE.format(dest=cfg["dest"])
        elif ch.startswith("fg-") and GA4_MEASUREMENT_ID and FG_MEASURE_HOSTS:
            analytics = ANALYTICS_FG_GA4.format(
                mid=GA4_MEASUREMENT_ID, dest=cfg["dest"], ms=REDIRECT_MS,
                channel=ch, event=cfg.get("event", DEFAULT_EVENT),
                hosts=json.dumps(FG_MEASURE_HOSTS))
        elif ch.startswith("fg-"):
            analytics = ANALYTICS_FG_NONE.format(dest=cfg["dest"])
        elif GA4_MEASUREMENT_ID:
            analytics = ANALYTICS_GA4.format(
                mid=GA4_MEASUREMENT_ID, dest=cfg["dest"], ms=REDIRECT_MS,
                channel=ch, event=cfg.get("event", DEFAULT_EVENT))
        else:
            analytics = ANALYTICS_NONE.format(dest=cfg["dest"])
        # 転送ページの色は事業ブランドに合わせる(点検2026-09-03 ⚪9)。
        # fg-*/ymn-* = もらいわすれ堂(漆喰・朱)。それ以外 = 沖縄企業のミカタ(紺・橙)
        if ch.startswith(("fg-", "ymn-")):
            colors = {"bg": "#FFFBF4", "fg": "#3B322B", "link": "#B9502F"}
        else:
            colors = {"bg": "#00335c", "fg": "#F7F5F1", "link": "#F88800"}
        html = TEMPLATE.format(
            channel=ch, dest=cfg["dest"], analytics=analytics,
            dest_name=cfg.get("dest_name", DEFAULT_DEST_NAME), **colors,
        )
        with open(os.path.join(d, "index.html"), "w", encoding="utf-8") as f:
            f.write(html)
        made.append(ch)
    rows = "\n".join(f"| /go/{ch}/ | {cfg['label']} | {cfg['dest']} |" for ch, cfg in CHANNELS.items())
    rows = "| パス | 用途 | 転送先 |\n|---|---|---|\n" + rows
    with open(os.path.join(GO_DIR, "README.md"), "w", encoding="utf-8") as f:
        f.write(README.format(rows=rows))
    print(f"[ok] /go/ {len(made)} チャネルを生成: {', '.join(made)}")


if __name__ == "__main__":
    main()
