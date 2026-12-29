#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
IG投稿案(data/ig_posts_mikata_draft.json)の1枚目の画像を作る。1080x1350(縦4:5)のJPEG。

- 入力: data/ig_posts_mikata_draft.json の制度名・締切・対象地域(本文と同じ値を使う)
- 出力: posts/ig_mikata/<seido_id>.jpg
- 金額は書かない(上限額は1億円未満の確認済みのみ。現状は「上限額は公式ページで確認」)
- 締切の時刻は generate_ig_posts_mikata.DEADLINE_TIME と同じ(確認済みの5件のみ)
- 配色は generate_images.py と同じブランド色。フォントは Noto CJK を優先。
"""
import json
import os
import re
import sys

from PIL import Image, ImageDraw, ImageFont

BASE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.join(BASE, "..")
sys.path.insert(0, ROOT)

from scripts.generate_ig_posts_mikata import _deadline_text  # noqa: E402

DRAFT = os.path.join(ROOT, "data", "ig_posts_mikata_draft.json")
OUT_DIR = os.path.join(ROOT, "posts", "ig_mikata")

W, H = 1080, 1350
PAD = 90
BG_TOP = (2, 28, 48)
BG_BOTTOM = (0, 51, 92)
GOLD = (248, 136, 0)
WHITE = (247, 245, 241)
NAVY = (0, 51, 92)
MUTED = (206, 220, 232)  # 補足文。背景に対して十分な明るさにする(細く見えないように)

# 優先順: Noto CJK(本番想定) → Windows の日本語フォント → この環境の文泉驛正黑(IPAより字が太い)。
# 太字の版が無い環境では、太字の文字だけ縁取り1pxで太く見せる(_sw)。
BOLD_CANDIDATES = [
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc",
    "/usr/share/fonts/opentype/noto/NotoSansCJKjp-Bold.otf",
    "/usr/share/fonts/truetype/noto/NotoSansCJK-Bold.ttc",
    "C:/Windows/Fonts/meiryob.ttc",
    "C:/Windows/Fonts/YuGothB.ttc",
    "/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc",
    "/usr/share/fonts/opentype/ipafont-gothic/ipag.ttf",
]
REG_CANDIDATES = [
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
    "/usr/share/fonts/opentype/noto/NotoSansCJKjp-Regular.otf",
    "/usr/share/fonts/truetype/noto/NotoSansCJK-Regular.ttc",
    "C:/Windows/Fonts/meiryo.ttc",
    "C:/Windows/Fonts/YuGothR.ttc",
    "/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc",
    "/usr/share/fonts/opentype/ipafont-gothic/ipag.ttf",
]


def _find(cands):
    for c in cands:
        if os.path.exists(c):
            return c
    raise SystemExit("[error] 日本語フォントが見つかりません(Noto CJK を入れてください)")


BOLD = _find(BOLD_CANDIDATES)
REG = _find(REG_CANDIDATES)


def font(bold, size):
    return ImageFont.truetype(BOLD if bold else REG, size)


def _sw(bold, size):
    """太字の縁取り幅。本物の太字フォントがあれば 0。無いときは大きめの太字だけ1px(2px以上は字が潰れる)。"""
    if not bold or "Bold" in BOLD or "YuGothB" in BOLD or "meiryob" in BOLD:
        return 0
    return 1 if size >= 40 else 0


NO_LINE_START = set("）)」』。、ー・ン")


def wrap(draw, text, f, max_w):
    """1文字ずつ折り返す。行頭に来てはいけない記号(）など)は、直前の1字と一緒に次の行へ送る。"""
    lines, cur = [], ""
    for ch in text:
        if draw.textlength(cur + ch, font=f) <= max_w:
            cur += ch
        elif ch in NO_LINE_START and len(cur) > 1:
            lines.append(cur[:-1])
            cur = cur[-1] + ch
        else:
            lines.append(cur)
            cur = ch
    if cur:
        lines.append(cur)
    return lines


def gradient():
    img = Image.new("RGB", (W, H), BG_TOP)
    px = img.load()
    for y in range(H):
        t = y / (H - 1)
        c = tuple(int(BG_TOP[i] + (BG_BOTTOM[i] - BG_TOP[i]) * t) for i in range(3))
        for x in range(W):
            px[x, y] = c
    return img


def clean_title(name):
    """表示用の制度名。【…】と（一般型）などの補足を外し、丸数字の番号は残す。"""
    s = re.sub(r"【[^】]*】", "", name or "")
    s = re.sub(r"（一般型）|\(一般型\)", "", s)
    return s.strip()


def render(item, out_path):
    img = gradient()
    d = ImageDraw.Draw(img)

    d.text((PAD, 80), "沖縄企業のミカタ", font=font(True, 40), fill=MUTED, stroke_width=_sw(True, 40), stroke_fill=MUTED)
    d.text((PAD, 134), "補助金・助成金の情報", font=font(False, 30), fill=MUTED)

    dl = _deadline_text({"id": item.get("seido_id"), "deadline": item.get("deadline")}) or "締切は公式ページで確認"
    badge_f = font(True, 42)
    bw = int(d.textlength(f"締切 {dl}", font=badge_f)) + 56
    d.rounded_rectangle([PAD, 230, PAD + bw, 230 + 86], radius=43, fill=GOLD)
    d.text((PAD + 28, 230 + 18), f"締切 {dl}", font=badge_f, fill=NAVY, stroke_width=_sw(True, 42), stroke_fill=NAVY)

    title_f = font(True, 64)
    y = 400
    for ln in wrap(d, clean_title(item.get("seido_name") or item.get("name")), title_f, W - 2 * PAD)[:5]:
        d.text((PAD, y), ln, font=title_f, fill=WHITE, stroke_width=_sw(True, 64), stroke_fill=WHITE)
        y += 84

    y += 40
    d.text((PAD, y), "対象: " + str(item.get("target_area") or "要確認"), font=font(True, 40), fill=WHITE, stroke_width=_sw(True, 40), stroke_fill=WHITE)
    y += 70
    d.text((PAD, y), "補助上限額は公式ページで確認（要確認）", font=font(False, 38), fill=MUTED)
    y += 56
    d.text((PAD, y), "補助率・対象条件も公式ページで確認してください", font=font(False, 34), fill=MUTED)

    band_top = H - 300
    d.rectangle([0, band_top, W, H - 150], fill=GOLD)
    cta_f = font(True, 46)
    cy = band_top + 26
    for ln in wrap(d, "うちが対象か、LINEで無料相談できます", cta_f, W - 2 * PAD):
        d.text((PAD, cy), ln, font=cta_f, fill=NAVY, stroke_width=_sw(True, 46), stroke_fill=NAVY)
        cy += 62

    d.text((PAD, H - 110),
           "出典: jGrants／公益財団法人 廃棄物・3R研究財団",
           font=font(False, 28), fill=MUTED)

    os.makedirs(os.path.dirname(out_path), exist_ok=True)
    img.save(out_path, "JPEG", quality=92)


def main():
    with open(DRAFT, encoding="utf-8") as f:
        d = json.load(f)
    items = d if isinstance(d, list) else d.get("drafts", d.get("items", []))
    made = []
    for it in items:
        sid = it.get("seido_id")
        out = os.path.join(OUT_DIR, f"{sid}.jpg")
        render(it, out)
        made.append(out)
    print(f"[ok] {len(made)} 枚を {os.path.relpath(OUT_DIR, ROOT)}/ に生成しました")


if __name__ == "__main__":
    main()
