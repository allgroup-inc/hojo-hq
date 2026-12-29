/* 計測設定(1箇所)— 2026-08-24 小柳さん決裁: Plausible(402ロック)→ GA4へ切替。
   議事: docs/議事_20260824_計測GA4切替.md
   測定ID G-TQMX3MPFSR(プロパティ「もらいわすれ堂」・2026-08-24 小柳さん作成)で計測中。 */
/* 計測してよい範囲(2026-12-21 プライバシー保護。代表者承認: 連携 第53号-R §3)。
   ここに無いホスト・ページ・イベント・値は送らない(assets/fg-analytics.js)。
   - hosts: moradou.jp だけ。旧URLのページ・手元の確認環境では計測しない。
     旧URLのホスト名はここに書かない(公開工程が書き換えて条件が逆さまになるため)
   - pages: トップだけ。診断・準備シート・市町村・場面別・受給報告・訂正のページは計測しない
   - events: トップの入口のクリックだけ / props: ボタンの位置(pos)だけ
   止めるとき: hosts を [] にする(閲覧・制度検索・LINE の転送はそのまま動く) */
window.FG_ANALYTICS = {
  provider: "ga4", measurementId: "G-TQMX3MPFSR",
  hosts: ["moradou.jp"],
  pages: ["/", "/index.html"],
  events: ["line_add_click", "shindan_cta_click", "ig_click"],
  props: ["pos"]
};
/* LINE公式アカウント友だち追加URL(2026-07-24 開設・小柳遥さん) */
window.FG_LINE_URL = "https://allgroup-inc.github.io/hojo-hq/go/fg-shindan/"; /* lin.ee直貼り禁止: 変更は scripts/generate_go_pages.py */
/* LINEベーシックID: 設定すると「もらえた報告」がワンタップ送信になる(未設定時はコピー方式)
   2026-08-10 小柳さん共有(manager.line.biz のURLで確認: @634vbptr)。@は付けない */
window.FG_LINE_OA_ID = "634vbptr";
