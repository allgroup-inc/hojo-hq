#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
もらいわすれ堂 週次レポート初号機(統括ユイさん・達成くんフォーマット準拠)
.claude/agents/yui.md の週次レポート6項目に沿って、リポジトリ内データから
自動で埋まる部分を生成し、Plausible/LINE 由来の指標は「確認先」を案内する。

設計の芯:
- 北極星は「実受給額カウンター」。登録数・PVが伸びても受給が動かなければ「進んでいない」と書く
- 機械が断定できない数字(ファネル転換率・受給報告)は勝手に埋めない。確認先を示し、記入欄を残す
- 生成はL4(自動)。数字の解釈と方針変更は月次のみ(週次で右往左往しない=yui.md判断原則)
出力: reports/fukugiiro/<週>_weekly.md と reports/fukugiiro/latest.md
"""
import json
import os
import re
import sys
from datetime import datetime, timezone, timedelta

JST = timezone(timedelta(hours=9))
BASE = os.path.join(os.path.dirname(__file__), "..")
SEIDO = os.path.join(BASE, "data", "fukugiiro", "seido.json")
FUNNEL_PATH = os.path.join(BASE, "data", "fukugiiro", "funnel.json")
JUKYU = os.path.join(BASE, "data", "fukugiiro", "jukyu_reports.json")  # 受給報告台帳(検証済みのみ summary に計上)
DAICHO = os.path.join(BASE, "docs", "失敗台帳.md")
AREA_DIR = os.path.join(BASE, "site", "fukugiiro", "area")
KIT_DIR = os.path.join(BASE, "site", "fukugiiro", "kit")
OUT_DIR = os.path.join(BASE, "reports", "fukugiiro")

KPI_KEISAI = 150  # CLAUDE.md 支持KPI: 掲載制度数 常時150件以上
PUBLISH_STATUS = os.path.join(BASE, "data", "fukugiiro", "publish_status.json")


def publish_guard(now=None):
    """公開の安全装置の状態を (値, 判定) で返す。一時的な取得失敗で持ち越している制度は、何日目かを出す
    (長く続く障害が週次で人の目に届くように。議事_20261214_もらいわすれ堂_公開の安全装置_一時的な取得失敗の猶予.md)。"""
    try:
        with open(PUBLISH_STATUS, encoding="utf-8") as f:
            st = json.load(f)
    except Exception:
        return "記録なし", "publish_status.json を読めない"
    now = now or datetime.now(JST).replace(tzinfo=None)
    carried = st.get("transient_carried") or {}
    parts = []
    for i, v in sorted(carried.items()):
        try:
            days = (now - datetime.strptime(v.get("since", ""), "%Y-%m-%d %H:%M")).days
            parts.append(f"{i}({v.get('reason', '')}・{days}日目" + ("・締切間近のため要確認に下げた" if v.get("downgraded") else "") + ")")
        except ValueError:
            parts.append(f"{i}({v.get('reason', '')})")
    # 猶予を超えて保留にしている制度(起算日を引き継ぐので、直るか人が外すまで保留が続く)
    held = []
    for i, v in sorted((st.get("transient_held") or {}).items()):
        try:
            days = (now - datetime.strptime(v.get("since", ""), "%Y-%m-%d %H:%M")).days
            held.append(f"{i}({v.get('reason', '')}・{days}日目)")
        except ValueError:
            held.append(f"{i}({v.get('reason', '')})")
    # 人が決めて一時的に外している制度(fg_suspended.py)。戻し忘れを防ぐため、毎週日数と出典の開け具合を出す
    susp = []
    for i, v in sorted((st.get("suspended") or {}).items()):
        try:
            days = (now - datetime.strptime(v.get("since", ""), "%Y-%m-%d")).days
            when = f"{v.get('since')}から{days}日"
        except ValueError:
            when = str(v.get("since", "?"))
        state = "出典が開けました→人が確かめて戻す" if v.get("source_ok_now") else f"出典は今回も開けず({v.get('detail', '')})"
        susp.append(f"{i}({when}・{state})")
    val = ("公開中" if st.get("publish") else "保留中") + f"({st.get('checked_at', '?')})"
    if not st.get("publish"):
        judge = "⚠ 保留: " + " / ".join(st.get("reasons") or [])
        if held:
            judge += " / 猶予を超えた制度: " + ", ".join(held)
    elif parts:
        judge = "🟡 出典が一時的に開けず前回の内容で掲載中(7日で保留へ): " + ", ".join(parts)
    else:
        judge = "✅"
    if susp:
        judge += " / 🔕 一時的に外している制度: " + ", ".join(susp)
    return val, judge


def load_seido():
    with open(SEIDO, encoding="utf-8") as f:
        return json.load(f)


def load_jukyu():
    """受給報告台帳(data/fukugiiro/jukyu_reports.json)を読み、週次レポ用に正規化する。
    北極星の数字(実受給額累計・支援世帯数)は台帳の summary(検証部が計上したぶんのみ)から取る。
    台帳が無い/読めない場合は 0。"""
    try:
        with open(JUKYU, encoding="utf-8") as f:
            data = json.load(f)
    except Exception:
        return {"reports": [], "total_amount": 0, "households": 0}
    summary = data.get("summary", {}) if isinstance(data, dict) else {}
    return {
        "reports": data.get("reports", []) if isinstance(data, dict) else [],
        "total_amount": summary.get("total_amount_yen", 0),
        "households": summary.get("household_count", 0),
    }


def load_funnel():
    """Plausible自動取得のファネル。無ければ None(手動フォールバック)。"""
    try:
        with open(FUNNEL_PATH, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return None


def _pct(x):
    return "—" if x is None else f"{round(x * 100)}%"


_MANUAL_FUNNEL = """## 2. ファネル(Plausibleで確認 → 数値を記入)

計測は稼働中ですが、外部ダッシュボードの数値は自動取得できないため**確認先**を示します。
ダッシュボード: https://plausible.io/allgroup-inc.github.io

| 段 | イベント名 | 今週の値(手動記入) |
|---|---|---|
| サイト来訪 | pageview | |
| 診断開始 | shindan_start | |
| 診断完了 | shindan_complete | |
| 準備シート表示 | kit_click | |
| 印刷 | kit_print / print_click | |
| 共有 | share_click | |
| 再訪(つづき) | shindan_resume | |
| 再訪(準備シートの続き) | kit_resume_click | |
| 受給ずみマーク | seido_done_mark | |

*転換率(完了÷開始、シート÷完了)を毎週ここに残すと、離脱段が一目でわかります。*"""


FUNNEL_STALE_DAYS = 3


def funnel_stale_warning(updated_at, today):
    """fetch側はAPI失敗時にexit 0して古いfunnel.jsonを残す設計のため、
    レポート側で鮮度を判定する。3日以上前または日付不明なら警告行、新しければ None。"""
    try:
        age = (today - datetime.strptime(updated_at, "%Y-%m-%d").date()).days
    except (TypeError, ValueError):
        return f"⚠️ データ取得日が不明({updated_at!r})。古い可能性あり"
    if age >= FUNNEL_STALE_DAYS:
        return f"⚠️ データは{updated_at}時点(取得失敗のため古い可能性)"
    return None


def _ended(funnel):
    """計測を終えたイベント名の集合(fetch_plausible_funnel.py の measurement)。古い funnel.json は空。"""
    return set(((funnel or {}).get("measurement") or {}).get("ended") or [])


_ENDED_LABELS = [("shindan_start", "診断の開始"), ("shindan_step_q2", "Q2到達"), ("shindan_step_q3", "Q3到達"),
                 ("shindan_step_q4", "Q4到達"), ("shindan_step_q5", "Q5到達"),
                 ("shindan_complete", "診断完了"), ("shindan_zero", "0件"), ("kit_click", "準備シート"),
                 ("seido_done_mark", "受給ずみ"), ("jukyu_report_click", "報告の送信"),
                 ("jukyu_report_link_top", "報告ページへ(トップ)"),
                 ("jukyu_report_link_shindan", "報告ページへ(診断)"),
                 ("jukyu_report_link_kit", "報告ページへ(シート)"),
                 ("jukyu_report_link_area", "報告ページへ(市町村)"),
                 ("jukyu_report_link_life", "報告ページへ(ライフ)"),
                 ("manabi_entry_click", "トップの学び入口")]


def render_entry_section(funnel):
    """計測終了の後の週次(2026-12-21〜)。終えた項目は 0 と書かず「計測終了」と出す。"""
    eng = funnel.get("engagement", {})
    line_n = next((s["count"] for s in funnel.get("stages", []) if s["key"] == "line_add_click"), 0)
    ms = funnel.get("measurement") or {}
    ended = _ended(funnel)
    residual = ms.get("residual_before_end") or {}
    warn = funnel_stale_warning(funnel.get("updated_at"), datetime.now(JST).date())
    warn_line = f"\n{warn}\n" if warn else ""
    ended_rows = "\n".join(
        f"| {label} | 計測終了 | {residual[k] if k in residual else '—'} |"
        for k, label in _ENDED_LABELS if k in ended)
    return (
        f"## 2. 入口の計測(自動取得 — {_src_label(funnel.get('source'))} / 直近{funnel.get('period','7d')})\n\n"
        f"更新: {funnel.get('updated_at','-')}。集計値のみ(個人識別子なし)。\n{warn_line}\n"
        "| 入口 | 件数 |\n|---|---|\n"
        f"| トップの LINE 登録ボタン | {line_n} |\n"
        f"| トップの診断ボタン | {eng.get('shindan_cta_click', 0)} |\n"
        f"| Instagram プロフィール→診断 | {eng.get('shindan_redirect', 0)} |\n\n"
        f"**計測を終えた項目**: {ms.get('note', '')}\n"
        "「計測終了」は 0件という意味ではありません。利用者の回答や使った経路を外部に送らないために、数えるのをやめました。\n\n"
        "| 項目 | 状態 | 終了前の残り(反映前の分) |\n|---|---|---|\n"
        f"{ended_rows}\n"
    )


def render_funnel_section(funnel):
    """funnel あれば自動集計セクション、無ければ手動フォールバックを返す。"""
    if not funnel or not funnel.get("stages"):
        return _MANUAL_FUNNEL
    if "shindan_start" in _ended(funnel):
        return render_entry_section(funnel)
    rows = "\n".join(
        f"| {s['label']} | {s['count']} | {_pct(s['cvr_from_prev'])} | {_pct(s['drop_rate'])} |"
        for s in funnel["stages"]
    )
    kr = funnel.get("key_rates", {})
    eng = funnel.get("engagement", {})
    wd = funnel.get("worst_drop")
    worst_line = (f"**最大離脱**: {wd['label']}(−{_pct(wd['drop_rate'])})← 今週ここが一番落ちている傾向。"
                  if wd else "**最大離脱**: 算出に十分なデータがまだありません。")
    warn = funnel_stale_warning(funnel.get("updated_at"), datetime.now(JST).date())
    warn_line = f"\n{warn}\n" if warn else ""
    # 小標本ガード(ウタガイ条件3): 診断完了n<30の間は転換率で施策効果を断定しない
    complete_n = next((s["count"] for s in funnel["stages"] if s["key"] == "shindan_complete"), 0)
    small_n = (f"\n⚠️ 診断完了 n={complete_n}(<30)のため、転換率の増減で施策効果を断定しない"
               "(n≥30到達まで判断保留 — 2026-08-10 三名体制裁定)。\n" if complete_n < 30 else "")
    # LINE誘導の入口別クリック × 中間ページ到達の突合(クリック後の脱落監視)
    ld = funnel.get("line_detail") or {}
    ld_lines = ""
    if ld:
        pos = ld.get("click_by_pos") or {}
        ch = ld.get("redirect_by_channel") or {}
        pos_txt = " / ".join(f"{k}: {v}" for k, v in sorted(pos.items())) or "データなし"
        ch_txt = " / ".join(f"{k}: {v}" for k, v in sorted(ch.items())) or "データなし"
        ld_lines = (f"\nLINE誘導クリック(入口別): {pos_txt}\n"
                    f"中間ページ到達(line_redirect): {ch_txt}"
                    "(クリック数と到達数の差=クリック後の脱落)\n")
    return (
        f"## 2. ファネル(自動取得 — {_src_label(funnel.get('source'))} / 直近{funnel.get('period','7d')})\n\n"
        f"更新: {funnel.get('updated_at','-')}。集計値のみ(個人識別子なし)。\n{warn_line}\n"
        "| 段 | 件数 | 前段比 | 離脱率 |\n|---|---|---|---|\n"
        f"{rows}\n\n"
        f"{worst_line}\n{small_n}\n"
        f"**診断完了→LINE誘導**: {_pct(kr.get('line_cvr'))}(KPI 30%) / "
        f"**完了率**: {_pct(kr.get('finish_rate'))} / **0件率**: {_pct(kr.get('zero_rate'))}\n"
        f"{ld_lines}\n"
        f"補助: IGプロフィール→診断 {eng.get('shindan_redirect',0)} / "
        f"トップの診断CTA {eng.get('shindan_cta_click',0)} / "
        f"トップの学び入口 {eng.get('manabi_entry_click',0)} / "
        f"準備シート {eng.get('kit_click',0)} / 受給ずみ {eng.get('seido_done_mark',0)} / "
        f"報告ページへ {_report_links(eng)}(内訳 top{eng.get('jukyu_report_link_top',0)}"
        f"/診断{eng.get('jukyu_report_link_shindan',0)}/シート{eng.get('jukyu_report_link_kit',0)}"
        f"/市町村{eng.get('jukyu_report_link_area',0)}/ライフ{eng.get('jukyu_report_link_life',0)}) / "
        f"報告の送信 {eng.get('jukyu_report_click',0)} / 0件 {eng.get('shindan_zero',0)}"
    )


def _selfcheck():
    """自己点検(scripts/selfcheck_moradou.py)の結果を取り込む。

    検査が落ちても週次レポ本体は出す。「取れなかった」と「異常あり」を混同しない。
    """
    import subprocess
    try:
        r = subprocess.run(
            [sys.executable, os.path.join(BASE, "scripts", "selfcheck_moradou.py"), "--json"],
            capture_output=True, text=True, timeout=120)
        return json.loads(r.stdout)
    except Exception:  # noqa: BLE001
        return None


def _selfcheck_lines(sc):
    if sc is None:
        return ("未取得", "自己点検を実行できませんでした(selfcheck_moradou.py)", "")
    fresh, known = len(sc.get("fresh_ng", [])), sc.get("known_ng_count", 0)
    val = f"新規NG {fresh} 件 / 既知の負債 {known} 件"
    judge = "✅ 新規の違反なし" if fresh == 0 else f"🔴 {fresh} 件を直してください"
    todos = sc.get("todo", [])
    if todos:
        body = "\n".join(f"- {t['msg']}" for t in todos)
    else:
        body = "- 人の作業待ちはありません"
    return val, judge, body


def _kensho_unconfirmed():
    """「検証済み」表示のまま原文を確認できていない件数(絶対ルール1に触れる状態)。
    kensho_fukugiiro.py が出力する。未生成なら None を返し、判定を断定しない。"""
    p = os.path.join(BASE, "data", "fukugiiro", "kensho_summary.json")
    try:
        with open(p, encoding="utf-8") as f:
            d = json.load(f)
        return (d.get("verified_but_unconfirmed"), d.get("updated_at"),
                d.get("verified_but_unreachable") or 0)
    except Exception:  # noqa: BLE001
        return None, None, 0


def _src_label(source):
    return {"ga4-data-api": "GA4 Data API",
            "plausible-stats-api": "Plausible Stats API"}.get(source, source or "未接続")


def _report_links(eng):
    """報告ページへの導線クリック合計。送信意思(jukyu_report_click)とは別物。"""
    return sum(eng.get(k, 0) for k in
               ("jukyu_report_link_top", "jukyu_report_link_shindan", "jukyu_report_link_kit",
                "jukyu_report_link_area", "jukyu_report_link_life"))


KPI_DIR = os.path.join(BASE, "data", "kpi")

# 北極星4本の必要ペース(週あたり)。12ヶ月目標を52週で割った定常値。
NS_PACE = {"site_weekly": 2308, "jukyu_weekly": 19, "ig_weekly": 20, "line_weekly": 192}


def north_star_section(jukyu):
    """北極星4本の「現在地 × 必要ペース」表(2026-08-10 三名体制裁定で追加)。
    自動で取れる数字だけを書き、取れないものは理由(未接続・経路なし)を明記して
    存在しない数字を作らない(正確性最優先)。"""
    # ❶ サイト訪問(GA4自動取得: moradou=もらいわすれ堂ページ。範囲は scripts/fg_ga4_scope.py)
    # scope の無い記録は旧方式(moradou.jp を数えていない・2026-12-28 まで)。見分けて注記する
    v1 = "計測データなし"
    try:
        with open(os.path.join(KPI_DIR, "site_traffic.json"), encoding="utf-8") as f:
            st = json.load(f)
        h = (st.get("history") or [])[-1]
        mo = h.get("moradou") or {}
        status = (h.get("status") or {}).get("moradou")
        week = None
        if status == "ended":
            week = "計測終了(旧URLのページの計測を終えた。0人ではない)"
        elif status == "failed":
            week = "今回は取得できなかった(0人ではない)"
        elif mo.get("visitors") is not None:
            # 期間の記録がある版(2026-12-21〜)は完了した7日間。無い記録は「7日前〜今日」の8日分
            span = h.get("range") or f"{h.get('date','')}時点"
            week = f"週{mo['visitors']}人({span}・7日間)"
        if week:
            v1 = week
        # KGI❶は「月1万人」なので、月次があればそちらを主に出す(7日値は併記)。
        # 7日ローリングしか無かったため目標と測り方がずれていた(2026-09-22 是正)
        monthly = st.get("monthly") or {}
        if monthly:
            key = sorted(monthly)[-1]
            m = monthly[key]
            mm = m.get("moradou") or {}
            if mm.get("visitors") is not None:
                pct = mm["visitors"] / 10000 * 100
                stamp = "確定" if m.get("confirmed") else f"{m.get('as_of','')}まで途中集計"
                v1 = f"**{key} 月{mm['visitors']:,}人**(KGIの{pct:.1f}% / {stamp})/ 直近7日 " + (
                    (week or "?") if h.get("def_version") else f"{mo.get('visitors','?')}人")
                if not m.get("scope"):
                    v1 += "<br>⚠ 旧方式の集計(moradou.jp で見られた分を含まない。実際より少ない)"
                if m.get("quality_note"):
                    v1 += f"<br>⚠ {m['quality_note']}"
        # 月の確定値は別の欄(monthly_final)。途中集計の値は書き換えていない
        fin = st.get("monthly_final") or {}
        if fin:
            fk = sorted(fin)[-1]
            fv = (fin[fk].get("moradou") or {}).get("visitors")
            if fv is not None:
                v1 += f"<br>{fk} の確定値: 月{fv:,}人"
        if st.get("definitions") and not h.get("scope"):
            # 版3(2026-12-29〜)は moradou.jp を含む。印(scope)の無い週の記録だけ旧URLのみと注記する
            v1 += "<br>※ 直近7日は旧URLのページだけの数字(moradou.jp のページは含まない)"
        if str(st.get("last_status", "")).startswith("partial"):
            v1 += "<br>⚠ 前回の取得で一部が取れなかった(0人ではない)"
    except Exception:
        pass
    # ❸ IGフォロワー
    v3 = "未接続(トークン共有待ち)"
    try:
        with open(os.path.join(KPI_DIR, "moradou_ig_followers.json"), encoding="utf-8") as f:
            ig = json.load(f)
        hist = ig.get("history") or []
        if hist:
            v3 = f"{hist[-1].get('followers','?')}人({hist[-1].get('date','')}時点)"
    except Exception:
        pass
    v2 = f"{jukyu.get('households', 0)}世帯(検証済みのみ)"
    # ❹ もらいわすれ堂のLINE友だち数(record_moradou_line.py。ミカタの line_followers.json とは別物)
    try:
        sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
        import record_moradou_line
        v4 = record_moradou_line.summary(os.path.join(KPI_DIR, "moradou_line_followers.json"))
    except Exception:
        v4 = "未接続(記録の読み込みに失敗)"
    return f"""### 北極星4本の現在地 × 必要ペース

| 北極星 | 現在地 | 12ヶ月目標 | 必要ペース(週) |
|---|---|---|---|
| ❶ サイト訪問 | {v1} | 月10,000人 | 約{NS_PACE['site_weekly']:,}人 |
| ❷ 受給報告 | {v2} | 1,000件 | 約{NS_PACE['jukyu_weekly']}件 |
| ❸ IGフォロワー | {v3} | 1,000人 | 約{NS_PACE['ig_weekly']}人 |
| ❹ LINE友だち | {v4} | 10,000人 | 約{NS_PACE['line_weekly']}人 |

*取れない数字は空欄ではなく理由を書く(未接続=小柳さんのトークン共有待ち)。ペースは12ヶ月÷52週の定常値。*"""


def daicho_summary():
    """失敗台帳のステータスサマリー行を読む。"""
    try:
        with open(DAICHO, encoding="utf-8") as f:
            txt = f.read()
    except Exception:
        return None
    # 「| 2 | 0 | 2 | 0 | 0 |」形式のサマリー行(記録/分析中/監視中/クローズ/再発)を探す
    m = re.search(r"\|\s*(\d+)\s*\|\s*(\d+)\s*\|\s*(\d+)\s*\|\s*(\d+)\s*\|\s*(\d+)\s*\|", txt)
    if not m:
        return None
    keys = ["記録", "分析中", "監視中", "クローズ", "再発"]
    return dict(zip(keys, (int(x) for x in m.groups())))


def count_dirs(path):
    if not os.path.isdir(path):
        return 0
    return sum(1 for n in os.listdir(path) if os.path.isdir(os.path.join(path, n)))


def freshness(updated_at):
    """updated_at('YYYY-MM-DD HH:MM')から鮮度を判定。KPI: 更新遅延24時間以内。"""
    try:
        dt = datetime.strptime(updated_at, "%Y-%m-%d %H:%M").replace(tzinfo=JST)
    except Exception:
        return "不明", None
    hours = (datetime.now(JST) - dt).total_seconds() / 3600
    label = "✅ 24時間以内" if hours <= 24 else f"⚠ {hours:.0f}時間経過(要確認)"
    return label, hours


def pick_bottleneck(db, jukyu, keisai, funnel=None):
    """今週の単一ボトルネック+単一ネクストアクションを、受給完了への距離で自動判定。
    yui.md『迷ったら受給完了に近づくか?で判断』/『施策は1ヶ月に1つ』に従い最優先を1つだけ返す。"""
    verified = sum(1 for it in db["items"] if it.get("status") == "検証済み")
    line_ready = os.path.exists(os.path.join(BASE, "data", "fukugiiro", "line_state.json"))
    reports = len(jukyu.get("reports", []))

    # 受給完了に一番近い順のゲートで、最初に詰まっている段を返す
    if not line_ready:
        return (
            "受給報告の受け皿(LINE)が未開設で、北極星『実受給額』が構造的に計測できない。"
            "サイトで『受け取れた』が起きても、それを数える場所がまだ無い。",
            "LINE公式アカウントを開設する(手順は docs/フクギイロ_LINE開設パッケージ.md に完備)。"
            "開設後、機械側が友だち追加ボタン実装と受給報告フローを即日稼働できる。",
        )
    if reports == 0:
        return (
            "LINEは開設済みだが受給報告がまだ0件。ファネル最終段(申請着手→受給)の実測が始まっていない。",
            "既存のLINE友だちに『受け取れたら教えてください』の初回配信を送る(文面は開設パッケージ§5)。",
        )
    if keisai < KPI_KEISAI:
        return (
            f"掲載制度数 {keisai}件がKPI(常時{KPI_KEISAI}件)に未達。診断の当たりが薄く、"
            "特に市町村独自制度が空で『自分の街の制度』が出せていない。",
            "沖縄県・市町村の制度を収集対象に追加する(自治体の規約確認が前提。沖縄市・うるま市へ架電中)。",
        )
    if "shindan_start" in _ended(funnel):
        # 診断の流れは計測を終えたので、離脱段や転換率でボトルネックを決めない
        return (
            "主要ゲートは通過。診断の流れ(開始〜完了)は 2026-12-21 から計測していないため、"
            "離脱段や診断→LINE登録率では判断しない。",
            "受給報告の件数と、トップの入口(LINE 登録ボタン・診断ボタン・Instagram からの転送)の数を見て、"
            "入口の文言・位置を1つだけ変更し、みがきの会で効果を確かめる。",
        )
    wd = (funnel or {}).get("worst_drop")
    line_cvr = ((funnel or {}).get("key_rates") or {}).get("line_cvr")
    if wd:
        return (
            f"主要ゲートは通過。実測ファネルの最大離脱は {wd['label']}(離脱 {_pct(wd['drop_rate'])})。"
            + (f" 診断完了→LINE は {_pct(line_cvr)}(KPI30%)。" if line_cvr is not None else ""),
            f"離脱が最大の「{wd['label']}」に的を絞り、その段の文言/導線をA/B候補で1つだけ変更し、みがきの会で効果検証する。",
        )
    return (
        "主要ゲートは通過。次の律速は『診断→LINE登録率』の改善(M4条件30%)。",
        "診断完了画面のLINE誘導の文言・位置をA/B候補で1つだけ変更し、みがきの会で効果検証する。",
    )


def ops_section():
    """収集・組み立て・公開の稼働(予定と実際の起動・成功/失敗/差分なし・公開までの時間・未解決の問題・監視の稼働)。
    scripts/moradou_publish_watch.py の集計を使う(2026-12-20 代表者承認 H-2 E)。GitHub API が使えないときは
    「取得できず」と書き、0 とは書かない。どんな失敗でもレポートの生成は止めない。"""
    try:
        sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
        import moradou_publish_watch as mw
        return mw.weekly_section()
    except Exception as e:
        return f"### 収集・組み立て・公開の稼働(自動集計)\n\n- 集計できませんでした({type(e).__name__})。数字は 0 ではなく不明です。\n"


def kaizen_section(now):
    """§7 改善の欄: 使いやすさの自動点検(人の閲覧は使わない)と改善台帳。読めなければそう書く(レポートは止めない)。"""
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    try:
        import fg_usability_check as ux
        r = ux.collect(today=now.date())
        h = ux.load_history()
        ux_md = ux.markdown(r, ux.previous_week(h, r["week"]))
    except Exception as e:  # noqa: BLE001 点検の失敗でレポート全体を止めない
        ux_md = f"点検できず({type(e).__name__})。`python scripts/fg_usability_check.py` で確かめる"
    try:
        import fg_kaizen_daicho as kz
        kz_md = kz.markdown(kz.load(), now.date())
    except Exception as e:  # noqa: BLE001
        kz_md = f"- 改善台帳を読めず({type(e).__name__})。`python scripts/fg_kaizen_daicho.py` で確かめる"
    return f"""## 7. 改善の欄(見る → 確かめる → 決める → 試して結果を見る)

### 改善台帳(data/fukugiiro/kaizen_daicho.json)

{kz_md}

### 使いやすさの自動点検(scripts/fg_usability_check.py)

{ux_md}
"""


def main():
    now = datetime.now(JST)
    week_tag = now.strftime("%G-W%V")  # ISO週(例: 2026-W30)
    db = load_seido()
    jukyu = load_jukyu()
    items = db["items"]
    keisai = db.get("count", len(items))
    verified = sum(1 for it in items if it.get("status") == "検証済み")
    _unconf, _unconf_at, _unreach = _kensho_unconfirmed()
    _sc = _selfcheck()
    _sc_val, _sc_judge, _sc_todos = _selfcheck_lines(_sc)
    # 取得できなかった件数は「掲載が誤り」ではないので、要対応とは別に併記する
    _ur = f" / 取得できず {_unreach} 件" if _unreach else ""
    if _unconf is None:
        _unconf_val, _unconf_judge = "未測定", "突合レポート未生成(kensho_fukugiiro.py)"
    elif _unconf == 0:
        _unconf_val = f"0 件{_ur}"
        _unconf_judge = ("✅ 検証済みは全件が原文確認済み" if not _unreach
                         else "✅ 内容の不一致なし(取得できなかった分は判定不能・掲載の誤りではない)")
    else:
        _unconf_val = f"{_unconf} 件が内容未確認{_ur}"
        _unconf_judge = f"⚠ 検証済み表示のまま内容を確認できず({_unconf_at} 時点)。docs/フクギイロ_突合レポート.md の要対応欄"
    youkakunin = sum(1 for it in items if it.get("status") == "要確認")
    verified_rate = (verified / keisai * 100) if keisai else 0

    # カテゴリ別内訳
    cats = {}
    for it in items:
        cats[it.get("category", "不明")] = cats.get(it.get("category", "不明"), 0) + 1
    cat_line = " / ".join(f"{k} {v}" for k, v in sorted(cats.items(), key=lambda x: -x[1]))

    fresh_label, _ = freshness(db.get("updated_at", ""))
    guard_val, guard_judge = publish_guard()
    n_area = count_dirs(AREA_DIR)
    n_kit = count_dirs(KIT_DIR)
    daicho = daicho_summary()
    total_amount = jukyu.get("total_amount", 0)
    households = jukyu.get("households", 0)
    funnel = load_funnel()
    funnel_section = render_funnel_section(funnel)
    ns_section = north_star_section(jukyu)
    bottleneck, nextaction = pick_bottleneck(db, jukyu, keisai, funnel)
    ops = ops_section()

    daicho_txt = (
        f"記録{daicho['記録']} / 監視中{daicho['監視中']} / クローズ{daicho['クローズ']} / **再発{daicho['再発']}**"
        if daicho else "台帳読込不可"
    )

    md = f"""# もらいわすれ堂 週次レポート {week_tag}

生成: {now.strftime('%Y-%m-%d %H:%M')} JST(統括ユイさん・自動生成 / 達成くんフォーマット準拠)
北極星: **実受給額カウンター**。登録・PVが伸びても、この数字が動かなければ「進んでいない」。

---

## 0. 今週の結論(単一ネクストアクション)

> **ボトルネック**: {bottleneck}
>
> **次の一手(今週これだけ)**: {nextaction}

*yui.md原則: 施策は1ヶ月に1つしか変えない / 迷ったら「受給完了に近づくか」で判断。*

## 1. 北極星 — 4目標の現在地と実受給額

{ns_section}

| 指標 | 今週 | 状態 |
|---|---|---|
| 実受給額(累計) | {total_amount:,} 円 | {'計測中' if total_amount else '受付開始前(LINE開設待ち)'} |
| 支援世帯数(受給報告) | {households} 世帯 | {'計測中' if households else '受付開始前(LINE開設待ち)'} |

受給報告が入り始めると、この表が自動で埋まります(data/fukugiiro/jukyu_reports.json / 検証済みのみ計上)。

{funnel_section}

## 3. 掲載・データ品質(自動集計)

| 指標 | 値 | KPI | 判定 |
|---|---|---|---|
| 掲載制度数 | {keisai} 件 | 常時{KPI_KEISAI}件以上 | {'✅' if keisai >= KPI_KEISAI else f'🟡 あと{KPI_KEISAI - keisai}件'} |
| 検証済み | {verified} 件({verified_rate:.0f}%) | 誤情報ゼロ | {'✅ 全件検証済み' if youkakunin == 0 else f'要確認 {youkakunin}件'} |
| 原文の裏取り | {_unconf_val} | 検証済み表示は全件が原文確認済み | {_unconf_judge} |
| データ鮮度 | {db.get('updated_at','?')} | 24時間以内 | {fresh_label} |
| 公開の安全装置 | {guard_val} | 公開中・持ち越しなし | {guard_judge} |
| 自己点検 | {_sc_val} | 新規の違反ゼロ | {_sc_judge} |
| 市町村ページ | {n_area} ページ | 41市町村 | {'✅' if n_area >= 41 else '🟡'} |
| 申請準備シート | {n_kit} ページ | 全制度 | {'✅' if n_kit >= keisai else '🟡'} |

カテゴリ別: {cat_line}

### 人の手が要る残件(自己点検より)

{_sc_todos}

{ops}
## 4. 品質・統制(ニドナシ機構 / eval)

- 失敗台帳: {daicho_txt}
- CI/検査: validate(スキーマ・整合・禁止表現)・check_lp(全ページ可視文言)・node test(診断ロジック9)= マージ必須ゲート
- 自律度: 金・契約=人間のみ / 公開・配信=承認後 / 収集・生成=自動+事後監査

## 5. 資産の積み上がり(再訪しやすさ)

- 診断のつづき機能・受給ずみマーク・準備シートのチェック/メモ保存 = すべて端末内保存(外部送信なし)
- SNS投稿下書き: posts/fukugiiro/(検証済み{verified}件から生成)。Instagram開設後に承認→投稿

## 6. 夫婦の週労働時間(手動記入)

> 今週の合計時間: ____ 時間(先週比 ____)
>
> *増えていたら「自動化の設計ミス」として記録する(yui.md)。数字を追うより仕組みで減らす。*

{kaizen_section(now)}
---

## 人間の次アクション(この週の依頼)

1. 上の**セクション0の一手**を進める(いまは最上位の詰まりを1つだけ)
2. ファネル(§2)を確認 — 自動取得済みなら最大離脱段を1つ見る/未取得なら手動で数値を記入
3. 週労働時間(§6)を記入
4. 改善の欄(§7)を見る — 今月の施策が未登録なら1つ決める / 判定待ちがあれば「続ける」か「戻す」を決める / 点検の数字が悪くなった項目を1つ見る

*本レポートは自動生成の初号機です。項目の過不足は月次レビューでユイさん+みがきの会が見直します。*
"""

    os.makedirs(OUT_DIR, exist_ok=True)
    path = os.path.join(OUT_DIR, f"{week_tag}_weekly.md")
    with open(path, "w", encoding="utf-8") as f:
        f.write(md)
    with open(os.path.join(OUT_DIR, "latest.md"), "w", encoding="utf-8") as f:
        f.write(md)
    print(f"週次レポート生成: {path}")
    print(f"  掲載{keisai}件 / 検証済み{verified}件 / 要確認{youkakunin}件 / 市町村{n_area} / シート{n_kit}")


if __name__ == "__main__":
    main()
