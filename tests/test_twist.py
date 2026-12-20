"""「一捻り」(フィンの代替案・次の一本)のテスト。"""

from surf_feel.axes import AXIS_KEYS
from surf_feel.dictionary import load_boards, load_vocab
from surf_feel.match import rank_boards
from surf_feel.models import FeelVector
from surf_feel.translate import translate_heuristic
from surf_feel.twist import detect_current_board, detect_fins, suggest_twist

BOARDS = load_boards()
VOCAB = load_vocab()

# フィードバック fb001 に近いフィール: ハイラインで漂う、動かさない
FLOAT = FeelVector(glide=0.8, flow=0.5, hold=0.85, loose=0.15, response=0.15, stillness=0.8)


def test_every_board_has_fin_options():
    for board in BOARDS.values():
        assert len(board.fin_options) >= 2, board.id
        for o in board.fin_options:
            assert o["key"] and o["setup"] and o["note"]
            assert set(o["shift"]) <= set(AXIS_KEYS), (board.id, o["key"])


def test_detect_fins():
    assert detect_fins("ボードはワン+ 2-6の重めのミッドレングス") == {"2+1"}
    assert detect_fins("１＋２で乗っている") == {"2+1"}
    assert detect_fins("ツインキールのフィッシュ") == {"keel"}
    assert detect_fins("ツインフィンにスタビ") == {"twin", "twin_stab"}
    assert detect_fins("シングルじゃない") == set()
    assert detect_fins("トライしてみた") == set()  # 「挑戦した」の意味では拾わない


def test_detect_current_board():
    assert detect_current_board("ボードはワン+ 2-6の重めのミッドレングス。") == "midlength"
    assert detect_current_board("波がよかった") is None


def _ranked(feel, text=""):
    return rank_boards(feel, BOARDS, VOCAB, text=text)


def test_same_board_gives_fin_change_and_next_board():
    ranked = _ranked(FLOAT)
    primary = ranked[0].board_id
    twist = suggest_twist(FLOAT, ranked, BOARDS, current_board=primary, current_fin="2+1")
    assert twist.base_is_current
    assert twist.mode == "same"
    assert "答え合わせ" in twist.headline and "買い替える必要はありません" in twist.headline
    assert twist.fin_ideas
    assert all("2+1" not in i.setup for i in twist.fin_ideas)
    kinds = [d.kind for d in twist.discoveries]
    assert kinds == ["same_moment", "contrast"]
    assert all(d.board_id != primary for d in twist.discoveries)
    assert twist.discoveries[0].board_id != twist.discoveries[1].board_id


def test_log_rider_who_already_found_it_gets_a_different_pleasure():
    # 公開版の評価(2026-12-20)がきっかけ。文は評価の原文ではなく、同じ内容をこちらで書いたもの
    # ログ+シングルで満足している人に、隣の板(グライダー)ではなく性格の離れた板を出す
    text = "用交叉步走到板頭，也會做 round house cutback"
    feel = translate_heuristic(text, VOCAB)
    ranked = _ranked(feel, text)
    assert ranked[0].board_id == "log"
    twist = suggest_twist(feel, ranked, BOARDS, text=text, current_board="log",
                          current_fin="single", lang="zh-TW")
    assert twist.mode == "same"
    assert "不需要換板" in twist.headline
    contrast = next(d for d in twist.discoveries if d.kind == "contrast")
    assert contrast.board_id not in {"log", "hplongboard", "glider"}
    assert "還沒認識的舒服" in contrast.title


def test_no_discoveries_when_current_board_differs_or_unknown():
    ranked = _ranked(FLOAT)
    other = next(b for b in BOARDS if b != ranked[0].board_id)
    assert suggest_twist(FLOAT, ranked, BOARDS, current_board=other).discoveries == []
    assert suggest_twist(FLOAT, ranked, BOARDS).mode == "none"


def test_floaty_feel_on_midlength_suggests_single():
    ranked = _ranked(FLOAT)
    twist = suggest_twist(FLOAT, ranked, BOARDS, current_board="midlength", current_fin="2+1")
    assert twist.fin_ideas[0].setup.startswith("シングル")


def test_current_fin_from_text_is_excluded():
    text = "ワン+2で乗っているミッドレングスで、ハイラインを漂った"
    ranked = _ranked(FLOAT, text)
    twist = suggest_twist(FLOAT, ranked, BOARDS, text=text)
    assert twist.base_board_id == "midlength"
    assert all(not i.setup.startswith("2+1") for i in twist.fin_ideas)


def test_other_current_board_gets_fin_ideas_for_that_board():
    feel = FeelVector(glide=0.45, flow=0.85, hold=0.45, loose=0.5, response=0.7, stillness=0.15)
    ranked = _ranked(feel)
    other = next(b for b in ("performance", "log") if b != ranked[0].board_id)
    twist = suggest_twist(feel, ranked, BOARDS, current_board=other)
    assert twist.base_board_id == other
    assert twist.next_board is None
