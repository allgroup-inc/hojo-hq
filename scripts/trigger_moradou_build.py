#!/usr/bin/env python3
"""moradou.jp の組み立て(allgroup-inc/moradou の build.yml)を、hojo-hq の更新直後に起こす。

議事: docs/議事_20261217_moradou組み立ての即時起動.md

- 鍵は環境変数 MORADOU_BUILD_TRIGGER_TOKEN から読む。値は表示しない・記録しない。
- 鍵が無いときは何もしない(定時の組み立てを待つ)。失敗ではない。
- 鍵があるのに起こせなかったときは、理由を分けて ::error:: を出し、終了コード1で止める
  (鍵の失効・権限不足・対象違いを、成功に見せかけて見逃さないため)。
- 「取得できなかった(通信の失敗)」と「断られた(HTTPの応答)」は別の文で出す。

使い方:
  python scripts/trigger_moradou_build.py            # 実行
  python scripts/trigger_moradou_build.py --self-test # 自己テスト(通信しない)
"""
import json
import os
import sys
import urllib.error
import urllib.request

OWNER_REPO = "allgroup-inc/moradou"
WORKFLOW_FILE = "build.yml"
API = "https://api.github.com"
TOKEN_ENV = "MORADOU_BUILD_TRIGGER_TOKEN"

# HTTPの応答ごとの、人が読んで直せる説明
REASONS = {
    401: "鍵が無効か、期限が切れています。鍵を作り直して、hojo-hq の Secrets に登録し直してください",
    403: "鍵の権限が足りません(moradou の Actions に Read and write が要ります)。"
         "組織が鍵の承認を求める設定なら、承認待ちの可能性もあります",
    404: "鍵から moradou リポジトリ(または build.yml)が見えません。鍵の対象リポジトリに moradou を選んでください",
    422: "moradou の build.yml が手動起動(workflow_dispatch)を受け付けていないか、ブランチ名が違います",
}


class Fail(Exception):
    pass


def _http(method, url, token, body=None):
    """(status, parsed_json_or_None) を返す。通信自体の失敗は Fail(取得できなかった)。"""
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url, data=data, method=method)
    req.add_header("Accept", "application/vnd.github+json")
    req.add_header("Authorization", "Bearer " + token)
    req.add_header("X-GitHub-Api-Version", "2022-11-28")
    req.add_header("User-Agent", "hojo-hq-moradou-trigger")
    if data is not None:
        req.add_header("Content-Type", "application/json")
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            raw = r.read()
            return r.status, (json.loads(raw) if raw else None)
    except urllib.error.HTTPError as e:
        return e.code, None
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        raise Fail(f"GitHub API に接続できませんでした({type(e).__name__})。"
                   "通信の失敗で、鍵や設定が間違っている証拠ではありません") from None


def _explain(status, what):
    reason = REASONS.get(status, "想定していない応答です")
    return f"{what}で HTTP {status} が返りました。{reason}"


def trigger(token, http=_http):
    """組み立てを起こす。戻り値は人向けの結果の文。失敗は Fail。"""
    status, repo = http("GET", f"{API}/repos/{OWNER_REPO}", token)
    if status != 200 or not isinstance(repo, dict):
        raise Fail(_explain(status, "moradou リポジトリの確認"))
    branch = repo.get("default_branch") or "main"
    status, _ = http(
        "POST",
        f"{API}/repos/{OWNER_REPO}/actions/workflows/{WORKFLOW_FILE}/dispatches",
        token,
        {"ref": branch},
    )
    if status != 204:
        raise Fail(_explain(status, "build.yml の起動"))
    return f"moradou の build.yml を起こしました(ブランチ {branch})。数分で moradou.jp に反映されます"


def main(env=None, http=_http, out=print):
    env = os.environ if env is None else env
    token = (env.get(TOKEN_ENV) or "").strip()
    if not token:
        out(f"::notice::{TOKEN_ENV} が未登録のため、moradou の組み立ては起こしません。"
            "moradou.jp は moradou 側の定時の組み立て(1日4回の予定。遅れ・間引きあり)で更新されます")
        return 0
    try:
        out("::notice::" + trigger(token, http))
        return 0
    except Fail as e:
        out(f"::error::{e}")
        return 1


def _self_test():
    secret = "ghp_SELFTEST_VALUE_MUST_NOT_LEAK"
    results = []

    def run(env, responses):
        calls, lines = [], []

        def fake(method, url, token, body=None):
            calls.append((method, url, body))
            r = responses[len(calls) - 1]
            if isinstance(r, Exception):
                raise r
            return r

        code = main(env, fake, lines.append)
        return code, calls, "\n".join(lines)

    # 1. 鍵なし → 通信せず成功扱い
    code, calls, text = run({}, [])
    results.append(("鍵なしは何もしない", code == 0 and not calls and "未登録" in text))

    # 2. 正常: 既定ブランチを読んで、そのブランチで起こす
    code, calls, text = run({TOKEN_ENV: secret},
                            [(200, {"default_branch": "trunk"}), (204, None)])
    results.append(("正常に起こす", code == 0 and len(calls) == 2
                    and calls[1][2] == {"ref": "trunk"}
                    and calls[1][1].endswith("/actions/workflows/build.yml/dispatches")))

    # 3. 応答ごとに理由を分けて失敗にする
    for status, needle in ((401, "期限"), (403, "権限"), (404, "見えません")):
        code, _, text = run({TOKEN_ENV: secret}, [(status, None)])
        results.append((f"確認で{status}は失敗", code == 1 and needle in text and "::error::" in text))
    code, _, text = run({TOKEN_ENV: secret}, [(200, {"default_branch": "main"}), (422, None)])
    results.append(("起動で422は失敗", code == 1 and "workflow_dispatch" in text))
    code, _, text = run({TOKEN_ENV: secret}, [(200, {"default_branch": "main"}), (200, None)])
    results.append(("204以外は成功にしない", code == 1))

    # 4. 通信の失敗は「取得できなかった」として別の文で出す
    code, _, text = run({TOKEN_ENV: secret}, [Fail("GitHub API に接続できませんでした(URLError)。通信の失敗で、鍵や設定が間違っている証拠ではありません")])
    results.append(("通信失敗は別の文", code == 1 and "接続できませんでした" in text))

    # 5. どの場合も鍵の値を出力しない
    leaked = False
    for env, resp in (({TOKEN_ENV: secret}, [(200, {"default_branch": "main"}), (204, None)]),
                      ({TOKEN_ENV: secret}, [(401, None)])):
        _, _, text = run(env, resp)
        leaked = leaked or secret in text
    results.append(("鍵の値を出さない", not leaked))

    ok = all(r for _, r in results)
    for name, r in results:
        print(("OK " if r else "NG ") + name)
    print(f"self-test: {sum(r for _, r in results)}/{len(results)} OK")
    return 0 if ok else 1


if __name__ == "__main__":
    if "--self-test" in sys.argv[1:]:
        sys.exit(_self_test())
    sys.exit(main())
