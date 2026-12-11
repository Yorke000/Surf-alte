"""評価ハーネスのテスト兼、提案精度の回帰ガード。"""

from surf_feel.evaluate import EVAL_PATH, evaluate, load_cases, tune


def _base_cases():
    return load_cases([EVAL_PATH])


def test_eval_cases_reference_known_boards():
    from surf_feel.dictionary import load_boards

    boards = load_boards()
    for c in _base_cases():
        assert c["split"] in {"dev", "test"}
        assert set(c["accept"]) <= set(boards), c["id"]


def test_offline_accuracy_does_not_regress():
    """オフライン翻訳での精度が下がったら落ちる。改善したら閾値を上げてよい。"""
    report = evaluate(_base_cases())
    s = report.summary()
    assert s["dev"]["top1"] >= 0.9
    assert s["test"]["top1"] >= 0.85
    assert s["all"]["top2"] >= 0.95


def test_tune_returns_params_on_small_grid():
    grid = {"board_weight": [0.6], "center": [0.0, 0.3], "wave_weight": [0.6],
            "hint_bonus": [0.08], "class_penalty": [0.6]}
    params, dev, test = tune(_base_cases(), grid=grid)
    assert set(params) == set(grid)
    assert dev.results and test.results
