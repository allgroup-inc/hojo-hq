/* もらいわすれ堂 計測ラッパー(プロバイダ非依存)
 * 設計・比較: リポジトリの docs/(計測レポート設計・計測ツール比較)
 * GA4切替: 2026-08-24 小柳さん決裁(Plausible 402ロックのため)。議事: docs/議事_20260824_計測GA4切替.md
 *
 * 2026-12-21 プライバシー保護(PR-A。代表者承認: 連携 第53号-R §3):
 * - 既定は「何も送らない」。次の一覧(analytics-config.js の window.FG_ANALYTICS)に
 *   すべて当てはまるときだけ GA4 を読み込む。
 *     hosts  … 計測してよいホスト(moradou.jp だけ)
 *     pages  … 計測してよいページの道筋(トップだけ)
 *     events … 送ってよいイベント名
 *     props  … イベントに付けてよい値の名前(ボタンの位置 pos だけ)
 *   一覧が無い・空・当てはまらないときは GA4 を読み込まない(外部への送信なし)。
 * - 旧URLのホスト名はここに書かない。公開工程(scripts/deploy_moradou.py)がホスト名を
 *   書き換えるため、「旧ホストなら止める」と書くと moradou.jp 向けでは条件が逆さまになる。
 *   「計測してよいホストの一覧」だけを持つ。
 * - 送る URL はクエリと # を落とし、utm_source / utm_medium / utm_campaign だけ残す。
 *   直前のページはオリジン(https://〜 のホスト部分)だけにする。
 * - 広告用の機能(Google シグナル・広告のパーソナライズ)は使わない。
 * - 止めるとき: analytics-config.js の hosts を空([])にする。サイトの閲覧・制度検索・
 *   LINE の転送は計測と無関係に動く。
 */
(function () {
  "use strict";
  var cfg = window.FG_ANALYTICS;
  var UTM = ["utm_source", "utm_medium", "utm_campaign"];
  var VALUE_RE = /^[A-Za-z0-9_-]{1,40}$/;

  function noop() {}
  window.fgTrack = noop;

  function list(x) { return Object.prototype.toString.call(x) === "[object Array]" ? x : []; }
  function has(arr, v) { for (var i = 0; i < arr.length; i++) if (arr[i] === v) return true; return false; }

  /* 自動巡回(おもてなし総点検・Lighthouse等の自動ブラウザ)は計測しない(2026-09-04) */
  if (typeof navigator !== "undefined" && navigator.webdriver) return;
  if (!cfg || cfg.provider !== "ga4" || !cfg.measurementId) return;

  var loc = window.location;
  var hosts = list(cfg.hosts), pages = list(cfg.pages), events = list(cfg.events), props = list(cfg.props);
  if (!has(hosts, loc.hostname)) return;
  if (!has(pages, loc.pathname)) return;

  function cleanLocation() {
    var keep = [];
    var q = (loc.search || "").replace(/^\?/, "");
    if (q) {
      var parts = q.split("&");
      for (var i = 0; i < parts.length; i++) {
        var kv = parts[i].split("=");
        var k = kv[0], v = "";
        try { v = decodeURIComponent((kv[1] || "").replace(/\+/g, " ")); } catch (e) { v = ""; }
        if (has(UTM, k) && VALUE_RE.test(v)) keep.push(k + "=" + encodeURIComponent(v));
      }
    }
    return loc.protocol + "//" + loc.host + loc.pathname + (keep.length ? "?" + keep.join("&") : "");
  }

  function referrerOrigin() {
    var r = document.referrer || "";
    var m = /^(https?:\/\/[^\/?#]+)/i.exec(r);
    return m ? m[1] : "";
  }

  var g = document.createElement("script");
  g.async = true;
  g.src = "https://www.googletagmanager.com/gtag/js?id=" + encodeURIComponent(cfg.measurementId);
  document.head.appendChild(g);
  window.dataLayer = window.dataLayer || [];
  window.gtag = window.gtag || function () { window.dataLayer.push(arguments); };
  window.gtag("js", new Date());
  window.gtag("config", cfg.measurementId, {
    transport_type: "beacon",
    allow_google_signals: false,
    allow_ad_personalization_signals: false,
    page_location: cleanLocation(),
    page_referrer: referrerOrigin()
  });
  window.fgTrack = function (name, p) {
    if (!has(events, name)) return;
    var out = {};
    if (p && typeof p === "object") {
      for (var k in p) {
        if (Object.prototype.hasOwnProperty.call(p, k) && has(props, k) &&
            typeof p[k] === "string" && VALUE_RE.test(p[k])) out[k] = p[k];
      }
    }
    try { window.gtag("event", name, out); } catch (e) {}
  };
})();
