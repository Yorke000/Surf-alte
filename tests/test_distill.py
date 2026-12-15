"""蒸留パイプラインの機構テスト(API呼び出しなし)。"""

import importlib.util
import json
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]


def _load(name: str):
    spec = importlib.util.spec_from_file_location(name, REPO / "distill" / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


prompts = _load("prompts")
distill = _load("distill")


def test_chunk_text_overlap():
    text = "a" * 15000
    chunks = distill.chunk_text(text, size=6000, overlap=400)
    assert len(chunks) == 3
    assert all(len(c) <= 6000 for c in chunks)
    # オーバーラップ分だけ前チャンクの末尾と次チャンクの先頭が重なる
    assert chunks[0][-400:] == chunks[1][:400]


def test_srt_to_text_strips_noise(tmp_path):
    fetch = _load("fetch_subtitles")
    srt = tmp_path / "x.srt"
    srt.write_text(
        "1\n00:00:01,000 --> 00:00:03,000\nhello <b>world</b>\n\n"
        "2\n00:00:03,000 --> 00:00:05,000\nhello world\n\n"
        "3\n00:00:05,000 --> 00:00:07,000\nnext line\n",
        encoding="utf-8",
    )
    text = fetch.srt_to_text(srt)
    assert text == "hello world\nnext line"  # タグ除去+連続重複の排除


def test_merge_into_dictionary_dedupes(tmp_path, monkeypatch):
    from surf_feel.models import FeelVector, VocabEntry

    path = tmp_path / "vocab_distilled.json"
    monkeypatch.setattr(distill, "DISTILLED_PATH", path)

    e1 = VocabEntry(expression="テスト表現", feel_axes=FeelVector(glide=0.5), board_traits=["fish"])
    distill.merge_into_dictionary([e1])
    # 同じ表現は上書き(後勝ち)、別表現は追加
    e2 = VocabEntry(expression="テスト表現", feel_axes=FeelVector(glide=0.9), board_traits=["twin"])
    e3 = VocabEntry(expression="別の表現", feel_axes=FeelVector(hold=0.7), board_traits=["midlength"])
    distill.merge_into_dictionary([e2, e3])

    data = json.loads(path.read_text(encoding="utf-8"))
    assert len(data["entries"]) == 2
    by_expr = {e["expression"]: e for e in data["entries"]}
    assert by_expr["テスト表現"]["feel_axes"]["glide"] == 0.9


def test_extract_schema_matches_vocab_entry():
    """抽出スキーマ = VocabEntry のフィールド + board_ids(取り込み時に board_traits へ合流)。"""
    props = prompts.EXTRACT_SCHEMA["properties"]["entries"]["items"]["properties"]
    assert set(props) == {"expression", "feel_axes", "board_ids", "board_traits", "source"}
    axes = props["feel_axes"]["properties"]
    assert set(axes) == {"glide", "flow", "hold", "loose", "response", "stillness"}


def test_subs_to_text_handles_youtube_vtt(tmp_path):
    import importlib.util
    from pathlib import Path

    spec = importlib.util.spec_from_file_location(
        "fetch_subtitles", Path(__file__).resolve().parents[1] / "distill" / "fetch_subtitles.py"
    )
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    vtt = tmp_path / "abc.en.vtt"
    vtt.write_text(
        "WEBVTT\nKind: captions\nLanguage: en\n\n"
        "00:00:00.000 --> 00:00:02.000 align:start position:0%\n"
        "this<00:00:00.500><c> board</c><00:00:01.000><c> glides</c>\n\n"
        "00:00:02.000 --> 00:00:04.000 align:start position:0%\n"
        "this board glides\nthrough flat sections\n",
        encoding="utf-8",
    )
    mod.RAW_DIR = tmp_path
    assert mod.convert_all() == 1
    assert (tmp_path / "abc.txt").read_text(encoding="utf-8") == "this board glides\nthrough flat sections"


def test_to_entry_requires_board_id():
    import sys
    from pathlib import Path

    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "distill"))
    import distill

    axes = {"glide": 0.5, "flow": 0.5, "hold": 0.5, "loose": 0.5, "response": 0.5, "stillness": 0.5}
    ok = distill.to_entry({"expression": "x", "feel_axes": dict(axes), "board_ids": ["twin", "nope"],
                           "board_traits": ["ツインフィン"], "source": ""}, "c1")
    assert ok and ok.board_traits == ["twin", "ツインフィン"]
    assert distill.to_entry({"expression": "y", "feel_axes": dict(axes), "board_ids": [],
                             "board_traits": ["ツインフィン"], "source": ""}, "c1") is None


def test_extract_schema_board_ids_match_catalog():
    import sys
    from pathlib import Path

    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "distill"))
    from prompts import BOARD_IDS

    from surf_feel.dictionary import load_boards

    assert set(BOARD_IDS) == set(load_boards())


fetch = _load("fetch_subtitles")


def test_sources_file_parses():
    sources = fetch.parse_sources(REPO / "distill" / "sources.txt")
    assert sources
    assert any(lang == "ja" for lang, _, _ in sources)
    for lang, limit, q in sources:
        assert lang and limit > 0 and q


def test_to_target():
    assert fetch.to_target("twin fin vs thruster", 5) == "ytsearch5:twin fin vs thruster"
    url = "https://www.youtube.com/@x/videos"
    assert fetch.to_target(url, 5) == url


def test_approx_tokens_japanese_is_heavier():
    assert distill.approx_tokens("a" * 400) == 100
    assert distill.approx_tokens("あ" * 400) == 400
