"""否定表現・波質検出・板の長さヒントのテスト。"""

from surf_feel.match import board_hints, detect_waves, detect_waves_with_note, length_classes
from surf_feel.textutil import ngram_overlap, term_hits
from surf_feel.translate import translate_heuristic


def test_term_hits_negation():
    assert term_hits("厚くて掘れない波", "掘れ") == (0, 1)
    assert term_hits("掘れた波", "掘れ") == (1, 0)
    assert term_hits("キレより流す遊び", "キレ") == (0, 1)
    assert term_hits("キレはいらない", "キレ") == (0, 1)
    # 「ずっと」を否定の「ず」と誤認しない
    assert term_hits("走ってずっと気持ちいい", "走って") == (1, 0)


def test_negated_axis_is_suppressed():
    feel = translate_heuristic("キレはいらない、ゆったりトリムしていたい")
    assert feel.response < 0.1
    assert feel.stillness > 0.5


def test_detect_waves():
    assert detect_waves("頭オーバーの掘れたリーフ") == {"big", "hollow"}
    assert detect_waves("厚くて掘れない波") == set()
    assert detect_waves("ゆるいリズムで弧を描く") == set()  # 「ゆるい波」ではない
    assert "small" in detect_waves_with_note("", "腰")


def test_length_and_board_hints():
    assert length_classes("ロングボードなのにカットバック") == {"long"}
    assert "twin" in board_hints("ツインで横に滑らせる")
    assert board_hints("ツインじゃない板") == set()


def test_ngram_overlap():
    assert ngram_overlap("パドル一掻きでもう滑っている", "パドル一掻きでもう滑っている") == 1.0
    assert ngram_overlap("全然関係ない", "パドル一掻き") == 0.0
