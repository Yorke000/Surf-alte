"""入力欄の下の「例から選ぶ」ボタン(data/examples.json)。"""

import json

import pytest

from surf_feel.i18n import LANGS
from surf_feel.learn import feedback_to_cases
from surf_feel.web import example_key, load_examples, meta, run_pipeline, save_feedback

from test_share import _counts, _post, public_server  # noqa: F401  (fixture)

EXAMPLES = load_examples()


def test_every_example_has_every_language():
    assert len(EXAMPLES) >= 4
    assert len({e["key"] for e in EXAMPLES}) == len(EXAMPLES)
    for e in EXAMPLES:
        for lang in LANGS:
            assert e[lang]["label"] and e[lang]["text"], (e["key"], lang)
            assert len(e[lang]["label"]) <= 24


@pytest.mark.parametrize("example", EXAMPLES, ids=lambda e: e["key"])
@pytest.mark.parametrize("lang", LANGS)
def test_example_gives_its_board_in_every_language(example, lang):
    # 例文を押してそのまま送っても、言語によって違う板が出たり「手がかり不足」にならない
    result = run_pipeline({"text": example[lang]["text"], "lang": lang}, offline=True)
    assert result["primary"]["id"] == example["target"]
    assert result["weak_signal"] is False


def test_examples_point_to_different_boards():
    assert len({e["target"] for e in EXAMPLES}) == len(EXAMPLES)


def test_meta_sends_examples_in_the_language():
    for lang in LANGS:
        got = meta(lang=lang)["examples"]
        assert [x["key"] for x in got] == [e["key"] for e in EXAMPLES]
        assert got[0]["text"] == EXAMPLES[0][lang]["text"]


def test_example_key_only_accepts_known_keys():
    assert example_key(EXAMPLES[0]["key"]) == EXAMPLES[0]["key"]
    assert example_key("evil") == "" and example_key(None) == ""


def test_example_taps_and_proposals_are_counted(public_server):  # noqa: F811
    url, stats = public_server
    key = EXAMPLES[0]["key"]
    assert _post(f"{url}/api/event", {"name": "example", "channel": key})[0] == 200
    assert _post(f"{url}/api/event", {"name": "example", "channel": "evil"})[0] == 400
    text = EXAMPLES[0]["ja"]["text"]
    assert _post(f"{url}/api/propose", {"text": text, "lang": "ja", "example": key})[0] == 200
    assert _post(f"{url}/api/propose", {"text": "ノーズに歩いてハングファイブ", "lang": "ja"})[0] == 200
    c = _counts(stats)
    assert c[f"example.{key}"] == 1
    assert c[f"propose.example.{key}"] == 1 and c["propose.own"] == 1
    assert c["propose"] == 2


def test_feedback_remembers_example_and_learning_skips_it(tmp_path):
    path = tmp_path / "fb.jsonl"
    base = {"text": "x", "primary": "log", "secondary": "glider", "verdict": "good"}
    save_feedback({**base, "example": EXAMPLES[0]["key"]}, path)
    save_feedback({**base, "example": "evil"}, path)
    rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
    assert rows[0]["example"] == EXAMPLES[0]["key"] and "example" not in rows[1]
    # 例文そのままの評価は、本人の言葉ではないので評価セットに入れない
    assert len(feedback_to_cases(rows)) == 1
