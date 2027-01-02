"""保存漏れ点検 第7版の合成試験(第6版63件+D-13+ChatGPT版第6版から取り込んだ安全策)。一時フォルダの練習用リポジトリだけを使う。"""
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))
import asset_guard as ag  # noqa: E402

ENV = {**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.invalid",
       "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.invalid"}


def sh(cwd, *args):
    return subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True, env=ENV).stdout.decode().strip()


def commit(w, name, text="x", msg=None):
    (w / name).write_text(text); sh(w, "add", name); sh(w, "commit", "-qm", msg or name)
    return sh(w, "rev-parse", "HEAD")


NET_ATTEMPTS = []


@pytest.fixture(autouse=True)
def no_external_network(monkeypatch):
    """D-08: 合成試験は手元の一時リポジトリだけで完結させる。
    ① git にはローカル(file)以外の通信方式を使わせない(GIT_ALLOW_PROTOCOL=file)=通信が起きない
    ② それより前に、ローカル以外への照合を「試みた」時点で試験を失敗にする=試みも許さない"""
    monkeypatch.setitem(ag.GIT_ENV, "GIT_ALLOW_PROTOCOL", "file")
    real = ag._run
    def guarded(repo, args, timeout):
        if args and args[0] == "ls-remote":
            target = args[-1]
            if ag.scheme_of(target) != "file":
                NET_ATTEMPTS.append(target)
                pytest.fail("合成試験で外部への照合を試みた(試験失敗)")
        return real(repo, args, timeout)
    monkeypatch.setattr(ag, "_run", guarded)
    yield


@pytest.fixture
def world(tmp_path, monkeypatch):
    monkeypatch.setenv("ASSET_GUARD_STATE_DIR", str(tmp_path / "state"))
    remote = tmp_path / "remote.git"
    sh(tmp_path, "init", "-q", "--bare", "-b", "main", str(remote))
    w = tmp_path / "w"
    sh(tmp_path, "clone", "-q", str(remote), str(w))
    (w / ".gitignore").write_text(".env\n*.log\nnotes_local.md\n")
    commit(w, "a.txt", "a\n", "base")
    sh(w, "add", "-A"); sh(w, "commit", "-qm", "ignore")
    sh(w, "push", "-q", "origin", "HEAD:main"); sh(w, "branch", "-q", "-u", "origin/main")
    return tmp_path, remote, w


def origin_url(w):
    return sh(w, "remote", "get-url", "origin")


APPROVED = {}


def run(w, remote=False, watched=(), approved=None):
    if approved is None:
        approved = APPROVED.get(str(w)) or {ag.url_hash(origin_url(w))}
    return ag.run(w, remote, 3, list(watched), set(approved))


def A(w):
    """main() に渡す承認済み保存先(URL は画面に出ない)。"""
    return ["--approved-url", APPROVED.get("url:" + str(w)) or origin_url(w)]


def find(rep, part):
    hits = [i for i in rep.items if part in i["key"]]
    assert hits, f"{part} が無い: {[i['key'] for i in rep.items]}"
    return hits[0]


# ---------- 既存18件(第1版)の内容を第2版の項目名で維持 ----------

def test_01_clean_repo_is_ok_and_silent(world, capsys):
    _, _, w = world
    assert run(w, remote=True).worst == "ok"
    assert ag.main([str(w), *A(w), "--quiet-unchanged", "--remote"]) == 0
    assert capsys.readouterr().out == ""


def test_02_unpushed_on_other_branch_and_no_upstream(world):
    _, _, w = world
    sh(w, "checkout", "-qb", "feature"); commit(w, "b.txt"); sh(w, "checkout", "-q", "main")
    i = find(run(w), "未pushのコミット")
    assert i["status"] == "warn" and i["count"] == 1


def test_03_uncommitted_untracked_stash(world):
    _, _, w = world
    (w / "a.txt").write_text("changed\n"); (w / "新規 ファイル.txt").write_text("x")
    rep = run(w)
    assert find(rep, "未コミットの変更")["count"] == 1
    u = find(rep, "未追跡(重要の可能性)")
    assert u["count"] == 1 and u["names"] == ["新規 ファイル.txt"]
    sh(w, "stash", "push", "-q", "--include-untracked")
    assert find(run(w), "一時退避")["count"] == 1


def test_04_other_worktree_changes(world):
    tmp, _, w = world
    sh(w, "worktree", "add", "-q", str(tmp / "w2"), "-b", "wt")
    (tmp / "w2" / "a.txt").write_text("wt change\n")
    rep = run(w)
    assert find(rep, "未コミットの変更")["count"] == 1 and find(rep, "別の作業フォルダ")["count"] == 1


def test_05_detached_commit_is_found(world):
    _, _, w = world
    sh(w, "checkout", "-q", "--detach"); commit(w, "d.txt"); sh(w, "checkout", "-q", "main")
    assert find(run(w), "どのブランチにも属さない")["count"] >= 1


def test_06_branch_deleted_on_github_side(world):
    _, remote, w = world
    sh(w, "checkout", "-qb", "gone"); commit(w, "g.txt"); sh(w, "push", "-q", "-u", "origin", "gone"); sh(w, "checkout", "-q", "main")
    sh(remote, "branch", "-D", "gone")
    rep = run(w, remote=True)
    assert find(rep, "未pushのコミット")["count"] == 0
    g = find(rep, "GitHub 側で消えた")
    assert g["status"] == "warn" and g["names"] == ["gone"]


def test_07_unreachable_remote_is_unknown_not_ok(world):
    _, _, w = world
    sh(w, "remote", "set-url", "origin", str(w.parent / "nowhere.git"))
    rep = run(w, remote=True)                      # 承認済み=新しい URL(実在しないフォルダ)
    # 第5版: 実在しないローカルの保存先は承認に一致させない → 通信せず「確認不能」
    assert find(rep, "承認済みの保存先との照合")["status"] == "unknown" and rep.worst == "unknown"


def test_08_multiple_remotes_warns(world):
    _, remote, w = world
    tmp = w.parent; b = tmp / "backup.git"; sh(tmp, "init", "-q", "--bare", "-b", "main", str(b))
    sh(w, "remote", "add", "backup", str(b))
    rep = run(w, remote=True)
    assert find(rep, "リモートが複数")["status"] == "warn"
    assert find(rep, "照合対象外のリモート")["count"] == 1        # 許可していない backup は照合しない


def test_09_watched_file_differs_from_main(world):
    _, _, w = world
    sh(w, "checkout", "-qb", "x"); (w / "a.txt").write_text("other\n"); sh(w, "commit", "-qam", "x"); sh(w, "checkout", "-q", "main")
    assert find(run(w, watched=["a.txt"]), "監視ファイル1")["names"] == ["x"]


def test_10_shallow_is_partially_unknown(world):
    tmp, remote, _ = world
    s = tmp / "s"
    sh(tmp, "clone", "-q", "--depth", "1", f"file://{remote}", str(s))
    assert find(run(s), "浅い履歴")["status"] == "unknown"


def test_11_change_during_check_is_unknown(world, monkeypatch):
    _, _, w = world
    real = ag.check_local
    monkeypatch.setattr(ag, "check_local", lambda repo, rep, wt, saved=None: ((w / "late.txt").write_text("late"), real(repo, rep, wt, saved)))
    assert find(run(w), "点検中の変化")["status"] == "unknown"


def test_12_checker_crash_is_unknown(world, monkeypatch):
    _, _, w = world
    monkeypatch.setattr(ag, "check_local", lambda *a: 1 / 0)
    rep = run(w)
    assert find(rep, "点検の異常")["status"] == "unknown" and rep.worst == "unknown"


def test_13_not_a_repository_is_unknown(tmp_path):
    assert run(tmp_path, approved={"x"}).worst == "unknown"


def test_14_notification_dedup_change_and_reminder():
    warn = {"summary": {"s": ["warn", "high", 1, "aa"]}}
    assert ag.should_notify(None, warn, 1000, 3600)
    prev = {"summary": {"s": ["warn", "high", 1, "aa"]}, "notified_at": 1000}
    assert not ag.should_notify(prev, warn, 1500, 3600)
    assert ag.should_notify(prev, warn, 1000 + 3600, 3600)
    assert ag.should_notify(prev, {"summary": {"s": ["warn", "high", 2, "aa"]}}, 1500, 3600)
    low = {"summary": {"x": ["warn", "low", 1, "bb"]}}
    assert not ag.should_notify({"summary": low["summary"], "notified_at": 0}, low, 10**9, 3600)


def test_15_corrupt_state_file_leads_to_notify(world, capsys):
    _, _, w = world
    (w / "u.txt").write_text("u")
    p = ag.state_path(w); p.parent.mkdir(parents=True, exist_ok=True); p.write_text("{壊れた")
    assert ag.main([str(w), *A(w), "--quiet-unchanged"]) == 1 and "警告" in capsys.readouterr().out
    assert ag.main([str(w), *A(w), "--quiet-unchanged"]) == 1 and capsys.readouterr().out == ""


def test_16_default_output_has_counts_only_and_state_has_no_names(world, capsys):
    _, _, w = world
    (w / "顧客名_山田.txt").write_text("x")
    ag.main([str(w), *A(w)])
    out = capsys.readouterr().out
    assert "山田" not in out and "未追跡(重要の可能性): 1件" in out
    assert "山田" not in ag.state_path(w).read_text(encoding="utf-8")
    ag.main([str(w), *A(w), "--detail"])
    assert "山田" in capsys.readouterr().out


def test_17_checker_writes_nothing_inside_repo(world):
    _, _, w = world
    before = sorted(str(p) for p in w.rglob("*"))
    git_before = sh(w, "for-each-ref", "--format=%(refname) %(objectname)")
    ag.main([str(w), *A(w), "--quiet-unchanged", "--remote"])
    assert sorted(str(p) for p in w.rglob("*")) == before                    # .git の中も含めて増減なし
    assert sh(w, "for-each-ref", "--format=%(refname) %(objectname)") == git_before   # fetch もしない


def test_18_works_with_memory_off_present(world):
    _, _, w = world
    (w / ".claude").mkdir(); (w / ".claude" / "memory.off").write_text("")
    assert find(run(w), "未追跡")["key"]


# ---------- 第017号の追加試験 ----------

def test_d01_remote_rewound_with_same_branch_name_is_warned(world):
    """D-01: ブランチ名は同じまま、GitHub 側のコミットが以前に戻った。"""
    _, remote, w = world
    base = sh(w, "rev-parse", "HEAD")
    commit(w, "pushed.txt"); sh(w, "push", "-q", "origin", "main")
    sh(remote, "update-ref", "refs/heads/main", base)          # GitHub 側だけ巻き戻る
    rep = run(w, remote=True)
    assert find(rep, "未pushのコミット")["count"] == 0          # 手元の追跡情報では push 済みに見える
    assert find(rep, "巻き戻った")["status"] == "warn"
    assert find(rep, "GitHub に無いコミットがある")["names"] == ["main(1)"]
    assert rep.worst == "warn"


def test_d01_remote_rewritten_is_warned(world):
    _, remote, w = world
    base = sh(w, "rev-parse", "HEAD")
    known = commit(w, "k.txt"); sh(w, "push", "-q", "origin", "main")
    sh(w, "checkout", "-q", "-b", "tmp", base); other = commit(w, "other.txt"); sh(w, "checkout", "-q", "main")
    sh(w, "push", "-q", "--force", "origin", f"{other}:refs/heads/main")
    sh(w, "update-ref", "refs/remotes/origin/main", known)      # 手元の追跡情報は古いまま
    sh(w, "branch", "-q", "-D", "tmp")
    rep = run(w, remote=True)
    assert find(rep, "書き換えられた")["status"] == "warn"
    assert find(rep, "手元と GitHub が分岐")["status"] == "warn"


def test_d01_remote_ahead_is_not_a_leak(world):
    tmp, remote, w = world
    o = tmp / "o"; sh(tmp, "clone", "-q", str(remote), str(o)); commit(o, "o.txt"); sh(o, "push", "-q", "origin", "main")
    sh(w, "fetch", "-q")                                        # 試験の準備としてだけ fetch(点検自身はしない)
    rep = run(w, remote=True)
    assert find(rep, "GitHub 側が先行")["count"] == 1 and rep.worst == "ok"


def test_d01_local_ahead_is_warned(world):
    _, _, w = world
    commit(w, "local.txt")
    rep = run(w, remote=True)
    assert find(rep, "未pushのコミット")["count"] == 1
    assert find(rep, "GitHub に無いコミットがある")["names"] == ["main(1)"]


def test_d01_history_missing_is_unknown_not_ok(world):
    tmp, remote, w = world
    o = tmp / "o"; sh(tmp, "clone", "-q", str(remote), str(o)); commit(o, "o.txt"); sh(o, "push", "-q", "origin", "main")
    rep = run(w, remote=True)                                   # w は fetch していないので相手のコミットを持たない
    assert find(rep, "照合に必要な履歴が手元に無い")["status"] == "unknown" and rep.worst == "unknown"


def test_d02_json_has_no_names_without_detail(world, capsys):
    _, _, w = world
    (w / "顧客名_山田.txt").write_text("x")
    ag.main([str(w), *A(w), "--json"])
    out = capsys.readouterr().out
    assert "山田" not in out and "names" not in out
    ag.main([str(w), *A(w), "--json", "--detail"])
    assert "山田" in capsys.readouterr().out


def test_d02_error_output_has_no_raw_paths(world, capsys):
    _, _, w = world
    secret_dir = w.parent / "秘密_取引先名"
    sh(w, "remote", "set-url", "origin", str(secret_dir / "x.git"))
    ag.main([str(w), *A(w), "--remote", "--json"])          # 承認済み=秘密の名前を含む URL(出力に出てはいけない)
    out = capsys.readouterr().out
    assert "秘密_取引先名" not in out and "承認済みの保存先との照合" in out and '"unknown"' in out


def test_add1_same_count_but_changed_content_renotifies(world, capsys):
    _, _, w = world
    (w / "a.txt").write_text("v1\n")
    assert ag.main([str(w), *A(w), "--quiet-unchanged"]) == 1 and capsys.readouterr().out
    assert ag.main([str(w), *A(w), "--quiet-unchanged"]) == 1 and capsys.readouterr().out == ""
    (w / "a.txt").write_text("v2\n")                             # 件数は1のまま、中身だけ変わる
    assert ag.main([str(w), *A(w), "--quiet-unchanged"]) == 1 and capsys.readouterr().out


def test_add2_same_named_items_do_not_overwrite_in_summary():
    rep = ag.Report()
    rep.add("同じ項目", "unknown", "high", 1)
    rep.add("同じ項目", "ok", "low", 0)
    s = ag.summarize(rep)
    assert len(s) == 2 and any(v[0] == "unknown" for v in s.values())


def test_add3_only_allowed_remote_is_queried(world, monkeypatch):
    _, remote, w = world
    approved = {ag.url_hash(origin_url(w))}
    sh(w, "remote", "add", "other", str(w.parent / "never-contacted.git"))
    asked = []
    real = ag.git
    def spy(repo, *args, **kw):
        if args[:1] == ("ls-remote",):
            asked.append(args[-1])
        return real(repo, *args, **kw)
    monkeypatch.setattr(ag, "git", spy)
    run(w, remote=True, approved=approved)
    assert set(asked) == {origin_url(w)}                         # 第4版: 名前ではなく確かめた URL へ照合する


def test_add4_watched_file_deleted_in_branch(world):
    _, _, w = world
    sh(w, "checkout", "-qb", "del"); sh(w, "rm", "-q", "a.txt"); sh(w, "commit", "-qm", "rm"); sh(w, "checkout", "-q", "main")
    assert find(run(w, watched=["a.txt"]), "監視ファイル1")["names"] == ["del(削除)"]


def test_add5_secret_like_and_important_are_separated(world):
    _, _, w = world
    (w / ".env").write_text("SECRET=1")                          # 無視設定+秘密
    (w / "notes_local.md").write_text("設計メモ")                 # 無視設定+重要の可能性
    (w / "id_rsa").write_text("x")                               # 未追跡+秘密
    (w / "node_modules").mkdir(); (w / "node_modules" / "x.js").write_text("x")   # 作り直せる
    rep = run(w)
    assert find(rep, "未追跡(秘密の可能性")["count"] == 1
    assert find(rep, "未追跡(重要の可能性)")["count"] == 0
    assert find(rep, "Git管理外(秘密の可能性)")["count"] == 1
    assert find(rep, "Git管理外(重要の可能性)")["count"] == 1


def test_add6_crash_in_main_is_unknown_and_not_saved_as_ok(world, monkeypatch, capsys):
    _, _, w = world
    monkeypatch.setattr(ag, "run", lambda *a, **k: 1 / 0)
    assert ag.main([str(w), *A(w), "--quiet-unchanged"]) == 2
    assert "確認不能" in capsys.readouterr().out
    saved = json.loads(ag.state_path(w).read_text(encoding="utf-8"))
    assert any(v[0] == "unknown" for v in saved["summary"].values())


# ---------- 第018号の追加試験 ----------

def test_d03_remote_config_removed_but_tracking_refs_left_is_unknown(world):
    _, _, w = world
    approved = {ag.url_hash(origin_url(w))}
    sh(w, "config", "--remove-section", "remote.origin")       # 追跡情報 refs/remotes/origin/main は残る
    rep = run(w, remote=True, approved=approved)
    assert find(rep, "承認済みの保存先との照合")["status"] == "unknown"
    assert find(rep, "未pushのコミットがあるブランチ")["status"] == "unknown"   # 古い追跡情報だけで保存済みと断定しない
    assert rep.worst == "unknown"


def test_d03_zero_approved_destinations_is_unknown(world):
    _, _, w = world
    rep = run(w, remote=True, approved=set())
    assert find(rep, "承認済みの保存先の設定")["status"] == "unknown" and rep.worst == "unknown"


def test_d03_name_origin_alone_is_not_trusted(world):
    tmp, remote, w = world
    other = tmp / "other.git"; sh(tmp, "init", "-q", "--bare", "-b", "main", str(other))
    approved = {ag.url_hash(origin_url(w))}
    sh(w, "remote", "set-url", "origin", str(other))            # 名前は origin のまま、接続先だけ違う
    rep = run(w, remote=True, approved=approved)
    assert find(rep, "照合対象外のリモート")["count"] == 1
    assert find(rep, "承認済みの保存先との照合")["status"] == "unknown"


def test_d03_url_normalization_drops_credentials_without_network():
    h = ag.url_hash
    assert h("https://user:SECRETTOKEN@github.com/Org/repo.git") == h("https://github.com/Org/repo")
    assert h("git@github.com:Org/repo.git") != h("https://github.com/Org/repo")   # 第4版: ssh と https は別の承認
    assert h("https://GitHub.com/Org/repo/") == h("https://github.com/Org/repo")
    assert h("https://github.com/Org/repo") != h("https://github.com/Org/other")


def test_d03_url_with_secret_like_path_is_not_printed(world, capsys):
    tmp, _, w = world
    secret = tmp / "SECRETTOKEN_取引先" / "x.git"                # 通信しない(ローカルの存在しない場所)
    sh(w, "remote", "set-url", "origin", str(secret))
    ag.main([str(w), "--approved-url", str(secret), "--remote", "--json", "--timeout", "1"])
    out = capsys.readouterr().out
    assert "SECRETTOKEN" not in out and "取引先" not in out and '"unknown"' in out


@pytest.mark.parametrize("change", ["modified_content", "other_worktree", "stash", "untracked_content"])
def test_d04_changes_during_check_are_detected(world, monkeypatch, change):
    tmp, _, w = world
    (w / "a.txt").write_text("m1\n"); (w / "u.txt").write_text("u1")
    sh(w, "worktree", "add", "-q", str(tmp / "w2"), "-b", "wt2")
    real = ag.check_local
    def mutate(repo, rep, wt, saved=None):
        if change == "modified_content":
            (w / "a.txt").write_text("m2\n")                    # 変更済みファイルの中身だけ再変更(件数は同じ)
        elif change == "other_worktree":
            (tmp / "w2" / "a.txt").write_text("wt\n")
        elif change == "stash":
            sh(w, "stash", "push", "-q", "--", "a.txt")
        elif change == "untracked_content":
            (w / "u.txt").write_text("u2")                       # 未追跡の件数は同じ・中身だけ変化
        return real(repo, rep, wt, saved)
    monkeypatch.setattr(ag, "check_local", mutate)
    assert find(run(w), "点検中の変化")["status"] == "unknown"


def test_d04_remote_changed_during_check_is_unknown(world, monkeypatch):
    tmp, remote, w = world
    o = tmp / "o"; sh(tmp, "clone", "-q", str(remote), str(o))
    real = ag.check_remote
    def push_meanwhile(*a, **k):
        real(*a, **k)
        commit(o, "late.txt"); sh(o, "push", "-q", "origin", "main")   # 照合の途中で保存先が進む
    monkeypatch.setattr(ag, "check_remote", push_meanwhile)
    assert find(run(w, remote=True), "照合中の保存先の変化")["status"] == "unknown"


def test_d05_commit_only_on_unapproved_remote_is_not_saved(world):
    tmp, remote, w = world
    other = tmp / "other.git"; sh(tmp, "init", "-q", "--bare", "-b", "main", str(other))
    sh(w, "remote", "add", "other", str(other))
    sh(w, "checkout", "-qb", "side"); commit(w, "s.txt"); sh(w, "push", "-q", "other", "side"); sh(w, "checkout", "-q", "main")
    rep = run(w)                                                 # 承認済みは origin だけ
    i = find(rep, "未pushのコミットがあるブランチ")
    assert i["status"] == "warn" and i["names"] == ["side(1)"]


def test_d05_local_check_never_claims_independent_storage(world, capsys):
    _, _, w = world
    rep = run(w)
    assert "独立保管済みかは別の確認が要る" in find(rep, "独立保管")["note"]
    assert all("独立保管済み" not in i["key"] for i in rep.items)


# ---------- 第019号の追加試験 ----------

def test_d06_destination_changed_after_approval_is_not_contacted(world, monkeypatch):
    """承認判定の後(手元の点検の終わり)に、origin の接続先を同じコミットを持つ別の複製へ変える。"""
    tmp, remote, w = world
    twin = tmp / "twin.git"; sh(tmp, "clone", "-q", "--bare", str(remote), str(twin))
    approved = {ag.url_hash(origin_url(w))}
    asked = []
    real_git = ag.git
    def spy(repo, *args, **kw):
        if args[:1] == ("ls-remote",):
            asked.append(args[-1])
        return real_git(repo, *args, **kw)
    monkeypatch.setattr(ag, "git", spy)
    real_local = ag.check_local
    def switch_after_local(repo, rep, wt, saved=None):
        real_local(repo, rep, wt, saved)
        sh(w, "remote", "set-url", "origin", str(twin))
    monkeypatch.setattr(ag, "check_local", switch_after_local)
    rep = run(w, remote=True, approved=approved)
    assert str(twin) not in asked and all(str(twin) not in a for a in asked)   # 承認外の接続先には通信しない
    assert rep.worst == "unknown"
    assert find(rep, "接続先設定の変化")["status"] == "unknown"


def test_d06_second_contact_keeps_approval(world, monkeypatch):
    """1回目の照合の後に接続先が変わったら、2回目の照合はしない。"""
    tmp, remote, w = world
    twin = tmp / "twin.git"; sh(tmp, "clone", "-q", "--bare", str(remote), str(twin))
    approved = {ag.url_hash(origin_url(w))}
    asked = []
    real_git = ag.git
    def spy(repo, *args, **kw):
        if args[:1] == ("ls-remote",):
            asked.append(args[-1])
        return real_git(repo, *args, **kw)
    monkeypatch.setattr(ag, "git", spy)
    real_remote = ag.check_remote
    def switch_after_first(*a, **k):
        real_remote(*a, **k)
        sh(w, "remote", "set-url", "origin", str(twin))
    monkeypatch.setattr(ag, "check_remote", switch_after_first)
    rep = run(w, remote=True, approved=approved)
    assert all(str(twin) not in x for x in asked) and len(asked) == 1
    assert rep.worst == "unknown"


def test_d06_local_check_is_default_and_makes_no_contact(world, monkeypatch):
    _, _, w = world
    asked = []
    real_git = ag.git
    monkeypatch.setattr(ag, "git", lambda repo, *a, **k: (asked.append(a[0]) if a[:1] == ("ls-remote",) else None, real_git(repo, *a, **k))[1])
    ag.main([str(w), *A(w)])
    assert asked == []


def test_d07_http_and_https_are_different_approvals():
    assert ag.url_hash("http://example.invalid/org/r") != ag.url_hash("https://example.invalid/org/r")
    assert ag.url_hash("git@github.com:org/r.git") != ag.url_hash("https://github.com/org/r")
    assert ag.url_hash("ssh://git@github.com/org/r.git") == ag.url_hash("git@github.com:org/r.git")


def test_d07_undefined_scheme_is_unknown_and_not_contacted(world, monkeypatch):
    _, _, w = world
    http = "http://example.invalid/org/r"
    sh(w, "remote", "set-url", "origin", http)
    asked = []
    real_git = ag.git
    monkeypatch.setattr(ag, "git", lambda repo, *a, **k: (asked.append(a[-1]) if a[:1] == ("ls-remote",) else None, real_git(repo, *a, **k))[1])
    rep = run(w, remote=True, approved={ag.url_hash(http)})   # http を承認しても、未定義の方式なので使わない
    assert asked == [] and rep.worst == "unknown"
    assert find(rep, "照合対象外のリモート")["count"] == 1


def test_d08_guard_fails_a_test_that_tries_external_contact(world):
    """ガード自体が働くこと: 外部の接続先へ照合しようとすると試験失敗(試みの段階で止まり、通信は起きない)。"""
    _, _, w = world
    with pytest.raises(pytest.fail.Exception):
        ag._run(w, ("ls-remote", "--heads", "https://example.invalid/org/r"), 1)


def test_d08_git_itself_refuses_non_local_protocols(world):
    _, _, w = world
    r = subprocess.run(["git", "-C", str(w), "ls-remote", "https://example.invalid/org/r"],
                       capture_output=True, env={**ag.GIT_ENV})
    assert r.returncode != 0 and b"not allowed" in r.stderr                  # 通信は起きない


# ---------- 第020号 D-09: ローカルの保存先の取り違え ----------

def test_d09_folder_a_and_a_git_are_different(tmp_path):
    a = tmp_path / "a"; b = tmp_path / "a.git"
    sh(tmp_path, "init", "-q", "--bare", str(a)); sh(tmp_path, "init", "-q", "--bare", str(b))
    assert ag.url_hash(str(a)) != ag.url_hash(str(b))


def test_d09_approving_a_does_not_approve_a_git(world):
    tmp, remote, w = world
    a = tmp / "a"; ag_git = tmp / "a.git"
    sh(tmp, "clone", "-q", "--bare", str(remote), str(a)); sh(tmp, "clone", "-q", "--bare", str(remote), str(ag_git))
    sh(w, "remote", "set-url", "origin", str(ag_git))
    rep = run(w, remote=True, approved={ag.url_hash(str(a))})
    assert find(rep, "照合対象外のリモート")["count"] == 1 and rep.worst == "unknown"


def test_d09_relative_path_is_resolved_from_the_repository(world):
    tmp, remote, w = world
    sh(w, "remote", "set-url", "origin", "../remote.git")          # リポジトリのフォルダから見た相対パス
    rep = run(w, remote=True, approved={ag.url_hash(str(remote))})
    assert "照合対象外のリモート" not in [i["key"] for i in rep.items]
    assert rep.worst == "ok"


def test_d09_symlink_to_same_folder_is_same_destination(world):
    tmp, remote, w = world
    link = tmp / "link.git"; link.symlink_to(remote)
    assert ag.url_hash(str(link)) == ag.url_hash(str(remote))       # 定義: 同じ実体を指すリンクは同じ保存先


def test_d09_nonexistent_local_destination_is_unknown_without_contact(world, monkeypatch):
    tmp, _, w = world
    ghost = tmp / "ghost.git"
    sh(w, "remote", "set-url", "origin", str(ghost))
    asked = []
    real_git = ag.git
    monkeypatch.setattr(ag, "git", lambda repo, *a, **k: (asked.append(a[-1]) if a[:1] == ("ls-remote",) else None, real_git(repo, *a, **k))[1])
    rep = run(w, remote=True, approved={ag.url_hash(str(ghost))})
    assert asked == [] and rep.worst == "unknown"


def test_d09_windows_paths_are_normalized_as_text():
    n = ag.normalize_local
    assert n("C:\\Repo\\x.git", None) == n("c:/Repo/x.git", None)
    assert n("C:\\Repo\\x.git", None) != n("C:\\repo\\x.git", None)      # ドライブ文字以外の大小は区別
    assert n("C:\\Repo\\x", None) != n("C:\\Repo\\x.git", None)          # .git を取り除かない


# ---------- 第021号 D-10〜D-12 ----------

@pytest.fixture
def read_spy(monkeypatch):
    """asset_guard がファイルを開いた(読もうとした)パスをすべて記録する。"""
    opened = []
    real_open = open
    def spy(file, mode="r", *a, **k):
        opened.append(os.path.realpath(str(file)))
        return real_open(file, mode, *a, **k)
    monkeypatch.setattr(ag, "open", spy, raising=False)
    real_rb = Path.read_bytes
    def rb(self):
        opened.append(os.path.realpath(str(self)))
        return real_rb(self)
    monkeypatch.setattr(Path, "read_bytes", rb)
    return opened


def _run_all_paths(w):
    """通常点検・点検前後の比較・表示・JSON・状態控えをすべて通す。"""
    run(w); ag.main([str(w), *A(w)]); ag.main([str(w), *A(w), "--json"]); ag.main([str(w), *A(w), "--detail"])


def test_d10_secret_candidates_are_never_read(world, read_spy, capsys):
    tmp, _, w = world
    secrets = [w / "keys.txt", w / "id_rsa", w / "secret_token.json"]
    for p in secrets:
        p.write_text("SYNTHETIC-SECRET-CONTENT")
    (w / "a.txt").write_text("normal change\n")                      # 普通の変更は読んでよい
    sh(w, "add", "keys.txt"); sh(w, "commit", "-qm", "k"); (w / "keys.txt").write_text("changed-secret")  # 変更済みの秘密候補
    _run_all_paths(w)
    out = capsys.readouterr().out
    assert not [p for p in read_spy if any(p == os.path.realpath(s) for s in secrets)], "秘密候補の中身を読んだ"
    assert "SYNTHETIC-SECRET" not in out and "changed-secret" not in out
    state = ag.state_path(w).read_text(encoding="utf-8")
    import hashlib as _h
    assert _h.sha256(b"SYNTHETIC-SECRET-CONTENT").hexdigest()[:16] not in state   # 中身の指紋も保存しない


def test_d10_secret_candidate_in_other_worktree_is_not_read(world, read_spy):
    tmp, _, w = world
    sh(w, "worktree", "add", "-q", str(tmp / "w2"), "-b", "wt")
    s = tmp / "w2" / ".env.local"; s.write_text("SYNTHETIC")
    _run_all_paths(w)
    assert os.path.realpath(s) not in read_spy


def test_d10_secret_change_is_still_noticed_without_reading(world):
    _, _, w = world
    k = w / "keys.txt"; k.write_text("a")
    sig1 = ag.content_sig(w, ["keys.txt"])
    import time as _t; _t.sleep(0.01); k.write_text("bb")             # 大きさ・時刻は変わる
    assert ag.content_sig(w, ["keys.txt"]) != sig1


def test_d11_symlink_to_outside_is_not_followed(world, read_spy):
    tmp, _, w = world
    outside = tmp / "outside_secret.txt"; outside.write_text("OUTSIDE-SYNTHETIC")
    (w / "link_out.txt").symlink_to(outside)
    _run_all_paths(w)
    assert os.path.realpath(outside) not in read_spy


def test_d11_broken_and_looping_links_do_not_crash(world):
    tmp, _, w = world
    (w / "broken").symlink_to(tmp / "nowhere")
    (w / "loop1").symlink_to(w / "loop2"); (w / "loop2").symlink_to(w / "loop1")
    rep = run(w)
    assert "点検の異常" not in [i["key"] for i in rep.items]


def test_d11_unreadable_is_reported_as_unknown_via_simulation(world, monkeypatch):
    """第7版: 本文は開かないので、確かめられない状態は lstat の権限不足で模擬する(期待は同じ: 確認不能)。"""
    _, _, w = world
    (w / "a.txt").write_text("changed\n")
    real = os.lstat
    def deny(path, *a, **k):
        if str(path).endswith("a.txt"):
            raise PermissionError("合成の権限不足")
        return real(path, *a, **k)
    monkeypatch.setattr(ag.os, "lstat", deny)
    rep = run(w)
    assert find(rep, "中身を確かめられないファイル")["status"] == "unknown" and rep.worst == "unknown"


def test_d12_restored_mtime_is_still_seen_via_ctime_and_limit_is_documented(world):
    """第7版: 本文を読まず、状態変更時刻(ctime)も使う。更新時刻を戻した同じ大きさの書き換えも見える(Linux)。"""
    _, _, w = world
    big = w / "big.bin"; big.write_bytes(b"x" * 100)
    s1 = ag.content_sig(w, ["big.bin"])
    st = os.stat(big)
    import time as _t; _t.sleep(0.01)
    big.write_bytes(b"y" * 100); os.utime(big, ns=(st.st_atime_ns, st.st_mtime_ns))
    assert ag.content_sig(w, ["big.bin"]) != s1
    assert "限界" in ag.content_sig.__doc__ and "Windows" in ag.content_sig.__doc__



# ---------- 第023号 D-13: 一般ファイルも本文を読まない ----------

@pytest.mark.parametrize("name,data", [
    ("customer.csv", b"name,phone\nSYNTH,000"), ("report.xlsx", b"PK\x03\x04SYNTH"), ("doc.pdf", b"%PDF-1.4 SYNTH"),
    ("data.json", b'{"k":"SYNTH"}'), ("voice.wav", b"RIFF....WAVEfmt SYNTH"), ("photo.png", b"\x89PNG\r\n\x1a\nSYNTH"),
    ("memo.txt", b"SYNTH TEXT"), ("id_ed25519", b"SYNTH KEY"),
])
def test_d13_no_file_body_is_opened_for_any_type(world, read_spy, name, data):
    tmp, _, w = world
    p = w / name; p.write_bytes(data)                                   # 未追跡
    (w / "a.txt").write_text("modified\n")                              # 変更済み
    sh(w, "worktree", "add", "-q", str(tmp / "w2"), "-b", "wt3"); (tmp / "w2" / name).write_bytes(data)   # 別の作業フォルダ
    (w / ("link_" + name)).symlink_to(p)                                 # リンク
    _run_all_paths(w)
    inside = [x for x in read_spy if os.path.realpath(str(w)) in x or os.path.realpath(str(tmp / "w2")) in x]
    assert inside == [], f"作業フォルダ内のファイル本文を開いた: {inside}"


def test_d13_renamed_file_is_parsed_correctly_and_not_read(world, read_spy):
    _, _, w = world
    sh(w, "mv", "a.txt", "renamed.txt")                                  # 名称変更(R)
    rep = run(w)
    m = find(rep, "未コミットの変更")
    assert m["count"] == 1 and m["names"] == ["renamed.txt"]            # 元のパスを別項目として誤解しない
    assert not [x for x in read_spy if x.endswith("renamed.txt")]


def test_d13_change_detected_without_reading(world):
    _, _, w = world
    (w / "u.csv").write_text("v1")
    s1 = ag.content_sig(w, ["u.csv"])
    import time as _t; _t.sleep(0.01)
    (w / "u.csv").write_text("v2")                                       # 同じ大きさの書き換え
    assert ag.content_sig(w, ["u.csv"]) != s1


def test_d13_state_and_output_have_no_body_or_body_hash(world, capsys):
    _, _, w = world
    body = b"SYNTH-CUSTOMER-ROW"
    (w / "c.csv").write_bytes(body)
    ag.main([str(w), *A(w), "--json", "--detail"])
    out = capsys.readouterr().out
    import hashlib as _h
    state = ag.state_path(w).read_text(encoding="utf-8")
    for x in (body.decode(), _h.sha256(body).hexdigest()[:16]):
        assert x not in out and x not in state


# ---------- 第023号 ChatGPT版第6版から取り込んだ安全策 ----------

@pytest.mark.parametrize("bad", ["/etc/passwd", "../outside.txt", "a/../../x", ""])
def test_v7_paths_outside_the_worktree_are_unknown(world, bad):
    tmp, _, w = world
    ag.UNREADABLE.clear()
    ag.content_sig(w, [bad])
    assert ag.UNREADABLE, "作業フォルダ外を指す名前が確認不能にならない"
    ag.UNREADABLE.clear()


def test_v7_symlinked_parent_folder_is_not_walked_into(world, read_spy, monkeypatch):
    tmp, _, w = world
    outside = tmp / "outside_dir"; outside.mkdir(); (outside / "secret.txt").write_text("OUTSIDE-SYNTHETIC")
    (w / "linkdir").symlink_to(outside, target_is_directory=True)
    seen = []
    real_lstat = os.lstat
    monkeypatch.setattr(ag.os, "lstat", lambda p, *a, **k: (seen.append(os.path.abspath(str(p))), real_lstat(p, *a, **k))[1])
    sig1 = ag.content_sig(w, ["linkdir/secret.txt"])
    assert str(outside / "secret.txt") not in seen and str(w / "linkdir" / "secret.txt") not in seen
    assert os.path.realpath(outside / "secret.txt") not in read_spy
    (outside / "secret.txt").write_text("CHANGED-OUTSIDE")
    assert ag.content_sig(w, ["linkdir/secret.txt"]) == sig1               # リンク先の変化は追わない(リンクの文字列だけ)


def test_v7_deleted_file_is_a_change_not_unknown(world):
    tmp, _, w = world
    f = w / "gone.txt"; f.write_text("x")
    ag.UNREADABLE.clear()
    s1 = ag.content_sig(w, ["gone.txt"])
    f.unlink()
    s2 = ag.content_sig(w, ["gone.txt"])
    assert s1 != s2 and not ag.UNREADABLE
    ag.UNREADABLE.clear()


def test_v7_partial_fetch_is_disabled():
    assert ag.GIT_ENV["GIT_NO_LAZY_FETCH"] == "1"
