#!/usr/bin/env python3
"""開発資産の保存漏れ点検(全ブランチ・警告のみ)。試作 第7版(2026-12-14・ローカル開発・合成試験用)。

方針(整理担当と独立確認の連携 第011〜017号):
- 警告だけ。自動 push・自動削除・外部送信はしない。リポジトリ内には何も書かない(fetch もしない)
- 「確認できない」を「問題なし」にしない。点検自身の失敗・途中の異常終了も「確認不能」
- 情報の最小化: 通常表示・JSON・エラー表示・状態の控えのどれにも、ファイル名・ブランチ名・
  エラーの原文を出さない。名前は --detail を明示したときだけ表示する
- 手元の点検(local)と GitHub との照合(--remote)を分ける
- 既定は手元の点検だけ(通信しない)。通信を伴う照合は --remote を明示したときだけ
- 保存先は「名前」ではなく「承認済みの接続先(接続方式+URL を正規化したもののハッシュ)」で決める。
  接続方式は https / ssh / ローカル(file・パス)だけを定義し、http 等の未定義の方式は承認しない。
  通信の直前に接続先を確かめ直し、名前ではなく確かめた URL そのものへ照合する。点検中に接続先の設定が
  変わったら確認不能にする(承認外の接続先には通信しない)
  承認済みの保存先が0件・実際に照合できた保存先が0件なら「確認不能」。URL・認証情報は出力しない
- 手元の点検の「未push」は承認済み保存先の追跡情報とだけ比べる(承認外のリモートにあるコミットは保存済みと数えない)。
  手元の点検だけでは「独立保管済み」とは表示しない
- WikiSkill の停止(memory.off 等)とは無関係に動く
- 状態の控えは作業コピーの外に、件数・危険度・名前と内容のハッシュだけ残す

終了コード: 0=問題なし / 1=警告あり / 2=確認不能を含む
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
import time
from pathlib import Path

GIT_ENV = {**os.environ, "GIT_TERMINAL_PROMPT": "0", "GIT_OPTIONAL_LOCKS": "0", "GIT_NO_LAZY_FETCH": "1", "LC_ALL": "C"}
SECRET_LIKE = re.compile(
    r"(^|/)\.env(\.|$)|\.(pem|key|p12|pfx|kdbx|jks|keystore)$|(^|/)id_(rsa|dsa|ecdsa|ed25519)|"
    r"credential|secret|token|passw|(^|/)settings\.local\.json$|age.?key|(^|/)keys\.txt$",
    re.IGNORECASE)
REBUILDABLE = re.compile(r"(^|/)(node_modules|__pycache__|\.venv|venv|dist|build|\.cache|\.pytest_cache|\.mypy_cache)(/|$)")
IMPORTANT_EXT = re.compile(r"\.(md|py|js|ts|gs|json|ya?ml|ps1|sh|txt|csv|tsv|xlsx|docx|pptx|html|css|sql|ipynb)$", re.IGNORECASE)


class GitError(Exception):
    """原文は持たない(情報の最小化)。分類だけを持つ。"""


def _run(repo: Path, args, timeout: float):
    cmd = ["git", "-c", "core.fsmonitor=", "-c", "core.hooksPath=/dev/null", "-C", str(repo), *args]
    try:
        return subprocess.run(cmd, capture_output=True, timeout=timeout, env=GIT_ENV)
    except subprocess.TimeoutExpired as e:
        raise GitError("時間切れ") from e
    except OSError as e:
        raise GitError("git を起動できない") from e


def git(repo: Path, *args: str, timeout: float = 10, retry_on_lock: bool = True) -> bytes:
    for attempt in (1, 2):
        r = _run(repo, args, timeout)
        if r.returncode == 0:
            return r.stdout
        err = r.stderr.decode("utf-8", "replace")
        if retry_on_lock and attempt == 1 and "index.lock" in err:
            time.sleep(0.5)
            continue
        raise GitError("ロック中" if "index.lock" in err else "git の実行に失敗")
    raise GitError("ロック中")


def git_rc(repo: Path, *args: str, timeout: float = 10) -> int:
    return _run(repo, args, timeout).returncode


def parse_status_z(entries: list[str]) -> list[tuple[str, str]]:
    """`git status --porcelain=v1 -z` の項目を (状態, パス) にする。名称変更・複写(R/C)は次の項目が元のパスなので読み飛ばす。"""
    out, skip = [], False
    for e in entries:
        if skip:
            skip = False; continue
        code, name = e[:2], e[3:]
        out.append((code, name))
        if code[0] in "RC" or code[1] in "RC":
            skip = True
    return out


def lines(b: bytes) -> list[str]:
    return [x for x in b.decode("utf-8", "surrogateescape").splitlines() if x]


def zsplit(b: bytes) -> list[str]:
    return [x.decode("utf-8", "surrogateescape") for x in b.split(b"\0") if x]


def h(*parts) -> str:
    return hashlib.sha256("\0".join(map(str, parts)).encode("utf-8", "surrogateescape")).hexdigest()[:16]


class Report:
    def __init__(self):
        self.items: list[dict] = []

    def add(self, key: str, status: str, severity: str, count: int = 0, names=None, note: str = "", sig: str = ""):
        names = sorted(names or [])
        self.items.append({"key": key, "status": status, "severity": severity, "count": count,
                           "names": names, "note": note, "sig": sig or h(*names)})

    @property
    def worst(self) -> str:
        if any(i["status"] == "unknown" for i in self.items):
            return "unknown"
        if any(i["status"] == "warn" for i in self.items):
            return "warn"
        return "ok"


BIG = 5_000_000
UNREADABLE: list[str] = []          # 直近の content_sig で中身を確かめられなかった件数の記録(名前は残さない)


def _is_junction(p: Path) -> bool:
    f = getattr(os.path, "isjunction", None)
    return bool(f and f(p))


def content_sig(root: Path, rels: list[str]) -> str:
    """対象の名前と「中身が変わったらほぼ必ず変わる情報」から作る指紋。**ファイルの本文は一切開かない**(第7版)。
    使うもの: ファイルの種類・大きさ・更新時刻(ナノ秒)・状態変更時刻(ctime)・ファイル識別(装置番号と inode)。
    リンク・junction はリンク先を辿らず、リンクの文字列だけ。作業フォルダの外を指すもの・確かめられないものは数えて確認不能にする。
    検知の限界: 本文を読まないため、(1) 大きさ・更新時刻・状態変更時刻・識別がすべて変わらない書き換えは見えない
    (通常の書き込みでは ctime が必ず変わるので、Linux/macOS ではまず起きない。Windows では ctime が「作成時刻」
    の意味になるため、更新時刻を戻した同じ大きさの書き換えは見えない) (2) 中身が同じかどうかは判定しない。
    本文の検査が必要な場合は、対象と目的を明示した別の承認で行う。
    なお、Git の管理下のファイルの変更確認(git status)は Git 自身が本文を読むことがある(この道具が開くのではない)。"""
    acc = []
    try:
        root_real = os.path.realpath(root)
    except OSError:
        root_real = None
    for r in sorted(rels):
        rel = Path(r)
        if not r or rel.is_absolute() or rel.drive or ".." in rel.parts:      # 作業フォルダの外を指す名前は扱わない
            acc.append(f"{r}:badpath"); UNREADABLE.append("x"); continue
        p = root / r
        try:
            q = root                                                          # 途中のフォルダがリンク・junction なら、その先は辿らない
            for part in rel.parts[:-1]:
                q = q / part
                if os.path.islink(q) or _is_junction(q) or getattr(os.lstat(q), "st_file_attributes", 0) & 1024:
                    p = q; break
            st = os.lstat(p)
            if os.path.islink(p) or _is_junction(p) or getattr(st, "st_file_attributes", 0) & 1024:
                acc.append(f"{r}:link:" + h(os.readlink(p))); continue
            real = os.path.realpath(p)
            if root_real is None or os.path.commonpath([real, root_real]) != root_real:
                acc.append(f"{r}:outside"); UNREADABLE.append("x"); continue
            kind = "file" if stat_is_regular(st.st_mode) else f"special{st.st_mode:o}"
            acc.append(f"{r}:{kind}:{st.st_size}:{st.st_mtime_ns}:{st.st_ctime_ns}:{st.st_dev}:{st.st_ino}")
        except FileNotFoundError:
            acc.append(f"{r}:absent")                                          # 削除は変化として数える(確認不能ではない)
        except (OSError, ValueError):
            acc.append(r + ":?"); UNREADABLE.append("x")
    return h(*acc)


def stat_is_regular(mode: int) -> bool:
    import stat as _st
    return _st.S_ISREG(mode)


SCHEMES = {"https", "ssh", "file"}                              # 定義済みの接続方式(これ以外は承認しない)


def scheme_of(u: str) -> str:
    u = u.strip()
    if re.match(r"^[\w.-]+@[\w.-]+:", u):
        return "ssh"                                               # git@host:owner/repo は ssh
    m = re.match(r"^([a-zA-Z][\w+.-]*)://", u)
    if m:
        return m.group(1).lower()               # file:// は "file"
    return "file" if u.startswith(("/", ".")) or re.match(r"^[A-Za-z]:[\\/]", u) else "unknown"


def normalize_local(u: str, base: str | None) -> str | None:
    """ローカルの保存先: 外部 URL とは別の規則。実在するフォルダだけを、実体の絶対パスで表す。
    - 相対パスは base(リポジトリのフォルダ)からの位置として解く
    - シンボリックリンクは実体に解決する(同じ実体を指すなら同じ保存先)
    - 「.git」を取り除かない(a と a.git は別のフォルダ)
    - Windows 表記(C:\\x\\y)は区切りを / にし、ドライブ文字だけ小文字にする(それ以外の大小は区別)
    - 実在しない・確かめられない場合は None(承認に一致させない=通信しない)"""
    raw = u.strip()
    if raw.startswith("file://"):
        raw = raw[len("file://"):]
    m = re.match(r"^([A-Za-z]):[\\/](.*)$", raw)
    if m:                                                          # Windows 表記は文字列として正規化するだけ
        return "file-win://" + m.group(1).lower() + ":/" + m.group(2).replace("\\", "/").rstrip("/")
    p = raw if os.path.isabs(raw) else os.path.join(base or os.getcwd(), raw)
    try:
        real = os.path.realpath(p)
    except OSError:
        return None
    if not os.path.isdir(real):
        return None
    return "file://" + real


def normalize_url(u: str, base: str | None = None) -> str:
    """接続方式を残したまま正規化する(https と http、ssh と https は別物として扱う)。"""
    u = u.strip()
    sch = scheme_of(u)
    if sch == "file":
        n = normalize_local(u, base)
        return n if n is not None else "unresolved:" + u
    m = re.match(r"^[\w.-]+@([\w.-]+):(.+)$", u)                 # git@host:owner/repo → ssh://host/owner/repo
    if m:
        u = f"ssh://{m.group(1)}/{m.group(2)}"
    u = re.sub(r"^(\w+)://[^/@]*@", r"\1://", u)                 # 認証情報・ユーザー名を落とす
    u = re.sub(r"^(\w+)://([^/]+)", lambda mm: f"{mm.group(1).lower()}://{mm.group(2).lower()}", u)
    u = re.sub(r"(\.git)?/*$", "", u)
    return u


def url_hash(u: str, base: str | None = None) -> str:
    return hashlib.sha256(normalize_url(u, base).encode()).hexdigest()


def resolvable(u: str, base: str | None) -> bool:
    return scheme_of(u) != "file" or normalize_local(u, base) is not None


def remote_url(repo: Path, r: str) -> str | None:
    rr = _run(repo, ("remote", "get-url", r), 5)
    return rr.stdout.decode().strip() if rr.returncode == 0 else None


def remote_config_sig(repo: Path) -> str:
    rr = _run(repo, ("config", "--get-regexp", r"^remote\."), 5)
    return h(rr.returncode, rr.stdout.decode("utf-8", "replace"))


def approved_remotes(repo: Path, approved_hashes: set[str]) -> list[str]:
    """承認済みの接続先に一致するリモート名(設定の読み取りのみ・通信しない)。"""
    out = []
    for r in lines(git(repo, "remote")):
        u = remote_url(repo, r)
        base = str(Path(repo).resolve())
        if u and scheme_of(u) in SCHEMES and resolvable(u, base) and url_hash(u, base) in approved_hashes:
            out.append(r)
    return out


def check_local(repo: Path, rep: Report, watched: list[str], saved_remotes: list[str] | None = None) -> None:
    try:
        shallow = git(repo, "rev-parse", "--is-shallow-repository").strip() == b"true"
    except GitError as e:
        rep.add("浅い履歴の判定", "unknown", "medium", note=str(e)); shallow = False
    heads: list[str] = []
    key = "未pushのコミットがあるブランチ(手元の追跡情報での判定・保存済みの最終判断ではない)"
    try:
        heads = lines(git(repo, "for-each-ref", "--format=%(refname:lstrip=2)", "refs/heads/"))
        if saved_remotes is not None and not saved_remotes:
            rep.add(key, "unknown", "high", note="承認済みの保存先が無い/設定に見つからないため判定できない")
        else:
            nots = [f"--remotes={r}/*" for r in saved_remotes] if saved_remotes is not None else ["--remotes"]
            unpushed = []
            for b in heads:
                n = int(git(repo, "rev-list", "--count", f"refs/heads/{b}", "--not", *nots, "--").strip() or 0)
                if n:
                    unpushed.append(f"{b}({n})")
            rep.add(key, "warn" if unpushed else "ok", "high", len(unpushed), unpushed)
    except GitError as e:
        rep.add(key, "unknown", "high", note=str(e))
    try:
        wts = [l[len(b"worktree "):].decode("utf-8", "surrogateescape")
               for l in git(repo, "worktree", "list", "--porcelain", "-z").split(b"\0") if l.startswith(b"worktree ")]
    except GitError as e:
        wts = [str(repo)]; rep.add("作業フォルダの一覧", "unknown", "medium", note=str(e))
    mod, unt, ign = [], [], []
    bad_wt = 0
    for wi, wt in enumerate(wts):
        try:
            out = zsplit(git(Path(wt), "status", "--porcelain=v1", "-z", "--untracked-files=all", "--ignored=matching"))
        except GitError:
            bad_wt += 1; continue
        tag = "" if wi == 0 else f"[作業フォルダ{wi}] "
        for code, name in parse_status_z(out):
            target = unt if code == "??" else ign if code == "!!" else mod if code.strip() else None
            if target is not None:
                target.append((wt, tag + name, name))
    UNREADABLE.clear()
    msig = h(*[content_sig(Path(w), [n]) for w, _, n in mod])
    rep.add("未コミットの変更", "warn" if mod else "ok", "high", len(mod), [t for _, t, _ in mod], sig=msig)
    u_secret = [x for x in unt if SECRET_LIKE.search(x[2])]
    u_build = [x for x in unt if not SECRET_LIKE.search(x[2]) and REBUILDABLE.search(x[2])]
    u_other = [x for x in unt if x not in u_secret and x not in u_build]
    rep.add("未追跡(重要の可能性)", "warn" if u_other else "ok", "medium", len(u_other), [t for _, t, _ in u_other],
            sig=h(*[content_sig(Path(w), [n]) for w, _, n in u_other]))
    rep.add("未追跡(秘密の可能性・自動保存しない)", "warn" if u_secret else "ok", "medium", len(u_secret), [t for _, t, _ in u_secret],
            note="人が判断する。中身は読まない", sig=content_sig(Path(wts[0]), [n for _, _, n in u_secret]) if u_secret else "")
    if UNREADABLE:
        rep.add("中身を確かめられないファイル", "unknown", "medium", len(UNREADABLE),
                note="作業フォルダの外を指す・権限が無い等。読まずに確認不能とする")
    i_important = [x for x in ign if IMPORTANT_EXT.search(x[2]) and not REBUILDABLE.search(x[2]) and not SECRET_LIKE.search(x[2])]
    i_secret = [x for x in ign if SECRET_LIKE.search(x[2])]
    rep.add("Git管理外(重要の可能性)", "warn" if i_important else "ok", "low", len(i_important), [t for _, t, _ in i_important],
            note="自動保存はしない")
    rep.add("Git管理外(秘密の可能性)", "ok", "low", len(i_secret), [t for _, t, _ in i_secret],
            note="件数のみ・注意喚起。保存対象にしない")
    if len(wts) > 1:
        rep.add("別の作業フォルダ", "warn", "low", len(wts) - 1)
    if bad_wt:
        rep.add("読めない作業フォルダ", "unknown", "high", bad_wt)
    try:
        st = lines(git(repo, "stash", "list", "--format=%H"))
        rep.add("一時退避(stash)", "warn" if st else "ok", "high", len(st), sig=h(*st))
    except GitError as e:
        rep.add("一時退避(stash)", "unknown", "high", note=str(e))
    try:
        n = int(git(repo, "rev-list", "--count", "--reflog", "--not", "--branches", "--remotes", "--tags", "--").strip() or 0)
        rep.add("どのブランチにも属さないコミット", "warn" if n else "ok", "medium", n)
        if shallow:
            rep.add("浅い履歴", "unknown", "low", note="操作履歴の範囲外は確認できない")
    except GitError as e:
        rep.add("どのブランチにも属さないコミット", "unknown", "medium", note=str(e))
    for wi, wf in enumerate(watched, 1):
        key = f"監視ファイル{wi}が main と違うブランチ"
        if git_rc(repo, "cat-file", "-e", f"refs/remotes/origin/main:{wf}") != 0:
            rep.add(key, "unknown", "medium", note="origin/main に無い・読めない"); continue
        base = git(repo, "rev-parse", f"refs/remotes/origin/main:{wf}").strip()
        diff = []
        for b in heads:
            if git_rc(repo, "cat-file", "-e", f"refs/heads/{b}:{wf}") != 0:
                diff.append(f"{b}(削除)"); continue
            if git(repo, "rev-parse", f"refs/heads/{b}:{wf}").strip() != base:
                diff.append(b)
        rep.add(key, "warn" if diff else "ok", "medium", len(diff), diff)


def _rel(repo: Path, a: str, b: str) -> str:
    """a と b の関係: same / a_behind(aはbの祖先) / a_ahead / diverged / unknown"""
    if a == b:
        return "same"
    ab = git_rc(repo, "merge-base", "--is-ancestor", a, b)
    ba = git_rc(repo, "merge-base", "--is-ancestor", b, a)
    if ab not in (0, 1) or ba not in (0, 1):
        return "unknown"
    if ab == 0:
        return "a_behind"
    if ba == 0:
        return "a_ahead"
    return "diverged"


def check_remote(repo: Path, rep: Report, timeout: float, allowed: list[str], snapshot: dict | None = None,
                 approved_set: set[str] | None = None) -> None:
    approved_set = approved_set or set()
    try:
        remotes = lines(git(repo, "remote"))
    except GitError as e:
        rep.add("リモートの一覧", "unknown", "high", note=str(e)); return
    others = [r for r in remotes if r not in allowed]
    if others:
        rep.add("照合対象外のリモート", "warn", "low", len(others), others, note="承認済みの接続先と一致しないため照合しない")
    compared = 0
    if len(remotes) > 1:
        rep.add("リモートが複数", "warn", "medium", len(remotes), note="保存先の取り違えに注意")
    try:
        shallow = git(repo, "rev-parse", "--is-shallow-repository").strip() == b"true"
    except GitError:
        shallow = True
    for ri, r in enumerate([r for r in remotes if r in allowed], 1):
        tag = f"リモート{ri}"
        try:
            live = {}
            u = remote_url(repo, r)                    # 通信の直前に接続先を確かめ直す
            base = str(Path(repo).resolve())
            if not u or scheme_of(u) not in SCHEMES or not resolvable(u, base) or url_hash(u, base) not in approved_set:
                rep.add(f"{tag}: 照合", "unknown", "high", note="通信の直前に接続先が承認と一致しなかった(通信していない)")
                continue
            target = normalize_local(u, base)[len("file://"):] if scheme_of(u) == "file" else u
            for l in git(repo, "ls-remote", "--heads", target, timeout=timeout, retry_on_lock=False).splitlines():
                sha, ref = l.decode().split("\t")
                live[ref[len("refs/heads/"):]] = sha
        except (GitError, ValueError) as e:
            rep.add(f"{tag}: 照合", "unknown", "high", note=f"照合できない({e if isinstance(e, GitError) else '応答の形が想定外'})")
            continue
        compared += 1
        if snapshot is not None:
            snapshot[r] = h(*sorted(f"{k}:{v}" for k, v in live.items()))
        tracked = {}
        for l in lines(git(repo, "for-each-ref", "--format=%(refname:lstrip=3) %(objectname)", f"refs/remotes/{r}/")):
            name, sha = l.rsplit(" ", 1)
            if name != "HEAD":
                tracked[name] = sha
        upstream = {}
        for l in lines(git(repo, "for-each-ref", "--format=%(refname:lstrip=2) %(upstream:remotename) %(upstream:lstrip=3) %(objectname)", "refs/heads/")):
            parts = l.split(" ")
            if len(parts) == 4 and parts[1] == r:
                upstream[parts[0]] = (parts[2], parts[3])
        cats: dict[str, list[str]] = {k: [] for k in
                                      ("gone", "rewound", "rewritten", "missing_history", "not_on_remote", "diverged", "remote_ahead", "unknown")}
        names = set(tracked) | {u[0] for u in upstream.values()}
        for x in sorted(names):
            R, T = live.get(x), tracked.get(x)
            if R is None:
                cats["gone"].append(x); continue
            if git_rc(repo, "cat-file", "-e", f"{R}^{{commit}}") != 0:
                cats["missing_history"].append(x); continue
            if T and T != R:
                rel = _rel(repo, T, R)
                if rel == "a_behind":
                    pass                                   # GitHub 側が先に進んだ(取得が古いだけ)
                elif rel == "a_ahead":
                    cats["rewound"].append(x)              # GitHub 側の履歴が巻き戻った
                elif rel == "diverged":
                    cats["rewritten"].append(x)            # 書き換え(force push 等)
                else:
                    cats["unknown"].append(x)
            for lb, (ux, L) in upstream.items():
                if ux != x:
                    continue
                rel = _rel(repo, L, R)
                if rel == "a_behind":
                    cats["remote_ahead"].append(lb)
                elif rel in ("a_ahead", "diverged"):
                    n = git(repo, "rev-list", "--count", L, f"^{R}", "--").strip()
                    if int(n or 0):
                        cats["not_on_remote" if rel == "a_ahead" else "diverged"].append(f"{lb}({int(n)})")
                elif rel == "unknown":
                    cats["unknown"].append(lb)
        label = {
            "gone": ("GitHub 側で消えたブランチ", "warn", "high", "手元では push 済みに見えるが GitHub に無い"),
            "rewound": ("GitHub 側の履歴が巻き戻ったブランチ", "warn", "high", "以前 push したコミットが GitHub から消えている"),
            "rewritten": ("GitHub 側で書き換えられたブランチ", "warn", "high", "履歴が分岐。どちらが正か人が確認"),
            "missing_history": ("照合に必要な履歴が手元に無い", "unknown", "medium", "fetch しないと安全を証明できない"),
            "not_on_remote": ("GitHub に無いコミットがある(手元が先行)", "warn", "high", ""),
            "diverged": ("手元と GitHub が分岐", "warn", "high", ""),
            "remote_ahead": ("GitHub 側が先行(取り込み待ち)", "ok", "low", "保存漏れではない"),
            "unknown": ("関係を判定できない", "unknown", "medium", "浅い履歴など" if shallow else ""),
        }
        for k, (name, bad, sev, note) in label.items():
            v = cats[k]
            rep.add(f"{tag}: {name}", bad if v else "ok", sev, len(v), v, note=note if v else "")
    if compared == 0:
        rep.add("承認済みの保存先との照合", "unknown", "high", note="実際に照合できた承認済みの保存先が0件")


def fingerprint(repo: Path) -> str:
    """点検の前後比較用。参照・一時退避・全作業フォルダの状態と、変更/未追跡ファイルの中身の指紋。
    限界: 無視設定のファイルは含めない / 点検中に変わって元に戻った変化は見えない / 読む瞬間の競合はありうる。"""
    try:
        parts = [git(repo, "for-each-ref", "--format=%(refname) %(objectname)"),
                 git(repo, "stash", "list", "--format=%H")]
        wts = [l[len(b"worktree "):].decode("utf-8", "surrogateescape")
               for l in git(repo, "worktree", "list", "--porcelain", "-z").split(b"\0") if l.startswith(b"worktree ")]
        for wt in wts:
            st = git(Path(wt), "status", "--porcelain=v1", "-z", "--untracked-files=all")
            parts.append(wt.encode("utf-8", "surrogateescape") + b"\0" + st)
            names = [n for c, n in parse_status_z(zsplit(st)) if c != "!!"]
            parts.append(content_sig(Path(wt), names).encode())
    except GitError:
        return "unknown"
    return hashlib.sha256(b"\n".join(parts)).hexdigest()


def state_path(repo: Path) -> Path:
    base = Path(os.environ.get("ASSET_GUARD_STATE_DIR") or Path(tempfile.gettempdir()) / "asset-guard")
    return base / (hashlib.sha256(str(repo.resolve()).encode()).hexdigest()[:16] + ".json")


def summarize(rep: Report) -> dict:
    """状態の控え(件数・危険度・名前と中身の指紋だけ。名前そのものは残さない)。同じ名前の項目は連番で残す。"""
    out: dict = {}
    for i in rep.items:
        k = i["key"]; n = 2
        while k in out:
            k = f"{i['key']}#{n}"; n += 1
        out[k] = [i["status"], i["severity"], i["count"], i["sig"]]
    return out


def should_notify(prev, cur: dict, now: float, remind_after: float) -> bool:
    if not any(v[0] != "ok" for v in cur["summary"].values()):
        return False
    if not isinstance(prev, dict) or not isinstance(prev.get("summary"), dict):
        return True
    if prev["summary"] != cur["summary"]:
        return True                                    # 件数が同じでも対象や中身が変われば知らせる
    high = any(v[0] != "ok" and v[1] == "high" for v in cur["summary"].values())
    unknown = any(v[0] == "unknown" for v in cur["summary"].values())
    return (high or unknown) and now - float(prev.get("notified_at", 0) or 0) >= remind_after


def public_items(rep: Report, detail: bool) -> list[dict]:
    keep = ("key", "status", "severity", "count", "note") + (("names",) if detail else ())
    return [{k: i[k] for k in keep} for i in rep.items]


def render(rep: Report, detail: bool) -> str:
    label = {"ok": "注意", "warn": "警告", "unknown": "確認不能"}
    head = {"ok": "問題なし", "warn": "警告", "unknown": "確認不能"}
    sev = {"high": "高", "medium": "中", "low": "低"}
    out = [f"保存漏れ点検: {head[rep.worst]}"]
    for i in rep.items:
        if i["status"] == "ok" and not (detail and i["count"]):
            continue
        s = f"- [{label[i['status']]}/{sev[i['severity']]}] {i['key']}: {i['count']}件"
        if i["note"]:
            s += f"({i['note']})"
        out.append(s)
        if detail:
            out += [f"    {n}" for n in i["names"][:50]]
    return "\n".join(out)


def run(repo: Path, remote: bool, timeout: float, watched: list[str], approved_hashes: set[str]) -> Report:
    rep = Report()
    if git_rc(repo, "rev-parse", "--git-dir") != 0:
        rep.add("リポジトリ", "unknown", "high", note="Git リポジトリとして読めない"); return rep
    before = fingerprint(repo)
    cfg0 = remote_config_sig(repo)
    try:
        saved = approved_remotes(repo, approved_hashes) if approved_hashes else []
        if not approved_hashes:
            rep.add("承認済みの保存先の設定", "unknown", "high", note="承認済みの保存先が指定されていない")
        check_local(repo, rep, watched, saved)
        if remote:
            snap1: dict = {}
            cfg1 = remote_config_sig(repo)
            check_remote(repo, rep, timeout, saved, snap1, approved_hashes)
            snap2: dict = {}
            for r in saved:
                u = remote_url(repo, r)                    # 2回目の通信も承認条件を守る
                base = str(Path(repo).resolve())
                if not u or scheme_of(u) not in SCHEMES or not resolvable(u, base) or url_hash(u, base) not in approved_hashes:
                    snap2[r] = "unknown"; continue
                try:
                    target = normalize_local(u, base)[len("file://"):] if scheme_of(u) == "file" else u
                    live = lines(git(repo, "ls-remote", "--heads", target, timeout=timeout, retry_on_lock=False))
                    snap2[r] = h(*sorted(f"{l.split(chr(9))[1][len('refs/heads/'):]}:{l.split(chr(9))[0]}" for l in live))
                except GitError:
                    snap2[r] = "unknown"
            if snap1 and snap1 != {k: v for k, v in snap2.items() if k in snap1}:
                rep.add("照合中の保存先の変化", "unknown", "medium", note="照合の途中で保存先が変わった。もう一度点検する")
            if remote_config_sig(repo) != cfg1:
                rep.add("点検中の接続先設定の変化", "unknown", "high", note="点検の途中で接続先の設定が変わった")
        rep.add("独立保管", "ok", "low", note="この点検は保存漏れの検知だけ。独立保管済みかは別の確認が要る")
    except Exception as e:                              # 点検自身の異常
        rep.add("点検の異常", "unknown", "high", note=type(e).__name__)
    if remote_config_sig(repo) != cfg0 and not any(i["key"] == "点検中の接続先設定の変化" for i in rep.items):
        rep.add("点検中の接続先設定の変化", "unknown", "high", note="点検の途中で接続先の設定が変わった")
    after = fingerprint(repo)
    if before == "unknown" or before != after:
        rep.add("点検中の変化", "unknown", "medium", note="点検中に状態が変わった。もう一度点検する")
    return rep


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="開発資産の保存漏れ点検(警告のみ)")
    ap.add_argument("repo", nargs="?", default=".")
    ap.add_argument("--remote", action="store_true", help="GitHub との照合も行う(通信あり・時間上限つき・fetch はしない)")
    ap.add_argument("--approved-url", action="append", default=[], help="承認済みの保存先の URL(画面には出さない。ハッシュにして照合)")
    ap.add_argument("--approved-url-sha256", action="append", default=[], help="承認済みの保存先 URL を正規化したもののハッシュ")
    ap.add_argument("--timeout", type=float, default=3.0)
    ap.add_argument("--detail", action="store_true", help="ファイル名・ブランチ名も表示する(明示したときだけ)")
    ap.add_argument("--watch", action="append", default=[])
    ap.add_argument("--remind-hours", type=float, default=4.0)
    ap.add_argument("--quiet-unchanged", action="store_true")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)
    repo = Path(a.repo)
    try:
        approved = {url_hash(u, os.getcwd()) for u in a.approved_url} | set(a.approved_url_sha256)
        rep = run(repo, a.remote, a.timeout, a.watch, approved)
    except Exception as e:                              # 途中の異常終了も「確認不能」(正常扱いにしない)
        rep = Report(); rep.add("点検の異常", "unknown", "high", note=type(e).__name__)
    now = time.time()
    cur = {"summary": summarize(rep)}
    sp = state_path(repo)
    try:
        prev = json.loads(sp.read_text(encoding="utf-8"))
    except Exception:
        prev = None
    notify = should_notify(prev, cur, now, a.remind_hours * 3600) if a.quiet_unchanged else rep.worst != "ok"
    if notify:
        print(json.dumps(public_items(rep, a.detail), ensure_ascii=False) if a.json else render(rep, a.detail))
        cur["notified_at"] = now
    else:
        cur["notified_at"] = (prev or {}).get("notified_at", 0) if isinstance(prev, dict) else 0
    try:
        sp.parent.mkdir(parents=True, exist_ok=True)
        sp.write_text(json.dumps(cur, ensure_ascii=False), encoding="utf-8")
    except Exception:
        pass
    return {"ok": 0, "warn": 1, "unknown": 2}[rep.worst]


if __name__ == "__main__":
    try:
        sys.exit(main())
    except SystemExit:
        raise
    except BaseException:
        print("保存漏れ点検: 確認不能(点検が途中で止まった)")
        sys.exit(2)
