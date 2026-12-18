"""正規URL(canonical)・OGP の URL が、スキーム(https://)つきの絶対URLになっていること。

2026-12-18: fg_seo / fg_yamanashi の MOVED_TO が "moradou.jp"(https:// なし)になっており、
area/kit/life の全ページの canonical と og:url が "moradou.jp/kit/…" という相対URLになっていた。
検索エンジンはこれを今のページからの相対パスとして読み、存在しないURLを正規URLとして受け取る。
あわせて、公開停止中の山梨版(scripts/stopped_sites.json)は MOVED_TO も手で入れられており、
山梨のページが沖縄のページ(moradou.jp/life/ 等)を正規URLとして名乗っていた。
moradou_cutover.py が書く値と同じであること、停止中のサイトは None のままであることを確かめる。
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scripts"))

import fg_seo  # noqa: E402
import fg_yamanashi  # noqa: E402
import moradou_cutover  # noqa: E402


def _ok(url):
    return url.startswith("https://")


def test_moved_to_is_none_or_absolute_https():
    for mod in (fg_seo, fg_yamanashi):
        assert mod.MOVED_TO is None or _ok(mod.MOVED_TO), f"{mod.__name__}.MOVED_TO={mod.MOVED_TO!r}"


MODULES = {"scripts/fg_seo.py": fg_seo, "scripts/fg_yamanashi.py": fg_yamanashi}


def test_moved_to_matches_cutover_targets():
    # 切替ツールが書く値と同じであること(手で書き換えてずれたのが今回の原因)。
    # 公開停止中のサイトは切替の対象外なので None のまま。
    stopped = moradou_cutover._effective_stopped()
    for key, rel, new in moradou_cutover._ALL_TARGETS:
        mod = MODULES[rel]
        if key in stopped:
            assert mod.MOVED_TO is None, f"{rel} は公開停止中なのに MOVED_TO={mod.MOVED_TO!r}"
        else:
            assert mod.MOVED_TO in (None, new), f"{rel}: {mod.MOVED_TO!r} != {new!r}"


def test_canonical_and_ogp_urls_are_absolute():
    for path in ("", "kit/fk-kuni-jidou-teate/", "life/kosodate/", "area/naha/"):
        assert _ok(fg_seo.canonical_url(path)), fg_seo.canonical_url(path)
        tag = fg_seo.canonical_tag(path)
        assert 'href="https://' in tag, tag
        assert 'content="https://' in fg_seo.ogp_tags("t", "d", path), path


def test_negative_example_is_caught():
    # 検査が「https:// なし」を本当に落とすこと(正例だけで試さない)
    assert not _ok("moradou.jp/kit/x/")
