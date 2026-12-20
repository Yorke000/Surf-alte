"""サーフ気質カード。"""

from surf_feel.axes import AXIS_KEYS
from surf_feel.models import FeelVector
from surf_feel.temperament import BLENDS, TYPES, read_temperament
from surf_feel.web import run_pipeline

LANGS = ("ja", "en", "zh-TW")


def test_every_axis_has_a_card_in_every_language():
    for axis in AXIS_KEYS:
        for lang in LANGS:
            card = TYPES[axis][lang]
            assert all(card[k] for k in ("name", "trait", "when", "try_"))
            assert BLENDS[axis][lang]


def test_strongest_axis_decides_the_type():
    card = read_temperament(FeelVector(stillness=0.9, glide=0.7, flow=0.1))
    assert card["key"] == "stillness"
    assert card["name"] == TYPES["stillness"]["ja"]["name"]
    assert card["blend_key"] == "glide" and card["blend"]


def test_distant_second_axis_adds_no_blend():
    card = read_temperament(FeelVector(response=1.0, hold=0.3))
    assert card["key"] == "response"
    assert card["blend"] == "" and card["blend_key"] is None


def test_weak_text_gets_no_card():
    assert read_temperament(FeelVector()) is None
    assert run_pipeline({"text": "たのしかった"}, offline=True)["temperament"] is None


def test_pipeline_returns_card_in_the_page_language():
    text = "ノーズに立って、何もしなくても板が進んでいった。静かだった。"
    ja = run_pipeline({"text": text}, offline=True)["temperament"]
    zh = run_pipeline({"text": text, "lang": "zh-TW"}, offline=True)["temperament"]
    assert ja and zh and ja["key"] == zh["key"]
    assert zh["name"] == TYPES[zh["key"]]["zh-TW"]["name"] != ja["name"]
