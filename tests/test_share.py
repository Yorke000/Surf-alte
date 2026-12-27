"""シェア用のボードページ・検索エンジン向けの出力・集計の呼び出しのテスト。"""

import json
import threading
import urllib.error
import urllib.request

import pytest

from surf_feel.dictionary import load_boards
from surf_feel.i18n import LANGS, guess_lang
from surf_feel.share import STATIC_DIR, encode_feel, parse_feel, render_board_page, render_index
from surf_feel.stats import Stats
from surf_feel.web import make_server

BROWSER = {"User-Agent": "Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X) Safari/604.1"}


@pytest.fixture()
def public_server(tmp_path):
    stats = Stats()  # token なし = メモリの中だけで数える
    server = make_server(port=0, offline=True, feedback_path=tmp_path / "fb.jsonl",
                         public=True, stats=stats, verification="abcDEF_123-xyz")
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{server.server_address[1]}", stats
    server.shutdown()


def _get(url, headers=None):
    req = urllib.request.Request(url, headers=headers or BROWSER)
    with urllib.request.urlopen(req) as res:
        return res.status, res.headers, res.read()


def _post(url, payload, headers=None):
    req = urllib.request.Request(url, data=json.dumps(payload).encode("utf-8"), method="POST",
                                 headers={"Content-Type": "application/json", **(headers or BROWSER)})
    try:
        with urllib.request.urlopen(req) as res:
            return res.status, json.loads(res.read())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read())


def _counts(stats):
    days = stats.pending()
    return next(iter(days.values())) if days else {}


def test_feel_roundtrip_and_bad_values():
    feel = {"glide": 0.7, "flow": 0.5, "hold": 0.3, "loose": 0.2, "response": 0.6, "stillness": 0.4}
    assert encode_feel(feel) == "70.50.30.20.60.40"
    assert parse_feel("70.50.30.20.60.40") == [0.7, 0.5, 0.3, 0.2, 0.6, 0.4]
    for bad in ("", "70.50", "70.50.30.20.60.400", "a.b.c.d.e.f", "70.50.30.20.60.-4", None):
        assert parse_feel(bad) is None


def test_guess_lang():
    assert guess_lang("", "ja-JP,ja;q=0.9,en;q=0.8") == "ja"
    assert guess_lang("en", "ja-JP") == "en"
    assert guess_lang("", "zh-TW,zh;q=0.9") == "zh-TW"
    assert guess_lang("", "fr-FR,fr;q=0.9") == "en"
    assert guess_lang("", "") == "en"


def test_every_board_has_a_preview_image_in_every_language():
    for board_id in load_boards():
        for lang in LANGS:
            assert (STATIC_DIR / "og" / f"{board_id}.{lang}.png").exists(), (board_id, lang)


def test_board_page_in_each_language():
    boards = load_boards()
    # シェアされた結果のページは、気質を見に来てもらう誘い文句になる
    for lang, word in (("ja", "自分のサーフ気質も見てみる"), ("en", "Find your own surf temperament"),
                       ("zh-TW", "看看你的衝浪氣質")):
        html = render_board_page(boards["midlength"], boards, lang, "https://s.example.com",
                                 [0.7, 0.5, 0.3, 0.2, 0.6, 0.4])
        assert word in html
        assert f'content="https://s.example.com/og/midlength.{lang}.png"' in html
        assert "width:70%" in html
        assert "ref=share" in html
        assert "{{" not in html
    guide = render_board_page(boards["log"], boards, "ja", "")
    assert "ボードガイド" in guide and "ref=board" in guide


def test_index_head_follows_language():
    ja = render_index("https://s.example.com", "ja")
    assert '<html lang="ja">' in ja and "フィールからボードを選ぶ</title>" in ja
    assert 'rel="canonical" href="https://s.example.com/?lang=ja"' in ja
    assert 'hreflang="zh-TW"' in ja
    plain = render_index("https://s.example.com")
    assert 'rel="canonical" href="https://s.example.com/"' in plain
    assert "{{" not in plain.split("<style>")[0]
    assert "google-site-verification" not in plain
    assert 'content="abc_DEF-1234567"' in render_index("", "", "abc_DEF-1234567")
    assert "google-site-verification" not in render_index("", "", 'x"><script>alert(1)</script>')


def test_share_page_routes(public_server):
    url, _ = public_server
    status, headers, body = _get(f"{url}/b/midlength?lang=en&f=70.50.30.20.60.40&ref=s-x")
    html = body.decode("utf-8")
    assert status == 200 and "My board: Midlength" in html and "My surf temperament:" in html
    status, headers, body = _get(f"{url}/og/midlength.en.png")
    assert headers["Content-Type"] == "image/png" and body[:4] == b"\x89PNG"
    status, headers, body = _get(f"{url}/og/nosuchboard.en.png")  # なければ共通の画像
    assert status == 200 and body[:4] == b"\x89PNG"
    with pytest.raises(urllib.error.HTTPError) as err:
        _get(f"{url}/b/nosuchboard")
    assert err.value.code == 404
    with pytest.raises(urllib.error.HTTPError):
        _get(f"{url}/b/../../etc/passwd")


def test_robots_sitemap_healthz_and_head(public_server):
    url, stats = public_server
    assert b"Sitemap: " in _get(f"{url}/robots.txt")[2]
    sitemap = _get(f"{url}/sitemap.xml")[2].decode("utf-8")
    assert sitemap.count("<url>") == 4 + (len(load_boards()) + 1) * len(LANGS)  # 板 + 気質ページ
    assert "/b/log?lang=zh-TW" in sitemap
    import re

    assert re.fullmatch(rb"ok up=\d+s\n", _get(f"{url}/healthz")[2])
    req = urllib.request.Request(f"{url}/", method="HEAD", headers=BROWSER)
    with urllib.request.urlopen(req) as res:
        assert res.status == 200 and res.read() == b""
    assert "google-site-verification" in _get(f"{url}/")[2].decode("utf-8")
    assert "healthz" not in json.dumps(_counts(stats))


def test_views_are_counted_by_source(public_server):
    url, stats = public_server
    _get(f"{url}/?lang=ja&ref=x")
    _get(f"{url}/", {**BROWSER, "Accept-Language": "en-US,en;q=0.9", "Referer": "https://www.reddit.com/r/surfing/"})
    _get(f"{url}/", {**BROWSER, "Accept-Language": "zh-TW"})
    _get(f"{url}/", {"User-Agent": "curl/8.5.0"})
    _get(f"{url}/b/log?lang=ja&f=70.50.30.20.60.40&ref=s-line")
    _get(f"{url}/b/log?lang=ja")
    c = _counts(stats)
    assert c["view"] == 3 and c["bot.view"] == 1
    assert c["view.lang.ja"] == 1 and c["view.lang.en"] == 1 and c["view.lang.zh-TW"] == 1
    assert c["view.ref.x"] == 1 and c["view.from.reddit.com"] == 1 and c["view.direct"] == 1
    assert c["shareview"] == 1 and c["shareview.ref.s-line"] == 1 and c["shareview.board.log"] == 1
    assert c["boardview"] == 1
    assert c["visitor"] == 1  # 同じ接続元は1人


def test_utm_source_counts_as_ref(public_server):
    url, stats = public_server
    _get(f"{url}/?utm_source=threads")
    _get(f"{url}/?ref=th-ja&utm_source=threads")
    _get(f"{url}/?utm_source=%3Cscript%3E")
    c = _counts(stats)
    assert c["view.ref.threads"] == 1 and c["view.ref.th-ja"] == 1 and c["view.direct"] == 1


def test_actions_are_counted(public_server, monkeypatch):
    url, stats = public_server
    text = "ハイラインをただ走ってるだけで最高だった。トリムが決まる感じ"
    status, result = _post(f"{url}/api/propose", {"text": text, "lang": "ja", "ref": "x"})
    assert status == 200
    assert result["share_path"].startswith(f"/b/{result['primary']['id']}?lang=ja&f=")
    assert text not in result["share_path"]
    assert _post(f"{url}/api/event", {"name": "share", "channel": "line"})[0] == 200
    assert _post(f"{url}/api/event", {"name": "share", "channel": "evil"})[0] == 400
    assert _post(f"{url}/api/event", {"name": "other", "channel": "x"})[0] == 400
    status, _ = _post(f"{url}/api/feedback", {
        "text": text, "primary": result["primary"]["id"], "secondary": result["secondary"]["id"],
        "verdict": "good", "ref": "x"})
    assert status == 200
    _post(f"{url}/api/propose", {"text": text}, {"User-Agent": "curl/8.5.0"})
    c = _counts(stats)
    assert c["propose"] == 1 and c["propose.ref.x"] == 1 and c["propose.lang.ja"] == 1
    assert c[f"propose.board.{result['primary']['id']}"] == 1
    assert c["share.line"] == 1 and "share" not in c
    assert c["feedback"] == 1 and c["feedback.good"] == 1 and c["feedback.ref.x"] == 1
    assert c["bot.propose"] == 1
    assert text not in json.dumps(c, ensure_ascii=False)
