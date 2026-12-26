#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
遥さん専用 IG投稿案ボード自動生成(SNSレビュー導線・2026-08-11 小柳さん指示)

data/fukugiiro/ig_neta.json(拡充ループの話題スキャンが更新)から、
site/staff/haruka/index.html を生成する。遥さんはこのページを開いて
キャプションをワンタップコピー→Instagramに貼るだけ。報告は投稿案メールへの返信で受ける
(2026-09-24 修正: それまでLINEでの返信をお願いしていたが、LINEは送信専用で
受信を処理する仕組みが無く、報告がどこにも残っていなかった)。

- /staff/ は robots.txt Disallow + sitemap 除外済みの内部領域(さらに noindex 付与)
- 投稿するかどうかの最終判断は遥さん/小柳さん(絶対ルール5。ここは提案まで)
- 各案の caution(断定禁止・要再照合)を必ずカード内に表示する

2026-12-21 遥さん編集型に切り替え(議事: docs/議事_20261221_IG運用を遥さん編集型に切り替え.md):
  遥さんはテーマ選び・公式ページでの確認・画像づくりを自分でしている。このページは
  「今週の投稿案」ではなく「テーマの候補」として見せる。週2本の目安・LINEでの連絡のお願いは外した
  (LINEは送信専用で返信を受け取れず、連絡はメールだけにする)。報告は「テーマ・投稿日・形式」。

2026-12-22 遥さんの答えに合わせて直す:
  候補は毎週入れ替える。市町村だけの制度は、対象の市町村と申請先を書いて載せる。
  新しく載った・内容が変わった制度に印を付ける。「投稿済みの制度の確認」欄を足す
  (遥さんから「ボードで投稿済みの制度を把握できますか」と聞かれた。それまでは無かった)。

2026-09-24 追加「確認ずみの事実」:
  遥さんから「ネタ出しより**投稿前の情報確認**に時間がかかる。制度によって自治体ごとに
  内容や条件が異なるので、出典を読んで誤解のない表現に整えてから画像を作っている」との
  回答があった。それまでボードは出典URLを渡して「発信前にここで最終確認」と書くだけで、
  こちらで照合済みの事実を渡していなかった。つまり**こちらが一度やった確認を、
  遥さんにもう一度やらせていた**。
  制度DB(seido.json)と出典URLで突き合わせ、照合済みの事実をカードに載せる。
  ただし照合できていないものを「確認ずみ」と見せるのは絶対ルール1違反なので、
  ①照合済み ②制度DBにあるが未照合 ③制度DBに無い の3つを必ず区別して出す。
"""
import datetime as dt
import json
import os

BASE = os.path.join(os.path.dirname(__file__), "..")
DATA = os.path.join(BASE, "data", "fukugiiro", "ig_neta.json")
SEIDO = os.path.join(BASE, "data", "fukugiiro", "seido.json")
OUT = os.path.join(BASE, "site", "staff", "haruka", "index.html")

# こちらの照合がこれより古ければ「読み直さずに使って大丈夫」とは言わない(check_ig_neta.py と同じ30日)。
# 2026-12-21: 146日前の照合に「改めて読み直さずに使っていただいて大丈夫です」と出していた
VERIFY_FRESH_DAYS = 30


def today_jst():
    return dt.datetime.now(dt.timezone(dt.timedelta(hours=9))).date()


def verify_age(s, today):
    try:
        return (today - dt.date.fromisoformat(s.get("verified_at") or "")).days
    except ValueError:
        return None


# カードに出す事実。(制度DBのキー, 見出し)
FACT_FIELDS = [
    ("name", "制度名"),
    ("issuer", "どこの制度か"),
    ("target_household", "だれが対象か"),
    ("amount_note", "いくら"),
    ("how_to_apply", "どこへ申し込むか"),
]


def norm_url(u):
    return (u or "").strip().rstrip("/")


def load_seido():
    """出典URL → 制度 の索引。制度DBが無くても止まらない(ボードは出せる)。"""
    try:
        with open(SEIDO, encoding="utf-8") as f:
            items = json.load(f).get("items", [])
    except (OSError, ValueError):
        return {}
    idx = {}
    for i in items:
        idx.setdefault(norm_url(i.get("source_url")), i)
        if i.get("id"):
            idx[i["id"]] = i
    return idx


def deadline_text(s):
    dl, dt = s.get("deadline"), s.get("deadline_type")
    if dl:
        return f"{dl}まで" + (f"({dt})" if dt else "")
    return dt or ""


def check_state(it, seido_idx):
    """照合の状態。ok=照合ずみ / warn=制度DBにあるが未照合 / unknown=制度DBに無い。"""
    s = seido_idx.get(it.get("seido_id")) or seido_idx.get(norm_url(it.get("source_url")))
    if not s:
        return "unknown"
    return "ok" if s.get("verified") else "warn"


def fact_block(it, seido_idx, today=None):
    """照合の状態を3つに分けて出す。未照合を「確認ずみ」に見せない(絶対ルール1)。"""
    s = seido_idx.get(it.get("seido_id")) or seido_idx.get(norm_url(it.get("source_url")))
    if not s:
        return ('<div class="facts unknown"><b>⚠️ この案は制度DBに載っていません</b>'
                '<p>こちらで照合できていない案です。出典を開いて、対象・金額・締切を'
                'ご確認のうえ投稿してください。</p></div>')

    rows = []
    for key, label in FACT_FIELDS:
        v = s.get(key)
        if v:
            rows.append(f"<dt>{esc(label)}</dt><dd>{esc(str(v))}</dd>")
    dl = deadline_text(s)
    if dl:
        rows.append(f"<dt>いつまで</dt><dd>{esc(dl)}</dd>")
    dl_html = "<dl>" + "".join(rows) + "</dl>" if rows else ""

    age = verify_age(s, today or today_jst())
    if s.get("verified") and (age is None or age > VERIFY_FRESH_DAYS):
        when = s.get("verified_at") or "(日付不明)"
        ago = f"・{age}日前" if age is not None else ""
        head = (f'<b>🕰 こちらの照合は{esc(when)}時点です{esc(ago)}</b>'
                '<p>時間がたっているため、制度の内容が変わっているかもしれません。'
                '下の内容は参考にとどめ、<strong>投稿前に公式ページで確認</strong>してください。</p>')
        cls = "warn"
    elif s.get("verified"):
        when = s.get("verified_at") or "(日付不明)"
        note = ("ここに書いてある範囲は、こちらで公式ページと突き合わせています。"
                "改めて読み直さずに使っていただいて大丈夫です。")
        # 照合済みでも、項目の中に「要確認」と書いてあるものは断定できない。
        # 箱の見出しだけ見て「全部確認ずみ」と読まれると、そこが事故になる
        if any("要確認" in str(s.get(k) or "") for k, _l in FACT_FIELDS):
            note += ("<br>ただし<b>「要確認」と書いてある項目だけは断定しないでください</b>"
                     "(制度はあるが、金額や条件までは詰め切れていない、という意味です)。")
        head = f'<b>✅ 原文と照合ずみです({esc(when)}時点)</b><p>{note}</p>'
        cls = "ok"
    else:
        head = ('<b>⚠️ 制度DBにはありますが、金額・締切は未照合です</b>'
                '<p>下の内容は参考です。金額や期限は断定せず、'
                '「詳しくは公式ページで」の形にしてください。</p>')
        cls = "warn"
    return f'<div class="facts {cls}">{head}{dl_html}</div>'


def esc(s):
    return (s or "").replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def main():
    with open(DATA, encoding="utf-8") as f:
        d = json.load(f)
    seido_idx = load_seido()
    # 照合ずみを先に出す(2026-09-24 小柳さん承認の選定方針)。
    # 旬のネタは未照合でも渡すが、❓として下に置き、番号は案の番号のまま変えない
    # (メール・LINEと案番号がずれると事故になる)。
    order = {"ok": 0, "warn": 1, "unknown": 2}
    items = sorted(d.get("items", []),
                   key=lambda it: (order[check_state(it, seido_idx)], it.get("no", 0)))
    cards = []
    for it in items:
        cap_full = it["caption"] + "\n\n" + it["hashtags"]
        badge = (f'<p class="chg">🆕 {esc(it["change"])}(こちらの制度データで、前の週と比べて)</p>'
                 if it.get("change") else "")
        where = ""
        if it.get("area") and it["area"] not in ("全国", "沖縄県"):
            where = (f'<p class="where">📍 対象: <b>{esc(it["area"])}</b> の制度です'
                     f'<br>申請先: {esc(it.get("apply_to") or "(公式ページでご確認ください)")}</p>')
        cards.append(f"""
<div class="card">
  <div class="no">候補{it['no']}</div>
  {badge}
  <h2>{esc(it['title'])}</h2>
  {where}
  <img class="igimg" src="img/ig{it['no']}.png" alt="投稿画像 案{it['no']}">
  <p class="hint">🖼 画像を使うときは: 長押し(PCは右クリック)→保存</p>
  {fact_block(it, seido_idx)}
  <div class="cap" id="cap{it['no']}">{esc(cap_full)}</div>
  <button class="copy" data-t="cap{it['no']}">キャプションをコピー</button>
  <p class="caution">⚠️ 投稿前の注意: {esc(it.get('caution',''))}<br>
  出典: <a href="{esc(it.get('source_url',''))}" rel="noopener" target="_blank">公式ページを開く</a></p>
</div>""")
    watch = d.get("posted_watch") or []
    rows = []
    for w in watch:
        notes = w.get("notes") or []
        info = w.get("info") or []
        mark = "🔔" if w.get("changed") else ("・" if (notes or info) else "✓")
        lines = list(notes)
        if not notes and w.get("seido_id"):
            lines.append("こちらの記録では、変化は見つかっていません")
        body = "<br>".join(esc(n) for n in lines + info)
        link = (f' <a href="{esc(w["source_url"])}" rel="noopener" target="_blank">公式ページ</a>'
                if w.get("source_url") else "")
        when = f'(こちらの照合日: {esc(w["verified_at"])})' if w.get("verified_at") else ""
        rows.append(f'<li><b>{mark} {esc(w.get("date_note") or w.get("date") or "")} {esc(w.get("title") or "")}</b>{link}'
                    f'<br><span>{body}{when}</span></li>')
    known = "" if d.get("changes_known") else (
        "<p>※ 前の週との比べ合わせは、次の週から始まります(今週は記録をとり始めたところです)。</p>")
    watch_html = (f"""<div class="watch"><h2>投稿済みの制度の確認</h2>
<p>遥さんからいただいたご報告をもとにした一覧です。こちらの制度データの上で、期限・内容・受付の終了・公式ページが開けるか、を毎週見ています。<b>遥さんが投稿で使ったページと同じとは限りません</b>。直しが要りそうな情報は、メールでもお知らせします。</p>
{known}<ul>{''.join(rows)}</ul></div>""" if watch else "")
    html = f"""<!DOCTYPE html>
<html lang="ja">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<meta name="robots" content="noindex, nofollow">
<title>テーマの候補 | もらいわすれ堂(遥さん専用)</title>
<style>
:root{{--p:#B9502F;--a:#F2C14E;--bg:#FFFBF4;--ink:#3B322B;--line:#EEE1D0;--muted:#6B5D4F}}
*{{margin:0;padding:0;box-sizing:border-box}}
body{{font-family:"Noto Sans JP","Hiragino Kaku Gothic ProN",Meiryo,sans-serif;background:var(--bg);color:var(--ink);font-size:16px;line-height:1.8;padding:20px 16px 60px}}
.wrap{{max-width:640px;margin:0 auto}}
h1{{font-size:1.2rem;color:var(--p);margin-bottom:4px}}
.sub{{font-size:.85rem;color:var(--muted);margin-bottom:18px}}
.card{{background:#fff;border:1px solid var(--line);border-radius:14px;padding:18px;margin-bottom:18px;box-shadow:0 1px 2px rgba(0,0,0,.04)}}
.no{{display:inline-block;background:var(--a);border-radius:999px;padding:2px 12px;font-weight:800;font-size:.85rem;margin-bottom:6px}}
h2{{font-size:1.02rem;margin-bottom:10px;line-height:1.5}}
.cap{{white-space:pre-wrap;background:#FBF5EC;border:1px dashed var(--line);border-radius:10px;padding:12px;font-size:.92rem;margin-bottom:10px}}
.facts{{border-radius:10px;padding:12px 14px;margin-bottom:12px;font-size:.88rem}}
.facts.ok{{background:#F1F7F0;border:1px solid #CADFC6}}
.facts.warn{{background:#FDF6E8;border:1px solid #EBD9AE}}
.facts.unknown{{background:#FBEDEA;border:1px solid #E8C7BE}}
.facts b{{display:block;margin-bottom:4px}}
.facts p{{color:var(--muted);margin-bottom:6px}}
.facts dl{{display:grid;grid-template-columns:auto 1fr;gap:2px 10px;margin:0}}
.facts dt{{color:var(--muted);white-space:nowrap}}
.facts dd{{margin:0}}
.copy{{display:block;width:100%;padding:12px;border-radius:999px;border:none;background:var(--p);color:#fff;font-weight:700;font-size:.95rem;cursor:pointer}}
.copy.done{{background:#0F5138}}
.igimg{{display:block;width:100%;height:auto;border-radius:10px;border:1px solid var(--line)}}
.hint{{font-size:.85rem;color:var(--muted);margin-top:10px}}
.caution{{font-size:.85rem;background:#FFF8E6;border:1px solid #EAD59A;border-radius:8px;padding:10px 12px;margin-top:8px}}
.caution a{{color:var(--p)}}
.chg{{display:inline-block;margin-left:6px;font-size:.82rem;color:#7A4A00;background:#FFF1D6;border-radius:999px;padding:2px 10px}}
.where{{font-size:.88rem;background:#EEF3FA;border:1px solid #C9D6EA;border-radius:8px;padding:8px 12px;margin-bottom:10px}}
.watch{{background:#fff;border:1px solid var(--line);border-radius:14px;padding:18px;margin-bottom:18px}}
.watch h2{{font-size:1.02rem;margin-bottom:8px}}
.watch p{{font-size:.88rem;color:var(--muted);margin-bottom:8px}}
.watch ul{{list-style:none;font-size:.9rem}}
.watch li{{border-top:1px solid var(--line);padding:8px 0}}
.watch li span{{color:var(--muted);font-size:.85rem}}
.watch a{{color:var(--p);font-size:.85rem}}
.howto{{background:#EAF5F0;border:1px solid #B7E0CF;border-radius:12px;padding:14px;font-size:.9rem;margin-bottom:20px}}
</style>
</head>
<body>
<div class="wrap">
<h1>🌈 今週のテーマの候補({esc(d.get('week',''))})</h1>
<p class="sub">更新: {esc(d.get('updated_at',''))} / 毎週入れ替えます(投稿された制度は外れます) / このページは検索に載らない内部ページです</p>
<div class="howto"><strong>このページについて</strong><br>
テーマと投稿の時期は、遥さんに決めていただきます。ここに並ぶのは、<b>まだ投稿していない制度</b>の候補です。<br>
・国と沖縄県全体の制度を中心にしています。<b>市町村だけの制度</b>は、対象の市町村と申請先を書いて載せています<br>
・🆕 の印は、こちらの制度データで<b>新しく載った・内容が変わった</b>制度です<br>
・こちらの照合は日付が古いものがあります。<b>金額・期限・条件は、投稿前に公式ページで確認</b>してください<br>
・投稿したら、メールの返信で<b>テーマ・投稿日・形式</b>(1枚・カルーセル・リールなど)を教えてください。下の「投稿済みの制度の確認」に加えます<br>
・この制度を調べてほしい、というご依頼もメールでどうぞ</div>
{''.join(cards)}
{watch_html}
<p class="sub">投稿の最終判断は遥さん・小柳さんにお任せします(ここは提案まで)。ご相談はメールでどうぞ。</p>
</div>
<script>
document.querySelectorAll('.copy').forEach(function(b){{
  b.addEventListener('click', function(){{
    var t = document.getElementById(b.dataset.t).textContent;
    if (navigator.clipboard) navigator.clipboard.writeText(t).then(function(){{
      b.textContent = 'コピーしました!'; b.classList.add('done');
      setTimeout(function(){{ b.textContent = 'キャプションをコピー'; b.classList.remove('done'); }}, 2000);
    }});
  }});
}});
</script>
</body>
</html>
"""
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, "w", encoding="utf-8") as f:
        f.write(html)
    print(f"遥さんボード生成: {len(d.get('items', []))}案 → site/staff/haruka/")


if __name__ == "__main__":
    main()
