// フクギイロ 診断ロジック トラジェクトリeval(診断フロー設計v1のeval設計に準拠)
// CI(fukugiiro-ci.yml)で node --test により実行。落ちたらマージ不可。
import { test } from "node:test";
import assert from "node:assert/strict";
import { createRequire } from "node:module";
import { readFileSync } from "node:fs";

const require = createRequire(import.meta.url);
const { matchSeido, summarize, estimateAmounts, rangeText, todayJST, deadlinePassed, deadlineText } = require("../site/fukugiiro/shindan/logic.js");

const db = JSON.parse(readFileSync(new URL("../data/fukugiiro/seido.json", import.meta.url), "utf-8"));
const items = db.items;

const names = (rs) => rs.map((r) => r.item.name);

test("正例: 那覇市・子2人(小学生)は児童手当が出る", () => {
  const rs = matchSeido(items, { municipality: "那覇市", children: 2, childAges: ["小学生"], lifeEvents: [] });
  assert.ok(names(rs).some((n) => n.includes("児童手当")), "児童手当が出るべき");
});

test("負例: 子0人・イベントなしでは子育て制度が出ない", () => {
  const rs = matchSeido(items, { municipality: "那覇市", children: 0, childAges: [], lifeEvents: [] });
  assert.ok(!names(rs).some((n) => n.includes("児童手当")), "児童手当が出てはいけない");
});

test("守り: 医療・健康カテゴリ(高額療養費等)は診断結果に出ない", () => {
  const rs = matchSeido(items, { municipality: "那覇市", children: 2, childAges: ["小学生"], lifeEvents: ["病気・けが"] });
  assert.ok(rs.every((r) => r.item.category !== "医療・健康"), "医療・健康は診断から除外");
});

test("失業イベントで住居確保給付金・求職者支援が「高」で出る", () => {
  const rs = matchSeido(items, { municipality: "沖縄市", children: 0, childAges: [], lifeEvents: ["失業"] });
  const high = rs.filter((r) => r.likelihood === "高").map((r) => r.item.name);
  assert.ok(high.some((n) => n.includes("住居確保給付金")));
});

test("妊娠・出産イベントは子0人でも妊婦向け給付が出る", () => {
  const rs = matchSeido(items, { municipality: "浦添市", children: 0, childAges: [], lifeEvents: ["妊娠・出産"] });
  assert.ok(names(rs).some((n) => n.includes("出産") || n.includes("妊婦")), "妊娠・出産系が出るべき");
});

test("教育: 高校生の子がいる世帯に就学支援金系が出る", () => {
  const rs = matchSeido(items, { municipality: "うるま市", children: 1, childAges: ["高校生"], lifeEvents: [] });
  assert.ok(names(rs).some((n) => n.includes("就学支援") || n.includes("修学支援") || n.includes("奨学給付金")));
});

test("教育: 未就学児のみの世帯に高校向け制度は出ない", () => {
  const rs = matchSeido(items, { municipality: "うるま市", children: 1, childAges: ["未就学"], lifeEvents: [] });
  assert.ok(!names(rs).some((n) => n.includes("就学支援金")));
});

test("禁止表現: 出力ラベルと制度文言に断定語が含まれない", () => {
  const forbidden = ["必ずもらえる", "絶対", "審査なし", "誰でももらえる", "確実にもらえる"];
  const rs = matchSeido(items, { municipality: "那覇市", children: 3, childAges: ["未就学", "小学生", "高校生"], lifeEvents: ["妊娠・出産", "失業", "入園・入学"] });
  for (const r of rs) {
    const textAll = [r.likelihood, r.item.name, r.item.target_household, r.item.amount_note, r.item.notes].join(" ");
    for (const w of forbidden) assert.ok(!textAll.includes(w), `禁止語 ${w}`);
  }
});

test("安定性: 高が中より先に並ぶ", () => {
  const rs = matchSeido(items, { municipality: "那覇市", children: 1, childAges: ["未就学"], lifeEvents: ["妊娠・出産"] });
  const firstMid = rs.findIndex((r) => r.likelihood === "中");
  const lastHigh = rs.map((r) => r.likelihood).lastIndexOf("高");
  if (firstMid >= 0 && lastHigh >= 0) assert.ok(lastHigh < firstMid);
});

test("summarize: 高/中/合計を正しく数える", () => {
  const rs = [
    { item: { name: "A" }, likelihood: "高" },
    { item: { name: "B" }, likelihood: "高" },
    { item: { name: "C" }, likelihood: "中" },
  ];
  assert.deepEqual(summarize(rs), { total: 3, high: 2, mid: 1 });
});

test("summarize: 空配列はすべて0", () => {
  assert.deepEqual(summarize([]), { total: 0, high: 0, mid: 0 });
});

test("summarize: matchSeido の実結果と整合(合計=件数)", () => {
  const rs = matchSeido(items, { municipality: "那覇市", children: 2, childAges: ["小学生"], lifeEvents: ["入園・入学"] });
  const s = summarize(rs);
  assert.equal(s.total, rs.length);
  assert.equal(s.high + s.mid, rs.length);
});

// ── 金額の目安(参考値) 議事_20261202_診断結果の金額目安 ──
const est = (a) => estimateAmounts(matchSeido(items, a), a);

test("金額: 子1人(小学生)の児童手当は年12万円ちょうど", () => {
  const e = est({ municipality: "那覇市", children: 1, childAges: ["小学生"], lifeEvents: [] });
  const l = e.lines.find((x) => x.label === "児童手当");
  assert.equal(l.lo, 120000); assert.equal(l.hi, 120000);
});

test("金額: 子2人(未就学・小学生)は下限24万・上限30万(3歳未満の可能性ぶん)", () => {
  const e = est({ municipality: "那覇市", children: 2, childAges: ["未就学", "小学生"], lifeEvents: [] });
  const l = e.lines.find((x) => x.label === "児童手当");
  assert.equal(l.lo, 240000); assert.equal(l.hi, 300000);
});

test("金額: 子3人以上は第3子加算を上限側だけに入れる", () => {
  const e = est({ municipality: "沖縄市", children: 3, childAges: ["小学生", "中学生", "高校生"], lifeEvents: [] });
  const l = e.lines.find((x) => x.label === "児童手当");
  assert.equal(l.lo, 360000); assert.equal(l.hi, 600000);
});

test("金額: 大学生だけの世帯に児童手当の金額は出ない", () => {
  const e = est({ municipality: "那覇市", children: 1, childAges: ["大学・専門"], lifeEvents: ["入園・入学"] });
  assert.ok(!e.lines.some((x) => x.label === "児童手当"));
});

test("金額: 子0人・妊娠中は1回だけ10万円、毎年の金額は0", () => {
  const e = est({ municipality: "浦添市", children: 0, childAges: [], lifeEvents: ["妊娠・出産"] });
  assert.equal(e.onceLo, 100000); assert.equal(e.yearlyHi, 0);
});

test("金額: 高校生がいると就学支援金を公立〜私立の幅で出す", () => {
  const e = est({ municipality: "うるま市", children: 1, childAges: ["高校生"], lifeEvents: [] });
  const l = e.lines.find((x) => x.label.startsWith("高等学校等就学支援金"));
  assert.equal(l.lo, 118800); assert.equal(l.hi, 457200);
});

test("金額: 子0人・イベントなしなら目安は出さない(0件)", () => {
  const e = est({ municipality: "那覇市", children: 0, childAges: [], lifeEvents: [] });
  assert.equal(e.counted, 0);
});

test("金額: 下限が上限を超えることはない(全組み合わせ)", () => {
  const AG = ["未就学", "小学生", "中学生", "高校生", "大学・専門"];
  for (let n = 0; n <= 3; n++) for (let m = 0; m < 32; m++) {
    const ages = AG.filter((_, i) => m & (1 << i));
    const e = est({ municipality: "那覇市", children: n, childAges: ages, lifeEvents: ["妊娠・出産", "入園・入学"] });
    for (const l of e.lines) assert.ok(l.lo <= l.hi && l.lo >= 0, JSON.stringify({ n, ages, l }));
  }
});

test("金額: 表示は幅つき・断定語なし", () => {
  assert.equal(rangeText(120000, 120000), "約12万円");
  assert.equal(rangeText(240000, 300000), "約24万円〜30万円");
  assert.equal(rangeText(118800, 457200), "約11.8万円〜45.8万円");
});

test("金額: 子2人がどちらも小学生なら児童手当は年24万円", () => {
  const e = est({ municipality: "那覇市", children: 2, childAges: ["小学生"], lifeEvents: [] });
  const l = e.lines.find((x) => x.label === "児童手当");
  assert.equal(l.lo, 240000); assert.equal(l.hi, 240000);
});

// ── 並び順と絞り込み(2026-12 おもてなし総点検の指摘) ──
// 診断は世帯の形(ひとり親かどうか)を聞かない。聞いていないのに、ふたり親の世帯の
// 「まずはこの1件から」にひとり親向け制度が出ると「自分向けではない」と感じさせてしまう。
const SPECIFIC = /ひとり親|母子|父子|寡婦|児童扶養手当/;

test("並び順: 子2人・回答なしの世帯で、最初の1件はひとり親向けではない", () => {
  const rs = matchSeido(items, { municipality: "南風原町", children: 2, childAges: [], lifeEvents: [] });
  assert.ok(rs.length > 0);
  assert.ok(!SPECIFIC.test(rs[0].item.name), `最初の1件: ${rs[0].item.name}`);
});

test("並び順: 同じ可能性なら、誰でも対象の制度(児童手当)がひとり親向けより先", () => {
  const rs = matchSeido(items, { municipality: "那覇市", children: 1, childAges: ["小学生"], lifeEvents: [] });
  const ns = names(rs);
  const jido = ns.findIndex((n) => n === "児童手当");
  const firstSpecific = ns.findIndex((n) => SPECIFIC.test(n));
  assert.ok(jido >= 0, "児童手当が出るべき");
  if (firstSpecific >= 0) assert.ok(jido < firstSpecific, "児童手当がひとり親向けより後ろにある");
});

test("絞り込み: 妊娠・出産だけが対象の制度は、妊娠・出産を選んでいないと出ない", () => {
  const rs = matchSeido(items, { municipality: "那覇市", children: 2, childAges: ["小学生"], lifeEvents: [] });
  const leaked = rs.filter((r) => {
    const ev = r.item.life_events || [];
    return ev.length === 1 && ev[0] === "妊娠・出産";
  }).map((r) => r.item.name);
  assert.deepEqual(leaked, [], `出てはいけない: ${leaked.join(" / ")}`);
});

test("絞り込み: 妊娠・出産を選べば、出産育児一時金は「高」で出る", () => {
  const rs = matchSeido(items, { municipality: "那覇市", children: 1, childAges: ["未就学"], lifeEvents: ["妊娠・出産"] });
  const r = rs.find((x) => x.item.name === "出産育児一時金");
  assert.ok(r, "出産育児一時金が出るべき");
  assert.equal(r.likelihood, "高");
});

test("絞り込み: 子どもがいない世帯に、ひとり親向けの制度は出ない", () => {
  const rs = matchSeido(items, { municipality: "那覇市", children: 0, childAges: [], lifeEvents: ["失業", "就職・転職"] });
  const leaked = names(rs).filter((n) => /ひとり親|母子家庭|母子父子/.test(n));
  assert.deepEqual(leaked, [], `出てはいけない: ${leaked.join(" / ")}`);
});

test("絞り込み: 子どもがいて失業を選んだ世帯には、ひとり親就労の支援も残る(入口を消さない)", () => {
  const rs = matchSeido(items, { municipality: "那覇市", children: 1, childAges: ["小学生"], lifeEvents: ["失業"] });
  assert.ok(names(rs).some((n) => n.includes("ひとり親就労チャレンジ")));
});

// 締切の表示(2026-12-15): 収集が遅れても、締切を過ぎた制度に注意書きを添える
test("締切: 日本時間の日付で判定する(UTC 14:59 は同じ日、15:00 で翌日)", () => {
  assert.equal(todayJST(Date.UTC(2026, 11, 18, 14, 59)), "2026-12-18");
  assert.equal(todayJST(Date.UTC(2026, 11, 18, 15, 0)), "2026-12-19");
});

test("締切: 当日は受付中、翌日から過ぎた扱い", () => {
  const it = { deadline_type: "期限あり", deadline: "2026-12-18" };
  assert.equal(deadlinePassed(it, "2026-12-17"), false);
  assert.equal(deadlinePassed(it, "2026-12-18"), false, "締切日の当日は受付中");
  assert.equal(deadlinePassed(it, "2026-12-19"), true);
});

test("締切: 期限のない制度・日付が読めない締切は過ぎた扱いにしない", () => {
  assert.equal(deadlinePassed({ deadline_type: "常時", deadline: "2026-01-01" }, "2026-12-19"), false);
  assert.equal(deadlinePassed({ deadline_type: "期限あり", deadline: null }, "2026-12-19"), false);
  assert.equal(deadlinePassed({ deadline_type: "期限あり", deadline: "要確認" }, "2026-12-19"), false);
  assert.equal(deadlineText("2026-12-18"), "2026年12月18日");
});

// ── 学びの制度の学校段階 議事_20261218_子どもの学びの入口と診断.md(固定データで試す) ──
const EDU = [
  { id: "t-shugaku", name: "テスト 就学援助", category: "教育", area: "全国", life_events: ["入園・入学", "子育て", "低所得・生活苦"], school_stages: ["小学生", "中学生"] },
  { id: "t-koko", name: "テスト 高校生等奨学給付金", category: "教育", area: "全国", life_events: ["入園・入学", "低所得・生活苦"], school_stages: ["高校生"] },
  { id: "t-old", name: "テスト 段階なし(古いデータ)", category: "教育", area: "全国", life_events: ["入園・入学", "子育て"] },
];
const eduNames = (a) => names(matchSeido(EDU, Object.assign({ municipality: "読谷村", children: 1, lifeEvents: [] }, a)));

test("学び: 小学生の家庭には、入学を選ばなくても小・中学生向けの制度が出る", () => {
  assert.deepEqual(eduNames({ childAges: ["小学生"], lifeEvents: ["低所得・生活苦"] }), ["テスト 就学援助"]);
});

test("学び: 小学生だけの家庭に、高校生向けの制度は出さない(入学を選んだときを除く)", () => {
  assert.ok(!eduNames({ childAges: ["小学生"] }).includes("テスト 高校生等奨学給付金"));
  assert.ok(eduNames({ childAges: ["小学生"], lifeEvents: ["入園・入学"] }).includes("テスト 高校生等奨学給付金"));
});

test("学び: 高校生の家庭に、小・中学生だけの制度は出さない", () => {
  const n = eduNames({ childAges: ["高校生"] });
  assert.ok(n.includes("テスト 高校生等奨学給付金"));
  assert.ok(!n.includes("テスト 就学援助"));
});

test("学び: 段階の無い制度は従来どおり(高校生・大学等か入学のとき)", () => {
  assert.ok(!eduNames({ childAges: ["小学生"] }).includes("テスト 段階なし(古いデータ)"));
  assert.ok(eduNames({ childAges: ["高校生"] }).includes("テスト 段階なし(古いデータ)"));
});

test("学び: 子どもがいない世帯には出さない", () => {
  assert.deepEqual(names(matchSeido(EDU, { municipality: "読谷村", children: 0, childAges: [], lifeEvents: ["低所得・生活苦"] })), []);
});

// ---- 2026-12-19 診断の取りこぼし点検(E): 子育ての制度の年齢と、障がいの制度 ----
// 議事_20261219_診断の絞り込み_子育ての年齢と障がい.md
const { CHILD_AGE_BANDS } = require("../site/fukugiiro/shindan/logic.js");
const ids = (rs) => rs.map((r) => r.item.id);

test("年齢の表: 載っている制度はすべて制度データにあり、子育ての制度である", () => {
  const byId = Object.fromEntries(items.map((it) => [it.id, it]));
  for (const id of Object.keys(CHILD_AGE_BANDS)) {
    assert.ok(byId[id], `${id} が制度データに無い`);
    assert.equal(byId[id].category, "子育て", `${id} は子育ての制度ではない`);
  }
});

test("高校生だけの家庭に、乳幼児向けの制度(出産・子育て応援給付金・保育の無償化)が出ない", () => {
  const rs = ids(matchSeido(items, { municipality: "宜野湾市", children: 1, childAges: ["高校生"], lifeEvents: [] }));
  assert.ok(!rs.includes("fk-kuni-shussan-ouen"));
  assert.ok(!rs.includes("fk-kuni-hoiku-mushoka"));
  assert.ok(rs.includes("fk-kuni-jidoteate"), "児童手当は高校生年代まで出る");
});

test("大学生だけの家庭に、児童手当・多良間村のこども医療費(高校生まで)が出ない", () => {
  const rs = ids(matchSeido(items, { municipality: "多良間村", children: 1, childAges: ["大学・専門"], lifeEvents: [] }));
  assert.ok(!rs.includes("fk-kuni-jidoteate"));
  assert.ok(!rs.includes("fk-tarama-kodomo-iryo"));
});

test("未就学の家庭には、出産・子育て応援給付金と保育の無償化が出る", () => {
  const rs = ids(matchSeido(items, { municipality: "那覇市", children: 1, childAges: ["未就学"], lifeEvents: [] }));
  assert.ok(rs.includes("fk-kuni-shussan-ouen"));
  assert.ok(rs.includes("fk-kuni-hoiku-mushoka"));
});

test("上の子が中学生でも、妊娠・出産を選べば妊娠・出産の制度は出る", () => {
  const rs = ids(matchSeido(items, { municipality: "那覇市", children: 1, childAges: ["中学生"], lifeEvents: ["妊娠・出産"] }));
  assert.ok(rs.includes("fk-kuni-shussan-ouen"));
});

test("年齢を答えていないときは、年齢で絞らない(今までどおり)", () => {
  const rs = ids(matchSeido(items, { municipality: "那覇市", children: 1, childAges: [], lifeEvents: [] }));
  assert.ok(rs.includes("fk-kuni-shussan-ouen"));
});

test("障がいの制度は、ほかの状況を持っていても診断に出ない(特別児童扶養手当・障害児福祉手当など)", () => {
  for (const ages of [["未就学"], ["小学生"], ["中学生"], ["高校生"]]) {
    for (const ev of [[], ["病気・けが"], ["入園・入学"]]) {
      const rs = matchSeido(items, { municipality: "那覇市", children: 2, childAges: ages, lifeEvents: ev });
      const bad = rs.filter((r) => (r.item.life_events || []).includes("障がい")).map((r) => r.item.name);
      assert.deepEqual(bad, [], `${ages}/${ev}: ${bad}`);
    }
  }
});

// ---- 2026-12-19 #730 の取りこぼし: 年金生活者支援給付金を障がいで外さない ----
// 子どものいない世帯が「介護」を選ぶと、結果が0件になっていた(#730 の前は1件)
const { EXCLUDED_EVENTS_EXCEPT } = require("../site/fukugiiro/shindan/logic.js");
const NENKIN = /年金生活者支援給付金/;

test("障がいで外さない例外は、年金生活者支援給付金だけ", () => {
  const byId = Object.fromEntries(items.map((it) => [it.id, it]));
  const present = EXCLUDED_EVENTS_EXCEPT.filter((id) => byId[id]);
  assert.ok(present.length >= 1, "例外の id が制度データに1件も無い");
  for (const id of present) assert.match(byId[id].name, NENKIN, `${id} は年金生活者支援給付金ではない`);
});

test("子どものいない世帯が「介護」を選んでも0件にならず、年金生活者支援給付金が出る", () => {
  for (const m of ["那覇市", "うるま市", "宮古島市", "県外"]) {
    const rs = matchSeido(items, { municipality: m, children: 0, childAges: [], lifeEvents: ["介護"] });
    assert.ok(rs.some((r) => NENKIN.test(r.item.name)), `${m}: 年金生活者支援給付金が出ない`);
  }
});

test("重複をまとめた後(残る方が低所得・介護・障がいを持つ)でも、「介護」で年金生活者支援給付金が出る", () => {
  const sim = items
    .filter((it) => it.id !== "fk-kuni-nenkin-shien-kyufukin")
    .map((it) => (it.id === "fk-kuni-nenkin-kyufukin" ? { ...it, life_events: ["低所得・生活苦", "介護", "障がい"] } : it));
  const rs = matchSeido(sim, { municipality: "那覇市", children: 0, childAges: [], lifeEvents: ["介護"] });
  assert.ok(ids(rs).includes("fk-kuni-nenkin-kyufukin"));
});

test("例外のほかの障がいの制度は、「介護」を選んでも出ない(#730 の絞り込みは保つ)", () => {
  for (const kids of [{ children: 0, childAges: [] }, { children: 1, childAges: ["小学生"] }]) {
    const rs = matchSeido(items, { municipality: "那覇市", lifeEvents: ["介護"], ...kids });
    const bad = rs.filter((r) => (r.item.life_events || []).includes("障がい") && !EXCLUDED_EVENTS_EXCEPT.includes(r.item.id));
    assert.deepEqual(bad.map((r) => r.item.name), []);
  }
});

// ── 計測とプライバシー(2026-12-21 PR-A。代表者承認: 連携 第53号-R §3) ──
// assets/fg-analytics.js を合成のページ(ホスト・道筋・クエリ・参照元)で動かし、
// GA4 へ渡す予定の中身(dataLayer)と、読み込もうとするスクリプトを確かめる。外部への通信はしない。
import vm from "node:vm";

const ANALYTICS_SRC = readFileSync(new URL("../site/fukugiiro/assets/fg-analytics.js", import.meta.url), "utf-8");
const CONFIG_SRC = readFileSync(new URL("../site/fukugiiro/analytics-config.js", import.meta.url), "utf-8");

function runAnalytics({ href, referrer = "", webdriver = false, config = CONFIG_SRC }) {
  const u = new URL(href);
  const appended = [];
  const win = {
    location: { hostname: u.hostname, pathname: u.pathname, search: u.search, hash: u.hash,
                protocol: u.protocol, host: u.host, href: u.href },
  };
  const ctx = {
    window: win, navigator: { webdriver },
    document: { referrer, createElement: () => ({}), head: { appendChild: (el) => appended.push(el.src) } },
    Date, Object, encodeURIComponent, decodeURIComponent,
  };
  vm.createContext(ctx);
  vm.runInContext(config, ctx);
  vm.runInContext(ANALYTICS_SRC, ctx);
  // vm の中で作った配列・オブジェクトは別の世界のものなので、JSON で取り出して比べる
  return { win, appended, dl: () => JSON.parse(JSON.stringify((win.dataLayer || []).map((a) => Array.from(a)))) };
}

test("計測: moradou.jp のトップだけ GA4 を読み込み、広告用の機能を止める", () => {
  const r = runAnalytics({ href: "https://moradou.jp/" });
  assert.equal(r.appended.length, 1);
  assert.match(r.appended[0], /^https:\/\/www\.googletagmanager\.com\/gtag\/js\?id=G-TQMX3MPFSR$/);
  const cfg = r.dl().find((a) => a[0] === "config")[2];
  assert.equal(cfg.allow_google_signals, false);
  assert.equal(cfg.allow_ad_personalization_signals, false);
});

test("計測: 機微なページ・旧URL・手元の環境・自動ブラウザでは何も読み込まず何も送らない", () => {
  for (const href of ["https://moradou.jp/shindan/", "https://moradou.jp/kit/fk-x/", "https://moradou.jp/area/naha/",
                      "https://moradou.jp/life/kaigo/", "https://moradou.jp/houkoku/", "https://moradou.jp/teisei/",
                      "https://allgroup-inc.github.io/hojo-hq/fukugiiro/", "http://127.0.0.1:8000/",
                      "https://moradou.jp.evil.example/"]) {
    const r = runAnalytics({ href });
    r.win.fgTrack("line_add_click", { pos: "nav" });
    assert.equal(r.appended.length, 0, href);
    assert.equal((r.win.dataLayer || []).length, 0, href);
  }
  const bot = runAnalytics({ href: "https://moradou.jp/", webdriver: true });
  assert.equal(bot.appended.length, 0);
});

test("計測: 送るURLはクエリと#を落とし utm だけ残す。参照元はオリジンだけ", () => {
  const r = runAnalytics({
    href: "https://moradou.jp/?utm_source=instagram&utm_medium=social&utm_campaign=profile&municipality=%E9%82%A3%E8%A6%87&x=1#kids",
    referrer: "https://www.example.com/some/path?q=%E4%BB%8B%E8%AD%B7#a",
  });
  const cfg = r.dl().find((a) => a[0] === "config")[2];
  assert.equal(cfg.page_location, "https://moradou.jp/?utm_source=instagram&utm_medium=social&utm_campaign=profile");
  assert.equal(cfg.page_referrer, "https://www.example.com");
  const odd = runAnalytics({ href: "https://moradou.jp/?utm_source=%E9%82%A3%E8%A6%87%E5%B8%82" });
  assert.equal(odd.dl().find((a) => a[0] === "config")[2].page_location, "https://moradou.jp/");
});

test("計測: 一覧に無いイベントと値は送らない", () => {
  const r = runAnalytics({ href: "https://moradou.jp/index.html" });
  r.win.fgTrack("shindan_start");
  r.win.fgTrack("jukyu_report_link_top");
  r.win.fgTrack("manabi_entry_click", { pos: "hero" });
  r.win.fgTrack("line_add_click", { pos: "nav", seido: "fk-x", results: 3 });
  r.win.fgTrack("ig_click", { pos: "a b c" });
  const ev = r.dl().filter((a) => a[0] === "event");
  assert.deepEqual(ev.map((a) => a[1]), ["line_add_click", "ig_click"]);
  assert.deepEqual(ev[0][2], { pos: "nav" });
  assert.deepEqual(ev[1][2], {});
});

test("計測: 一覧が空なら(緊急停止)トップでも何も送らない", () => {
  const stopped = CONFIG_SRC.replace(/hosts:\s*\[[^\]]*\]/, "hosts: []");
  assert.notEqual(stopped, CONFIG_SRC);
  const r = runAnalytics({ href: "https://moradou.jp/", config: stopped });
  r.win.fgTrack("line_add_click", { pos: "nav" });
  assert.equal(r.appended.length, 0);
  assert.equal((r.win.dataLayer || []).length, 0);
});
