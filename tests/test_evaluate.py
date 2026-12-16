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


def test_online_cache_roundtrip_and_cached_mode(tmp_path, monkeypatch, capsys):
    """--online は翻訳を1件ずつ保存し、--cached は API なしでそれを使う。"""
    from surf_feel import evaluate as ev
    from surf_feel.models import FeelVector

    monkeypatch.setattr(ev, "ONLINE_CACHE_PATH", tmp_path / "online.json")
    calls = []

    def fake_translate(text, offline=False, vocab=None, **kw):
        calls.append(text)
        return FeelVector(glide=0.9, flow=0.5, hold=0.6, loose=0.2, response=0.2, stillness=0.8)

    monkeypatch.setattr(ev, "translate", fake_translate)
    cases = [{"text": "a"}, {"text": "b"}, {"text": "a"}]
    cache = {}
    assert ev.fill_online_cache(cases, cache) == 2
    assert calls == ["a", "b"]
    assert set(ev.load_online_cache()) == {"a", "b"}
    # 2回目は翻訳しない
    assert ev.fill_online_cache(cases, ev.load_online_cache()) == 0

    # --cached: 保存済みの文章だけで評価する(API は呼ばない)
    calls.clear()
    monkeypatch.setattr(ev, "load_cases", lambda: [
        {"text": "a", "split": "dev", "accept": ["glider"]},
        {"text": "zzz", "split": "dev", "accept": ["fish"]},
    ])
    assert ev.main(["--cached", "--json"]) == 0
    out = capsys.readouterr()
    assert calls == []
    assert "未翻訳の 1 件" in out.err


def test_cached_online_accuracy_guard():
    """保存済みの Claude 翻訳(実アプリと同じ翻訳)での精度が落ちていないこと。"""
    from surf_feel import evaluate as ev

    cache = ev.load_online_cache()
    cases = [c for c in ev.load_cases() if c["text"] in cache]
    if len(cases) < 20:
        import pytest
        pytest.skip("Claude 翻訳の保存結果がまだ少ない")
    rep = ev.evaluate(cases, offline=False, feel_cache=cache)
    s = rep.summary()
    assert s["all"]["top1"] >= 0.9
    assert s["all"]["top2"] >= 0.95
