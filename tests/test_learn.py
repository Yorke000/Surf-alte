"""フィードバック → 評価ケース化 → ボード補正 のテスト。"""

from surf_feel.dictionary import load_boards, load_vocab
from surf_feel.learn import feedback_to_cases, label_of, propose_board_feels


def _fb(verdict, primary="log", secondary="glider", actual="", text="トリムが気持ちいい", feel=None):
    return {"text": text, "verdict": verdict, "primary": primary, "secondary": secondary,
            "actual_board": actual, "feel": feel or {}, "skill": "intermediate", "weight": 65}


def test_label_of():
    assert label_of(_fb("good")) == "log"
    assert label_of(_fb("partial")) == "glider"
    assert label_of(_fb("bad")) is None
    assert label_of(_fb("bad", actual="egg")) == "egg"


def test_feedback_to_cases_skips_unknown():
    cases = feedback_to_cases([_fb("good"), _fb("bad"), _fb("bad", actual="egg")])
    assert [c["accept"] for c in cases] == [["log"], ["egg"]]
    assert all(c["split"] == "feedback" for c in cases)


def test_propose_board_feels_moves_toward_users():
    boards = load_boards(learned_path=None)
    vocab = load_vocab()
    user = {"glide": 1.0, "flow": 0.0, "hold": 0.0, "loose": 0.0, "response": 0.0, "stillness": 1.0}
    rows = [_fb("good", feel=user) for _ in range(3)]
    out = propose_board_feels(rows, boards, vocab, lr=0.5, min_samples=3)
    assert set(out) == {"log"}
    assert out["log"]["glide"] > boards["log"].feel.glide
    assert out["log"]["flow"] < boards["log"].feel.flow
    # 件数不足なら補正しない
    assert propose_board_feels(rows[:2], boards, vocab, min_samples=3) == {}


def test_accepted_includes_endorsed_suggestion():
    from surf_feel.learn import accepted_of

    # 乗っていた板と違う提案でも「しっくりきた」なら正解に含める
    assert accepted_of({"verdict": "good", "primary": "groveler", "secondary": "fish",
                        "actual_board": "performance"}) == ["performance", "groveler"]
    assert accepted_of({"verdict": "partial", "primary": "a", "secondary": "egg"}) == ["egg"]
    assert accepted_of({"verdict": "bad", "primary": "a", "secondary": "b"}) == []


def test_wave_text_wins_over_conflicting_note():
    from surf_feel.match import detect_waves_with_note

    # 本文は頭オーバー、メモ(ホームポイント)は膝 → その日の波=本文
    assert detect_waves_with_note("頭オーバーの速い波", "膝波ジャンク") == {"big"}
    # 食い違わなければ両方を使う
    assert detect_waves_with_note("たるい波", "腰〜胸のビーチ") >= {"small", "medium"}


def test_public_feedback_is_kept_apart():
    # 公開版(知らない人)の文章は、git に入るファイルへ流さない
    from surf_feel.learn import add_online_feels, feedback_to_cases, is_public

    own = {"text": "自分の文章", "verdict": "good", "primary": "fish", "secondary": "twin"}
    pub = {"text": "知らない人の文章", "verdict": "good", "primary": "egg", "secondary": "fish",
           "source": "public", "offline": False,
           "feel": {k: 0.5 for k in ("glide", "flow", "hold", "loose", "response", "stillness")}}
    assert not is_public(own) and is_public(pub)
    cases = feedback_to_cases([pub], split="public", prefix="pub")
    assert cases[0]["id"] == "pub001" and cases[0]["split"] == "public"
    cache = {}
    assert add_online_feels([pub], cache) == 0 and not cache


def test_public_feedback_paths_are_gitignored():
    from pathlib import Path

    ignore = (Path(__file__).resolve().parents[1] / ".gitignore").read_text(encoding="utf-8")
    assert "data/feedback/public/" in ignore
    assert "data/eval_cases_public.json" in ignore
