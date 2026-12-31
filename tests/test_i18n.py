"""英語・繁体字中国語への対応。"""

from surf_feel.evaluate import evaluate, load_cases
from surf_feel.i18n import normalize_lang
from surf_feel.match import board_hints, detect_waves, length_classes
from surf_feel.textutil import term_hits
from surf_feel.translate import is_weak_signal, translate_heuristic
from surf_feel.twist import detect_fins
from surf_feel.web import meta, run_pipeline


def test_normalize_lang():
    assert normalize_lang("en-US") == "en"
    assert normalize_lang("zh-Hant-TW") == "zh-TW"
    assert normalize_lang("zh_HK") == "zh-TW"
    assert normalize_lang("ja") == "ja"
    assert normalize_lang(None) == "ja"
    assert normalize_lang("fr") == "ja"  # 不明はこれまでどおり日本語(画面側は英語を選ぶ)


def test_english_terms_are_case_insensitive_and_start_at_word():
    assert term_hits("The RAIL engaged", "rail engag") == (1, 0)
    assert term_hits("a long trail of foam", "rail") == (0, 0)  # trail の中の rail は数えない
    assert term_hits("kept gliding", "glid") == (1, 0)  # 語幹は活用形にも当たる
    assert term_hits("I read a surf blog", "log") == (0, 0)


def test_english_negation():
    assert term_hits("it was not loose at all", "loose") == (0, 1)
    assert term_hits("I didn't need speed", "speed") == (0, 1)
    assert term_hits("loose and fast", "loose") == (1, 0)


def test_chinese_negation():
    assert term_hits("速度不夠", "速度") == (0, 1)
    assert term_hits("板子不穩定", "穩定") == (0, 1)
    assert term_hits("很穩定", "穩定") == (1, 0)


def test_english_feel():
    feel = translate_heuristic("Loose and skatey, the tail released easily")
    assert feel.loose > 0.5
    assert not is_weak_signal(feel)
    calm = translate_heuristic("Just trimmed and noserided, totally calm")
    assert calm.stillness > 0.5


def test_still_as_yet_is_not_stillness():
    # 「still on my line」の still は「まだ」。静けさとは読まない
    feel = translate_heuristic("Came out of the barrel still on my line")
    assert feel.stillness < 0.3
    assert feel.hold > 0.5


def test_chinese_feel():
    feel = translate_heuristic("在及腰的浪上一直滑行，轉彎一個接一個很流暢")
    assert feel.glide > 0.5 and feel.flow > 0.5
    # 「放鬆」(リラックス)の「鬆」をルースと数えない
    relaxed = translate_heuristic("站在板頭上，很放鬆")
    assert relaxed.loose < 0.3 and relaxed.stillness > 0.5


def test_chinese_maneuver_terms():
    # 公開版の評価(2026-12-20)がきっかけ(文はこちらで書いたもの)。以前は反応性しか読めなかった
    feel = translate_heuristic("在浪底迴旋時壓縮，再上彈飛起來；另外也喜歡 round house cut back")
    assert feel.hold > 0.5 and feel.flow > 0.5 and feel.response > 0.8


def test_waves_and_boards_in_other_languages():
    assert "big" in detect_waves("steep overhead wave")
    assert "small" in detect_waves("knee high mush")
    assert "big" in detect_waves("過頭的大浪")
    assert board_hints("我騎中長板") == {"midlength"}  # 中長板の中の「長板」を数えない
    assert length_classes("我騎中長板") == {"mid"}
    assert "log" in board_hints("On my log, noseriding")
    assert "hplongboard" in board_hints("用 9 呎的板")


def test_fins_in_other_languages():
    assert detect_fins("my twin fin") == {"twin"}
    assert detect_fins("Single fin with side bites") == {"2+1"}
    assert detect_fins("quad setup") == {"quad"}
    assert detect_fins("用雙舵") == {"twin"}


def test_pipeline_answers_in_english():
    r = run_pipeline({"text": "Smooth carves linking rail to rail", "lang": "en",
                      "current_board": "midlength"}, offline=True)
    assert r["lang"] == "en"
    assert r["axes"][0]["label"] == "Glide"
    assert r["primary"]["name"].isascii()
    assert r["feel_summary"].isascii()
    assert r["twist"]["headline"].isascii()
    assert all(i["setup"].isascii() for i in r["twist"]["fin_ideas"])
    assert "〜" not in r["primary"]["dimensions"]["length_range"]


def test_pipeline_answers_in_chinese():
    r = run_pipeline({"text": "一直滑行，轉彎很流暢", "lang": "zh-TW"}, offline=True)
    assert r["axes"][1]["label"] == "流暢感"
    assert "，" in r["usage_note"] or "。" in r["usage_note"]
    assert not any("\u3040" <= ch <= "\u30ff" for ch in r["feel_summary"])  # かなが混ざらない


def test_errors_follow_language():
    import pytest

    with pytest.raises(ValueError, match="describe"):
        run_pipeline({"text": "", "lang": "en"}, offline=True)


def test_meta_in_each_language():
    assert meta(lang="en")["boards"][0]["name"] == "Fish"
    assert meta(lang="zh-TW")["boards"][0]["name"] == "魚板"
    assert meta()["boards"][0]["name"] == "フィッシュ"
    assert {f["name"] for f in meta(lang="en")["fins"]} >= {"Quad", "Twin keel"}


def test_every_board_is_translated():
    import json

    from surf_feel.dictionary import DATA_DIR, load_boards

    boards = load_boards()
    for lang in ("en", "zh-TW"):
        tr = json.loads((DATA_DIR / "i18n" / f"boards.{lang}.json").read_text(encoding="utf-8"))
        for b in boards.values():
            assert b.id in tr, (lang, b.id)
            for k in ("name", "character", "fin_setup", "fin_reason"):
                assert tr[b.id].get(k), (lang, b.id, k)
            for o in b.fin_options:
                assert o["key"] in tr[b.id]["fin_options"], (lang, b.id, o["key"])


def test_i18n_accuracy_guard():
    cases = [c for c in load_cases() if c.get("split") in ("en", "zh")]
    assert len(cases) == 50
    summary = evaluate(cases).summary()
    for split in ("en", "zh"):
        assert summary[split]["top1"] >= 0.85, summary
        assert summary[split]["top2"] >= 0.95, summary


def test_placeholder_examples_agree_across_languages():
    # 入力欄の例文(同じ内容の3言語)。そのまま試す人が多いので、同じ板が出ること
    from surf_feel.web import run_pipeline

    examples = {
        "ja": "頭サイズの波でハイラインをただ走ってるだけで最高だった。何もしないでトリムが決まる感じ",
        "en": "Head-high wave, I was just running a high line and it was perfect. "
              "The trim locked in without me doing anything",
        "zh-TW": "一人高的浪，只是在高線上一直滑就超棒。什麼都不用做，trim 就自己到位的感覺",
    }
    picks = {}
    for lang, text in examples.items():
        result = run_pipeline({"text": text, "lang": lang}, offline=True)
        picks[lang] = (result["primary"]["id"], result["secondary"]["id"])
        assert result["weak_signal"] is False
    assert picks["ja"] == picks["en"] == picks["zh-TW"] == ("glider", "midlength")


def test_chinese_local_lm_terms():
    """LM Studio (Qwen) で集めた台灣の言い方。評価を下げないものだけ入れた。"""
    from surf_feel.translate import translate
    cases = {
        "glide": "那道浪越滑越遠，一直乘到岸邊",
        "flow": "轉彎接得很順，一直畫弧",
        "loose": "板尾很飄，尾很活，一下就甩出去",
    }
    for axis, text in cases.items():
        feel = translate(text, offline=True)
        assert feel.dominant_axes(1) == [axis], (axis, feel)


def test_english_trick_names_in_chinese_count_once():
    # 中国語の文に英語の技名(cutback・aerial など)を混ぜても、2回数えない
    from surf_feel.translate import _keyword_scores

    for zh, en in (("今天做了一個 cutback", "today a cutback"), ("今天做了 aerial", "today an aerial"),
                   ("就是 trim", "just trim")):
        assert _keyword_scores(zh) == _keyword_scores(en), zh
    assert _keyword_scores("大きなラウンドハウスカットバック")["flow"] >= 0.6


def test_detect_lang():
    from surf_feel.i18n import detect_lang

    assert detect_lang("頭サイズでハイラインをただ走ってた") == "ja"
    assert detect_lang("在底部轉向時加速，板邊穩穩咬住") == "zh-TW"
    assert detect_lang("ran the high line forever") == "en"
    assert detect_lang("") == "ja"
    assert detect_lang("123 456") == "ja"


def test_english_text_does_not_blend_japanese_vocab():
    # 辞書の表現は日本語。英語の記述に文字n-gramで当てると意味のない一致になるので混ぜない
    from surf_feel.dictionary import load_vocab
    from surf_feel.translate import translate_heuristic

    text = "The glide off the bottom turn was unreal, I just wanted to run the high line forever"
    assert translate_heuristic(text, vocab=load_vocab()) == translate_heuristic(text)


def test_cli_speaks_the_language_of_the_text(capsys):
    from surf_feel.cli import main

    code = main(["--text", "Kept gliding down the line, the rail locked in the whole way", "--offline"])
    assert code == 0
    out = capsys.readouterr().out
    assert "Your feel" in out and "First pick" in out
    assert "「" not in out  # 日本語の語彙は引用しない


def test_cli_lang_can_be_forced(capsys):
    from surf_feel.cli import main

    code = main(["--text", "在底部轉向時加速，板邊穩穩咬住", "--offline", "--lang", "en"])
    assert code == 0
    out = capsys.readouterr().out
    assert "Your feel" in out and "第二推薦" not in out


def test_taiwan_colloquialisms_map_to_the_right_axis():
    # 台灣的口語(2026-12-31 追加)。訳語ではなく、海で使う言い方のまま軸が決まること
    from surf_feel.translate import translate_heuristic

    cases = {
        "glide": "板子很會跑，划兩下就出去，衝很遠",
        "flow": "換邊很順，轉彎接轉彎，沒有頓點",
        "hold": "板邊咬得住，貼著浪壁不會晃，穩穩的",
        "loose": "尾巴很活，甩得開，放得很鬆",
        "response": "一踩就轉，反應很快，切上去很俐落",
        "stillness": "交給浪就好，什麼都不用做，很安靜",
    }
    for axis, text in cases.items():
        assert translate_heuristic(text).dominant_axes(1) == [axis], (axis, text)
