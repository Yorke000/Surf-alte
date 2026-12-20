"""Webフォーム(API)のテスト。実サーバーを立てて叩く。"""

import json
import threading
import urllib.request
import urllib.error

import pytest

from surf_feel.web import load_examples, make_server, run_pipeline


@pytest.fixture(scope="module")
def feedback_file(tmp_path_factory):
    return tmp_path_factory.mktemp("fb") / "feedback.jsonl"


@pytest.fixture(scope="module")
def server_url(feedback_file):
    # port=0 で空きポートを取る。フィードバックは一時ファイルへ
    server = make_server(port=0, offline=True, feedback_path=feedback_file)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{port}"
    server.shutdown()


def _post(url: str, payload: dict) -> tuple[int, dict]:
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req) as res:
            return res.status, json.loads(res.read())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read())


def test_index_served(server_url):
    with urllib.request.urlopen(f"{server_url}/") as res:
        assert res.status == 200
        body = res.read().decode("utf-8")
        assert "surf-feel" in body
        assert "気持ちよかった瞬間" in body


def test_index_served_with_query(server_url):
    # SNS で共有すると ?fbclid=... などが付く。それでもページを返す
    with urllib.request.urlopen(f"{server_url}/?fbclid=abc") as res:
        assert res.status == 200
        assert "surf-feel" in res.read().decode("utf-8")


def test_link_preview_image_and_absolute_url(server_url):
    # X や Threads に貼ったときのプレビュー: 画像を返し、HTML には絶対URLを入れる
    with urllib.request.urlopen(f"{server_url}/og.png") as res:
        assert res.status == 200
        assert res.headers["Content-Type"] == "image/png"
        assert res.read()[:8] == b"\x89PNG\r\n\x1a\n"
    req = urllib.request.Request(f"{server_url}/", headers={
        "X-Forwarded-Proto": "https", "X-Forwarded-Host": "surf-feel.example.com"})
    with urllib.request.urlopen(req) as res:
        body = res.read().decode("utf-8")
    assert 'content="https://surf-feel.example.com/og.png"' in body
    assert "{{ORIGIN}}" not in body


def test_origin_ignores_malformed_host(server_url):
    req = urllib.request.Request(f"{server_url}/", headers={"X-Forwarded-Host": 'x"><script>'})
    with urllib.request.urlopen(req) as res:
        body = res.read().decode("utf-8")
    assert "<script>" not in body.split("<style>")[0]
    assert 'content="/og.png"' in body


def test_propose_endpoint(server_url):
    status, data = _post(f"{server_url}/api/propose", {
        "text": "頭サイズのハイラインをただ走ってるだけで最高だった",
        "weight": 68,
        "skill": "intermediate",
        "freq": "weekly",
    })
    assert status == 200
    assert len(data["axes"]) == 6
    assert data["primary"]["name"]
    assert data["primary"]["dimensions"]["volume_min_l"] > 0
    assert data["secondary"]["name"] != data["primary"]["name"]
    assert data["offline"] is True


def test_propose_flags_weak_signal(server_url):
    code, data = _post(f"{server_url}/api/propose", {"text": "楽しかった"})
    assert code == 200
    assert data["weak_signal"] is True


def test_propose_empty_text_returns_400(server_url):
    status, data = _post(f"{server_url}/api/propose", {"text": ""})
    assert status == 400
    assert "error" in data


def test_unknown_path_404(server_url):
    status, data = _post(f"{server_url}/api/nope", {})
    assert status == 404


def test_feedback_roundtrip(server_url, feedback_file):
    status, data = _post(f"{server_url}/api/propose", {"text": "ノーズの先まで歩いてハングファイブ"})
    assert status == 200
    assert data["primary"]["id"] and data["boards"]
    status, res = _post(f"{server_url}/api/feedback", {
        "text": "ノーズの先まで歩いてハングファイブ",
        "feel": data["feel"],
        "primary": data["primary"]["id"],
        "secondary": data["secondary"]["id"],
        "verdict": "bad",
        "actual_board": "log",
        "comment": "テスト",
    })
    assert status == 200 and res["ok"]
    rows = [json.loads(l) for l in feedback_file.read_text(encoding="utf-8").splitlines()]
    assert rows[-1]["actual_board"] == "log"
    assert rows[-1]["verdict"] == "bad"


def test_feedback_rejects_bad_verdict(server_url):
    status, data = _post(f"{server_url}/api/feedback", {
        "text": "x", "primary": "log", "secondary": "glider", "verdict": "meh",
    })
    assert status == 400


def test_meta_endpoint(server_url):
    with urllib.request.urlopen(f"{server_url}/api/meta") as res:
        data = json.loads(res.read())
    assert any(b["id"] == "midlength" for b in data["boards"])
    assert any(f["id"] == "2+1" for f in data["fins"])


def test_propose_with_current_board_returns_twist(server_url):
    status, data = _post(f"{server_url}/api/propose", {
        "text": "肩くらいの波でハイラインをキープしながら浮遊感を味わえた",
        "current_board": "midlength",
        "current_fin": "2+1",
    })
    assert status == 200
    t = data["twist"]
    assert t["base"]["id"] == "midlength"
    assert t["fin_ideas"]


def test_propose_rejects_unknown_fin(server_url):
    status, data = _post(f"{server_url}/api/propose", {"text": "気持ちよかった", "current_fin": "x"})
    assert status == 400


def test_lan_address_is_ip_or_none():
    from surf_feel.web import lan_address

    ip = lan_address()
    assert ip is None or ip.count(".") == 3


def test_port_in_use_message(server_url, capsys):
    from surf_feel.web import main

    port = int(server_url.rsplit(":", 1)[1])
    assert main(["--offline", "--port", str(port)]) == 1
    assert "すでに使われています" in capsys.readouterr().err


def test_example_text_does_not_count_as_your_board():
    # 例文「ノーズ」(ロングボードでノーズ…)をそのまま送った人は、ログを持っているとは限らない
    nose = next(e for e in load_examples() if e["key"] == "nose")["ja"]["text"]
    own = run_pipeline({"text": nose, "lang": "ja"}, offline=True)
    assert own["twist"]["mode"] == "same" and own["twist"]["discoveries"]
    example = run_pipeline({"text": nose, "lang": "ja", "example": "nose"}, offline=True)
    assert example["twist"]["mode"] == "none" and not example["twist"]["discoveries"]
    # 板を自分で選んでいれば、例文でも発見を出す
    chosen = run_pipeline({"text": nose, "lang": "ja", "example": "nose", "current_board": "log"},
                          offline=True)
    assert chosen["twist"]["mode"] == "same"
