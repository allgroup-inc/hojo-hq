#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
フクギイロ LP検査(CI用)— 性能予算と禁止表現をコードで守る
- サイズ予算: index.html 50KB以下(LP設計書の性能予算)
- 禁止表現: マモリさんの禁止語がLP文言に混入していないか
- 基本要件: lang=ja / viewport / title / description の存在
- 計測とプライバシー(2026-12-21 PR-A。代表者承認: 連携 第53号-R §3):
  計測してよいホスト・ページ・イベント・値の一覧 / 診断の計測を止めたこと /
  参照元の方針(機微なページは no-referrer)/ 機微な経路の転送ページは GA4 を読み込まない。
  検査そのものが空振りしていないことを、毎回、負例で確かめてから走らせる。
"""
import glob
import os
import re
import sys

BASE = os.path.join(os.path.dirname(__file__), "..")
LP = os.path.join(BASE, "site", "fukugiiro", "index.html")
SITE_GLOB = os.path.join(BASE, "site", "fukugiiro", "**", "*.html")
# 山梨版(もらいわすれ堂 山梨版・2026-09-20 一本化)も同じ予算・禁止語で検査する
YMN_GLOB = os.path.join(BASE, "site", "yamanashi", "**", "*.html")
SIZE_BUDGET = 50 * 1024
# 集約ページ(市町村・準備シート)は掲載制度が増えるほど大きくなる。
# メインLP(index.html)は50KB厳守のまま、集約ページは96KBまで許容する。
LIST_BUDGET = 96 * 1024

FORBIDDEN = ["必ずもらえる", "絶対", "審査なし", "誰でももらえる", "100%", "確実にもらえる", "無条件で支給"]

# ── 計測とプライバシー(2026-12-21 PR-A) ─────────────────────────────
CONFIG_JS = os.path.join(BASE, "site", "fukugiiro", "analytics-config.js")
ANALYTICS_JS = os.path.join(BASE, "site", "fukugiiro", "assets", "fg-analytics.js")
SHINDAN = os.path.join(BASE, "site", "fukugiiro", "shindan", "index.html")
GO_DIR = os.path.join(BASE, "site", "go")
ALLOWED_HOSTS = ["moradou.jp"]
ALLOWED_PAGES = {"/", "/index.html"}
ALLOWED_EVENTS = {"line_add_click", "shindan_cta_click", "ig_click"}
ALLOWED_PROPS = {"pos"}
# 計測を止めた診断のイベント(開始・設問・結果の件数・0件・金額の表示)
ENDED_SHINDAN = re.compile(r"shindan_(start|step|complete|zero|amount_shown)")
# 機微なページ(どこを見たかで世帯の事情が分かる)は参照元を送らない
SENSITIVE_DIRS = ("shindan", "kit", "area", "life", "houkoku", "teisei")
GO_MEASURED = {"fg-top", "fg-ig", "fg-ig-line"}
GO_SENSITIVE = {"fg-shindan", "fg-jukyu", "fg-kit", "fg-area", "fg-life"}
REFERRER = re.compile(r'<meta name="referrer" content="([a-z-]+)">')


def _js_list(src, key):
    m = re.search(key + r'\s*:\s*\[([^\]]*)\]', src)
    return None if m is None else re.findall(r'"([^"]*)"', m.group(1))


def check_config(src):
    """analytics-config.js の FG_ANALYTICS が、許した範囲だけを持つこと。"""
    errs = []
    m = re.search(r"window\.FG_ANALYTICS\s*=\s*\{(.*?)\};", src, re.S)
    if not m:
        return ["FG_ANALYTICS が読めない"]
    block = m.group(1)
    if "plausible" in block.lower():
        errs.append("Plausible の設定が残っている")
    if "github.io" in block:
        errs.append("旧URLのホスト名を書いている(公開工程で書き換わり、条件が逆さまになる)")
    hosts = _js_list(block, "hosts")
    if hosts is None or [h for h in hosts if h not in ALLOWED_HOSTS]:
        errs.append(f"hosts が許した一覧の外: {hosts}")
    for key, allowed in (("pages", ALLOWED_PAGES), ("events", ALLOWED_EVENTS), ("props", ALLOWED_PROPS)):
        got = _js_list(block, key)
        if got is None or set(got) - allowed:
            errs.append(f"{key} が許した一覧の外: {got}")
    return errs


def check_analytics(src):
    """fg-analytics.js: 既定は送らない・一覧で絞る・広告用の機能を使わない・Plausible なし。"""
    errs = []
    for need, label in (("window.fgTrack = noop;", "既定で何も送らない"),
                        ("has(hosts, loc.hostname)", "ホストの一覧で絞る"),
                        ("has(pages, loc.pathname)", "ページの一覧で絞る"),
                        ("has(events, name)", "イベントの一覧で絞る"),
                        ("has(props, k)", "値の名前の一覧で絞る"),
                        ("allow_google_signals: false", "Google シグナルを使わない"),
                        ("allow_ad_personalization_signals: false", "広告のパーソナライズを使わない"),
                        ("page_location: cleanLocation()", "クエリと # を落とす"),
                        ("page_referrer: referrerOrigin()", "参照元はオリジンだけ")):
        if need not in src:
            errs.append(f"fg-analytics.js: {label} が無い({need})")
    code = re.sub(r"/\*.*?\*/", " ", src, flags=re.S)
    if "plausible" in code.lower():
        errs.append("fg-analytics.js: Plausible の経路が残っている")
    if "github.io" in code:
        errs.append("fg-analytics.js: 旧URLのホスト名を書いている")
    return errs


def check_shindan(src):
    bad = sorted(set(m.group(0) for m in ENDED_SHINDAN.finditer(src)))
    return [f"shindan/index.html: 止めた診断の計測が残っている {bad}"] if bad else []


def check_referrer(rel, html):
    """site/fukugiiro のページ: 機微なページは no-referrer、それ以外もオリジンまで。"""
    parts = rel.replace("\\", "/").split("/")
    pols = REFERRER.findall(html)
    if len(pols) != 1:
        return [f"{rel}: 参照元の方針(meta referrer)が1つではない {pols}"]
    sensitive = len(parts) > 3 and parts[2] in SENSITIVE_DIRS
    if sensitive and pols[0] != "no-referrer":
        return [f"{rel}: 機微なページなのに参照元を送る({pols[0]})"]
    if pols[0] not in ("no-referrer", "strict-origin"):
        return [f"{rel}: 参照元の方針が広すぎる({pols[0]})"]
    return []


def check_go(ch, html):
    """もらいわすれ堂の転送ページ(site/go/fg-*)。"""
    errs = []
    if 'こちらをタップ</a>' not in html:
        errs.append(f"go/{ch}: 手動で進むリンクが無い")
    if ch in GO_SENSITIVE:
        if "googletagmanager" in html or "gtag(" in html:
            errs.append(f"go/{ch}: 機微な経路なのに GA4 を読み込む")
        if 'content="no-referrer"' not in html:
            errs.append(f"go/{ch}: 参照元を送らない設定が無い")
        if 'http-equiv="refresh"' not in html:
            errs.append(f"go/{ch}: JavaScript が無効のときの転送が無い")
    elif ch in GO_MEASURED:
        if re.search(r'<script[^>]+src="https://www\.googletagmanager\.com', html):
            errs.append(f"go/{ch}: ホストを確かめる前に GA4 を読み込む")
        for need in ('var fgHosts = ["moradou.jp"];', "allow_google_signals: false",
                     "allow_ad_personalization_signals: false", 'content="strict-origin"',
                     "<noscript><meta http-equiv=\"refresh\""):
            if need not in html:
                errs.append(f"go/{ch}: 必要な設定が無い({need})")
    else:
        errs.append(f"go/{ch}: 計測してよい入口か機微な経路か、どちらにも分類されていない")
    return errs


def privacy_selftest():
    """検査が空振りしていないことを、前の書き方(負例)で毎回確かめる。"""
    old_cfg = 'window.FG_ANALYTICS = {provider: "ga4", measurementId: "G-X", domain: "allgroup-inc.github.io"};'
    old_go = ('<script async src="https://www.googletagmanager.com/gtag/js?id=G-X"></script>'
              '<script>gtag("event","line_redirect",{channel:"fg-kit"})</script>'
              '<p>自動で切り替わらない場合は <a href="x">こちらをタップ</a></p>')
    cases = [
        (check_config(old_cfg), "古い設定(一覧なし・旧ホスト)"),
        (check_config('window.FG_ANALYTICS = {hosts: ["moradou.jp", "x.example"], pages: ["/"], '
                      'events: ["shindan_start"], props: ["pos"]};'), "一覧の外のホスト・イベント"),
        (check_analytics('window.plausible("pageview");'), "古い計測の部品"),
        (check_shindan('trackStep("shindan_start"); fgTrack("shindan_zero", {results: 0});'), "診断の計測"),
        (check_referrer("site/fukugiiro/kit/fk-x/index.html",
                        '<meta name="referrer" content="strict-origin">'), "機微なページの参照元"),
        (check_referrer("site/fukugiiro/index.html", "<html></html>"), "参照元の方針なし"),
        (check_go("fg-kit", old_go), "機微な転送ページの GA4"),
        (check_go("fg-top", old_go), "ホストを確かめない GA4"),
        (check_go("fg-new", old_go), "分類されていない転送ページ"),
    ]
    missed = [label for errs, label in cases if not errs]
    ok_cfg = check_config('window.FG_ANALYTICS = {provider: "ga4", measurementId: "G-X", hosts: ["moradou.jp"], '
                          'pages: ["/"], events: ["ig_click"], props: ["pos"]};')
    if ok_cfg:
        missed.append(f"正例の設定を落とした: {ok_cfg}")
    return missed


def check_privacy(errors):
    missed = privacy_selftest()
    if missed:
        errors.extend(f"検査の自己試験に失敗(負例を見逃した): {m}" for m in missed)
        return
    errors.extend(check_config(open(CONFIG_JS, encoding="utf-8").read()))
    errors.extend(check_analytics(open(ANALYTICS_JS, encoding="utf-8").read()))
    errors.extend(check_shindan(open(SHINDAN, encoding="utf-8").read()))
    for path in sorted(glob.glob(SITE_GLOB, recursive=True)):
        rel = os.path.relpath(path, BASE).replace("\\", "/")
        errors.extend(check_referrer(rel, open(path, encoding="utf-8").read()))
    gos = sorted(glob.glob(os.path.join(GO_DIR, "fg-*", "index.html")))
    if len(gos) < len(GO_MEASURED | GO_SENSITIVE):
        errors.append(f"site/go/fg-* が足りない({len(gos)}件)")
    for path in gos:
        ch = os.path.basename(os.path.dirname(path))
        errors.extend(check_go(ch, open(path, encoding="utf-8").read()))


def main():
    errors = []
    if not os.path.exists(LP):
        print("[ERROR] site/fukugiiro/index.html がない")
        sys.exit(1)
    pages = sorted(glob.glob(SITE_GLOB, recursive=True)) + sorted(glob.glob(YMN_GLOB, recursive=True)) + [LP]
    pages = sorted(set(pages))
    for path in pages:
        rel = os.path.relpath(path, BASE)
        size = os.path.getsize(path)
        budget = LIST_BUDGET if ("/area/" in rel.replace("\\", "/") or "/kit/" in rel.replace("\\", "/")) else SIZE_BUDGET
        if size > budget:
            errors.append(f"{rel}: サイズ予算超過 {size}B > {budget}B")
        html = open(path, encoding="utf-8").read()
        # 禁止表現の検査対象は「利用者に見える文言」のみ。CSS/JSを除外する
        # (失敗台帳 FK-001: CSSの max-width:100% を禁止語『100%』と誤検知した対策)
        visible = re.sub(r"<(style|script)[^>]*>.*?</\1>", " ", html, flags=re.S | re.I)
        for word in FORBIDDEN:
            if word in visible:
                errors.append(f"{rel}: 禁止表現『{word}』(マモリさんゲート)")
        for req, label in [('lang="ja"', "lang属性"), ("viewport", "viewportメタ"),
                           ("<title>", "title"), ('name="description"', "description")]:
            if req not in html:
                errors.append(f"{rel}: 基本要件欠落 {label}")
    check_privacy(errors)
    for e in errors:
        print(f"[ERROR] {e}")
    print(f"サイト検査完了: {len(pages)}ページ / エラー {len(errors)}")
    sys.exit(1 if errors else 0)

if __name__ == "__main__":
    main()
