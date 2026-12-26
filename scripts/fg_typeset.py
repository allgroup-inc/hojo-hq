"""もらいわすれ堂: 文の最後の数文字だけが次の行に落ちないようにする(組版の小さな部品)。

スマホ幅で「…可能性があり / ます」のように1〜2文字だけが行に残ると読みにくい。
文末の数文字を改行しない塊(<span class="nw">)にして、塊ごと次の行へ送る。
ページ側に `.nw{white-space:nowrap}` の1行が要る。
"""


def keep_tail(text, esc, n=6):
    """text の末尾 n 文字を改行しない塊にして、エスケープ済みの HTML を返す。短い文はそのまま。"""
    s = text or ""
    if len(s) <= n + 4:
        return esc(s)
    return esc(s[:-n]) + '<span class="nw">' + esc(s[-n:]) + "</span>"


def self_test():
    import html
    e = html.escape
    assert keep_tail("短い文", e) == "短い文"
    out = keep_tail("世帯が対象となる可能性があります", e)
    assert out.endswith('<span class="nw">性があります</span>'), out
    assert keep_tail("A<B&Cの制度が対象となる可能性があります", e).startswith("A&lt;B&amp;C")
    assert keep_tail(None, e) == ""
    return "OK"


if __name__ == "__main__":
    print("fg_typeset self-test:", self_test())
