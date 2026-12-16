"""辞書・カタログの整合性テスト。"""

from surf_feel.dictionary import load_boards, load_vocab


def test_boards_load():
    boards = load_boards()
    assert set(boards) == {
        "fish", "twin", "midlength", "performance", "glider", "log",
        "egg", "groveler", "stepup", "singlepin", "hplongboard",
    }
    for b in boards.values():
        assert b.length_class in {"short", "mid", "long"}
        assert all(0.0 <= v <= 1.0 for v in b.wave_fit.values())
        assert b.volume_factor >= 1.0
        assert b.fin_setup
        for band in ("light", "mid", "heavy"):
            assert band in b.dims


def test_vocab_loads_and_traits_reference_known_boards():
    boards = load_boards()
    vocab = load_vocab()
    assert len(vocab) >= 20
    # 各エントリは少なくとも1つ、既知のボードIDを指していること
    for entry in vocab:
        board_ids = [t for t in entry.board_traits if t in boards]
        assert board_ids, f"ボードIDを含まない語彙: {entry.expression}"


def test_vocab_axes_in_range():
    for entry in load_vocab():
        for v in entry.feel_axes.as_list():
            assert 0.0 <= v <= 1.0


def test_every_board_has_vocab():
    """語彙経由の得票がゼロのボードがないこと(新ボード追加時の語彙漏れ検知)。"""
    boards = load_boards()
    vocab = load_vocab()
    covered = {t for e in vocab for t in e.board_traits}
    assert set(boards) <= covered


def test_models_avoid_pipe_union_for_python39():
    """pydantic は実行時に型を評価するため、Python 3.9 では `X | None` が使えない。"""
    import re
    from pathlib import Path

    src = (Path(__file__).resolve().parents[1] / "src" / "surf_feel" / "models.py").read_text(encoding="utf-8")
    assert not re.search(r"^\s+\w+: [^=\n]*\|", src, re.M), "models.py では Optional[...] を使う"
