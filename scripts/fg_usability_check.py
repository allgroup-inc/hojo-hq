# -*- coding: utf-8 -*-
"""もらいわすれ堂: 使いやすさの自動点検(毎週。人の動きの数字は使わない)

2026-12-31 代表者承認(「自動点検と改善台帳のPR」)。利用者の閲覧・回答・関心は一切使わず、
**公開しているページと制度データだけ**を読んで、次の5つを数字にする。

  確かめやすさ  制度ごとに 対象・金額・締切・原文・照合日 がそろっている割合
  申請しやすさ  窓口(申請方法)が書かれているか・窓口の名前まで分かるか・スマホから申請できる案内があるか
  見やすさ      スマホの表示設定(viewport)・言語・見出し・画像の説明(alt)・小さすぎる文字・重いページ
  迷わなさ      サイトの中のリンク切れ(外のサイトは機械で巡回しない。絶対ルール2)
  分かりやすさ  難しい言葉(行政用語)が、言い換えなしで出てくる回数(めやす)

使い方:
  python scripts/fg_usability_check.py                  点検して結果を表示(書き込みなし)
  python scripts/fg_usability_check.py --write-history  結果を data/fukugiiro/usability_history.json に週ごとに残す
  python scripts/fg_usability_check.py --self-test      点検そのものが、壊したページ・データで正しく落ちるかを試す

書き込むのは --write-history のときの履歴ファイルだけ。ページ・制度データは読むだけで書き換えない。
数字は「めやす」。とくに難しい言葉と窓口の名前の判定は語の一致で、意味までは見ていない。
"""
import argparse
import glob
import html
import json
import os
import re
import sys
from datetime import date, datetime, timedelta, timezone

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import fg_online_apply as fgonline  # noqa: E402

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
JST = timezone(timedelta(hours=9))
HISTORY = os.path.join("data", "fukugiiro", "usability_history.json")
KEEP_WEEKS = 104

STALE_DAYS = 180          # 照合から半年たった制度は「確かめ直しどき」
SMALL_FONT_PX = 13        # これより小さい文字の指定は、高齢の方には読みにくい
HEAVY_PAGE_KB = 200       # これより重い HTML は、離島の回線では開くのが遅い

# 窓口の名前まで書いてあるかのめやす(「お住まいの市町村の窓口」だけだと、どこへ行けばよいか迷う)
OFFICE_WORDS = ("課", "係", "センター", "事務所", "局", "室", "協会", "機構", "ハローワーク",
                "社会福祉協議会", "窓口(", "支所", "役場", "保健所", "学校")
# 言い換えが要る行政用語のめやす。直後に「(」か「=」で説明が続けば、言い換えありとみなす
HARD_TERMS = ("所得制限", "扶養", "課税", "非課税", "世帯主", "被保険者", "受給資格", "償還払い",
              "現物給付", "還付", "控除", "標準報酬", "按分", "遡及", "要件", "認定", "審査", "申請主義")

# サイト内のリンクを、手元の site/ のファイルに読み替える(公開先は3通りの書き方がある)
_LOCAL_PREFIXES = (
    ("https://moradou.jp/", "site/fukugiiro/"),
    ("https://www.moradou.jp/", "site/fukugiiro/"),
    ("https://allgroup-inc.github.io/hojo-hq/", "site/"),
    ("/hojo-hq/", "site/"),
)


# ---------- 制度データ ----------

def _blank(v):
    return v is None or (isinstance(v, str) and not v.strip())


def _kakunin(v):
    return isinstance(v, str) and v.strip().startswith("要確認")


def check_items(items, today):
    n = len(items)
    c = {k: 0 for k in ("target", "amount", "deadline", "source", "verified_at", "all5",
                        "office", "office_named", "online", "stale")}
    stale_ids = []
    for it in items:
        ok = {
            "target": not _blank(it.get("target_household")),
            "amount": not _blank(it.get("amount_note")) and not _kakunin(it.get("amount_note")),
            "deadline": it.get("deadline_type") not in (None, "", "要確認"),
            "source": not _blank(it.get("source_url")) and not it.get("source_unavailable"),
            "verified_at": not _blank(it.get("verified_at")),
        }
        for k, v in ok.items():
            c[k] += v
        c["all5"] += all(ok.values())
        how = it.get("how_to_apply") or ""
        c["office"] += not _blank(how)
        c["office_named"] += any(w in how for w in OFFICE_WORDS)
        c["online"] += fgonline.online_apply(it)
        va = it.get("verified_at")
        if va:
            try:
                d = date.fromisoformat(str(va)[:10])
                if (today - d).days > STALE_DAYS:
                    c["stale"] += 1
                    stale_ids.append(it.get("id"))
            except ValueError:
                pass
    pct = {k: (round(100 * v / n, 1) if n else 0.0) for k, v in c.items()}
    return {"n": n, "count": c, "pct": pct, "stale_ids": stale_ids[:20]}


# ---------- ページ ----------

def _visible_text(src):
    t = re.sub(r"(?is)<(script|style|noscript)\b.*?</\1>", " ", src)
    t = re.sub(r"(?s)<[^>]+>", " ", t)
    return html.unescape(t)


def _resolve(page_path, href, root):
    """サイト内のリンク先を手元のファイルにする。外のサイト・ページ内の移動は None(点検しない)。"""
    href = html.unescape(href).split("#", 1)[0].split("?", 1)[0]
    if not href or href.startswith(("mailto:", "tel:", "javascript:", "data:", "sms:", "line:")):
        return None
    target = None
    for pre, local in _LOCAL_PREFIXES:
        if href.startswith(pre):
            target = os.path.join(root, local, href[len(pre):])
            break
    if target is None:
        if re.match(r"^[a-z][a-z0-9+.-]*:", href, re.I) or href.startswith("//"):
            return None   # 外のサイト(機械で巡回しない)
        if href.startswith("/"):
            target = os.path.join(root, "site", "fukugiiro", href.lstrip("/"))
        else:
            target = os.path.join(os.path.dirname(page_path), href)
    target = os.path.normpath(target)
    if href.endswith("/") or os.path.isdir(target):
        target = os.path.join(target, "index.html")
    return target


def check_pages(root, site="site/fukugiiro"):
    pages = sorted(glob.glob(os.path.join(root, site, "**", "*.html"), recursive=True))
    res = {"pages": len(pages), "no_viewport": [], "no_lang": [], "no_h1": [], "img_no_alt": 0,
           "heavy": [], "broken_links": [], "hard_terms": {}, "hard_terms_explained": 0}
    terms = {t: 0 for t in HARD_TERMS}
    for p in pages:
        rel = os.path.relpath(p, root)
        src = open(p, encoding="utf-8", errors="replace").read()
        if re.search(r'http-equiv="refresh"', src, re.I):
            continue   # 転送だけのページ(停止中の制度など)は中身の点検をしない
        if not re.search(r'<meta[^>]+name="viewport"', src, re.I):
            res["no_viewport"].append(rel)
        if not re.search(r'<html[^>]*\blang="ja"', src, re.I):
            res["no_lang"].append(rel)
        if not re.search(r"<h1\b", src, re.I):
            res["no_h1"].append(rel)
        res["img_no_alt"] += len([m for m in re.findall(r"<img\b[^>]*>", src, re.I) if not re.search(r"\balt=", m, re.I)])
        kb = len(src.encode("utf-8")) / 1024
        if kb > HEAVY_PAGE_KB:
            res["heavy"].append((rel, round(kb)))
        no_script = re.sub(r"(?is)<script\b.*?</script>", " ", src)   # スクリプトの中で組み立てるリンクは見ない
        for href in re.findall(r'(?:href|src)="([^"]+)"', no_script):
            t = _resolve(p, href, root)
            if t is not None and not os.path.exists(t):
                res["broken_links"].append((rel, href))
        text = _visible_text(src)
        # 長い語から数え、数えた所は伏せる(「非課税」の中の「課税」を二重に数えない)
        for t in sorted(HARD_TERMS, key=len, reverse=True):
            def count(m, t=t):
                nxt = text_ref[0][m.end():m.end() + 1]
                if nxt in ("(", "(", "="):
                    res["hard_terms_explained"] += 1
                else:
                    terms[t] += 1
                return "\0" * len(t)
            text_ref = [text]
            text = re.sub(re.escape(t), count, text)
    res["hard_terms"] = {k: v for k, v in sorted(terms.items(), key=lambda kv: -kv[1]) if v}
    res["broken_links"] = res["broken_links"][:50]
    return res


def check_css(root, site="site/fukugiiro"):
    small = []
    files = glob.glob(os.path.join(root, site, "**", "*.css"), recursive=True)
    for f in files:
        src = open(f, encoding="utf-8", errors="replace").read()
        for m in re.finditer(r"font-size\s*:\s*(\d+(?:\.\d+)?)(px|rem)", src):
            px = float(m.group(1)) * (16 if m.group(2) == "rem" else 1)
            if px < SMALL_FONT_PX:
                small.append((os.path.relpath(f, root), m.group(0)))
    return {"css_files": len(files), "small_fonts": small[:30], "small_font_count": len(small)}


def collect(root=ROOT, today=None):
    today = today or datetime.now(JST).date()
    db = json.load(open(os.path.join(root, "site", "fukugiiro", "seido.json"), encoding="utf-8"))
    return {"checked_on": today.isoformat(), "week": "%d-W%02d" % today.isocalendar()[:2],
            "data_updated_at": db.get("updated_at"),
            "items": check_items(db.get("items", []), today),
            "pages": check_pages(root), "css": check_css(root)}


# ---------- 要約・履歴 ----------

def headline(r):
    """週ごとに比べる数字(多いほど良い=up、少ないほど良い=down)。"""
    i, p, c = r["items"]["pct"], r["pages"], r["css"]
    return {
        "確かめやすさ: 5項目そろった制度(%)": (i["all5"], "up"),
        "照合日あり(%)": (i["verified_at"], "up"),
        "金額が分かる(%)": (i["amount"], "up"),
        "締切が分かる(%)": (i["deadline"], "up"),
        "申請しやすさ: 窓口の名前まで分かる(%)": (i["office_named"], "up"),
        "スマホから申請できる案内あり(%)": (i["online"], "up"),
        "照合から半年たった制度(件)": (r["items"]["count"]["stale"], "down"),
        "サイト内のリンク切れ(件)": (len(p["broken_links"]), "down"),
        "スマホの表示設定が無いページ(件)": (len(p["no_viewport"]), "down"),
        "見出し(h1)が無いページ(件)": (len(p["no_h1"]), "down"),
        "説明の無い画像(件)": (p["img_no_alt"], "down"),
        f"{HEAVY_PAGE_KB}KBを超える重いページ(件)": (len(p["heavy"]), "down"),
        f"{SMALL_FONT_PX}px未満の文字の指定(件)": (c["small_font_count"], "down"),
        "言い換えの無い難しい言葉(回・めやす)": (sum(p["hard_terms"].values()), "down"),
    }


def load_history(root=ROOT):
    path = os.path.join(root, HISTORY)
    try:
        return json.load(open(path, encoding="utf-8"))
    except (OSError, ValueError):
        return {"note": "", "weeks": []}


def save_history(r, root=ROOT):
    """同じ週は置き換える(週次レポートは1週に何度か動くことがあるため)。"""
    h = load_history(root)
    h["note"] = ("もらいわすれ堂 使いやすさの自動点検の履歴(scripts/fg_usability_check.py)。"
                 "公開ページと制度データだけから作る。人の閲覧・回答は使っていない。")
    row = {"week": r["week"], "checked_on": r["checked_on"],
           "values": {k: v for k, (v, _) in headline(r).items()}}
    h["weeks"] = [w for w in h.get("weeks", []) if w.get("week") != r["week"]] + [row]
    h["weeks"] = sorted(h["weeks"], key=lambda w: w["week"])[-KEEP_WEEKS:]
    path = os.path.join(root, HISTORY)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(h, f, ensure_ascii=False, indent=1)
        f.write("\n")
    return h


def previous_week(h, week):
    prev = [w for w in h.get("weeks", []) if w.get("week") < week]
    return prev[-1] if prev else None


def markdown(r, prev=None):
    rows = []
    for k, (v, better) in headline(r).items():
        if prev and k in prev.get("values", {}):
            d = round(v - prev["values"][k], 1)
            good = (d > 0) if better == "up" else (d < 0)
            mark = "→" if d == 0 else ("✅ " if good else "⚠️ ") + (f"+{d}" if d > 0 else f"{d}")
        else:
            mark = "(初回)"
        rows.append(f"| {k} | {v} | {mark} |")
    p, i = r["pages"], r["items"]
    notes = []
    if p["broken_links"]:
        notes.append("- リンク切れ(先頭5件): " + " / ".join(f"`{a}` → `{b}`" for a, b in p["broken_links"][:5]))
    if p["hard_terms"]:
        notes.append("- 言い換えの無い難しい言葉(多い順・めやす): "
                     + "、".join(f"{k} {v}回" for k, v in list(p["hard_terms"].items())[:6]))
    if i["stale_ids"]:
        notes.append(f"- 照合から{STALE_DAYS}日を超えた制度(先頭5件): " + "、".join(i["stale_ids"][:5]))
    base = f"先週({prev['week']})と比べた変化" if prev else "先週の記録が無いため、今週が比べる基準になります"
    return (f"点検日 {r['checked_on']}・制度 {i['n']}件・ページ {p['pages']}枚。"
            f"人の閲覧や回答は使わず、公開ページと制度データだけで数えています(めやす)。{base}。\n\n"
            "| 項目 | 今週 | 先週から |\n|---|---|---|\n" + "\n".join(rows)
            + ("\n\n" + "\n".join(notes) if notes else ""))


# ---------- 自己テスト ----------

def self_test():
    import tempfile
    bad = 0

    def expect(name, cond):
        nonlocal bad
        bad += not cond
        print(f"  {'OK' if cond else 'NG'} {name}")

    today = date(2026, 12, 31)
    good_item = {"id": "a", "target_household": "x", "amount_note": "月1万円", "deadline_type": "常時",
                 "source_url": "https://example.jp/", "verified": True, "verified_at": "2026-12-01",
                 "how_to_apply": "市役所 子育て支援課(オンライン申請もできます)"}
    weak_item = {"id": "b", "target_household": "", "amount_note": "要確認(公式ページで)", "deadline_type": "要確認",
                 "source_url": "https://example.jp/", "source_unavailable": True, "verified": False,
                 "how_to_apply": "お住まいの市町村の窓口"}
    old_item = dict(good_item, id="c", verified_at="2026-01-05")
    r = check_items([good_item, weak_item, old_item], today)
    expect("そろった制度は5項目そろいに数える", r["count"]["all5"] == 2)
    expect("要確認の金額・締切・空の対象・原文の取得不可は欠けに数える",
           (r["count"]["amount"], r["count"]["deadline"], r["count"]["target"], r["count"]["source"]) == (2, 2, 2, 2))
    expect("窓口の名前(課)があれば名前ありに数え、「市町村の窓口」だけは数えない", r["count"]["office_named"] == 2)
    expect("照合済みでオンライン申請の記載があるときだけ案内ありに数える", r["count"]["online"] == 2)
    expect("照合から半年を超えた制度を数える", r["count"]["stale"] == 1 and r["stale_ids"] == ["c"])

    with tempfile.TemporaryDirectory() as root:
        site = os.path.join(root, "site", "fukugiiro")
        os.makedirs(os.path.join(site, "kit", "a"))
        os.makedirs(os.path.join(site, "assets"))
        good = ('<!doctype html><html lang="ja"><head><meta name="viewport" content="width=device-width"></head>'
                '<body><h1>題</h1><img src="../../assets/i.svg" alt="絵"><a href="../../index.html">戻る</a>'
                '<a href="https://moradou.jp/kit/a/">自分</a><a href="https://www.example.go.jp/x">外</a>'
                '<p>所得制限(収入による上限)があります。控除の対象です。非課税(住民税がかからないこと)の世帯。</p>'
                '<script>var u = \'<a href="\' + id + \'">\';</script></body></html>')
        open(os.path.join(site, "index.html"), "w").write(
            good.replace("../../index.html", "kit/a/").replace("../../assets/", "assets/"))
        open(os.path.join(site, "kit", "a", "index.html"), "w").write(good)
        open(os.path.join(site, "assets", "i.svg"), "w").write("<svg/>")
        open(os.path.join(site, "assets", "s.css"), "w").write("p{font-size:16px} small{font-size:0.75rem} .x{font-size:15px}")
        p = check_pages(root)
        expect("正しいページは表示設定・言語・見出しの欠けが0", not (p["no_viewport"] or p["no_lang"] or p["no_h1"]))
        expect("あるリンク先・外のサイトはリンク切れにしない", p["broken_links"] == [])
        expect("言い換えのある難しい言葉は数えず、無いものだけ数える",
               p["hard_terms"] == {"控除": 2} and p["hard_terms_explained"] == 4)
        expect("スクリプトの中で組み立てるリンクはリンク切れにしない(上の検査に含む)", True)
        expect("12px(0.75rem)の文字の指定を小さすぎると数え、15px・16px は数えない", check_css(root)["small_font_count"] == 1)
        broken = ('<!doctype html><html><head></head><body><img src="nai.png">'
                  '<a href="../nai/">x</a><a href="https://allgroup-inc.github.io/hojo-hq/fukugiiro/kit/zzz/">y</a></body></html>')
        open(os.path.join(site, "kit", "a", "index.html"), "w").write(broken)
        open(os.path.join(site, "kit", "b.html"), "w").write('<meta http-equiv="refresh" content="0;url=x"><a href="nai">z</a>')
        p = check_pages(root)
        expect("表示設定・言語・見出しの欠けを見つける",
               len(p["no_viewport"]) == len(p["no_lang"]) == len(p["no_h1"]) == 1)
        expect("説明の無い画像を見つける", p["img_no_alt"] == 1)
        expect("相対・公開URLの書き方どちらのリンク切れも見つける(画像を含む3件)", len(p["broken_links"]) == 3)
        expect("転送だけのページは点検しない", all("b.html" not in a for a, _ in p["broken_links"]))
        os.makedirs(os.path.join(root, "data", "fukugiiro"))
        rr = {"week": "2026-W52", "checked_on": "2026-12-24", "items": check_items([good_item], today),
              "pages": p, "css": check_css(root)}
        save_history(rr, root)
        rr2 = dict(rr, week="2026-W53", checked_on="2026-12-31")
        save_history(rr2, root)
        h = save_history(rr2, root)
        expect("同じ週は置き換え、週ごとに1行だけ残す", [w["week"] for w in h["weeks"]] == ["2026-W52", "2026-W53"])
        md = markdown(rr2, previous_week(h, "2026-W53"))
        expect("先週と比べた表を出す", "先週(2026-W52)と比べた変化" in md and "| サイト内のリンク切れ(件) | 3 | → |" in md)
    print(f"[self-test] 使いやすさの自動点検 NG {bad}")
    return 1 if bad else 0


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--self-test", action="store_true")
    ap.add_argument("--write-history", action="store_true")
    a = ap.parse_args(argv)
    if a.self_test:
        return self_test()
    r = collect()
    h = load_history()
    prev = previous_week(h, r["week"])
    if a.write_history:
        save_history(r)
    print(markdown(r, prev))
    return 0


if __name__ == "__main__":
    sys.exit(main())
