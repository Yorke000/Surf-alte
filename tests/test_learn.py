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
