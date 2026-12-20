"""公開版(--public)のテスト。GitHub には実際には書き込まない。"""

import base64
import json
import threading
import urllib.error
import urllib.request

import pytest

from surf_feel import public
from surf_feel.public import GitHubFeedbackStore, RateLimiter, client_key
from surf_feel.web import make_server


class FakeStore(GitHubFeedbackStore):
    def __init__(self):
        super().__init__(token="t", repo="o/r")
        self.saved = []

    def save(self, record):
        self.saved.append(record)
        return "data/feedback/public/x.json"


@pytest.fixture()
def public_server():
    store = FakeStore()
    server = make_server(port=0, offline=True, public=True, store=store)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{server.server_address[1]}", store
    server.shutdown()


def _post(url, payload):
    req = urllib.request.Request(url, data=json.dumps(payload).encode(), method="POST",
                                 headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req) as res:
            return res.status, json.loads(res.read())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read())


def test_meta_says_public(public_server):
    url, _ = public_server
    with urllib.request.urlopen(f"{url}/api/meta") as res:
        assert json.loads(res.read())["public"] is True


def test_feedback_goes_to_store_not_disk(public_server):
    url, store = public_server
    status, data = _post(f"{url}/api/propose", {"text": "ハイラインで浮遊感"})
    assert status == 200
    status, _ = _post(f"{url}/api/feedback", {
        "text": "ハイラインで浮遊感", "verdict": "good",
        "primary": data["primary"]["id"], "secondary": data["secondary"]["id"],
        "feel": {"glide": 0.9, "junk": "x"}, "skill": "<script>", "comment": "c" * 2000,
    })
    assert status == 200
    rec = store.saved[-1]
    assert rec["source"] == "public"
    assert rec["feel"] == {"glide": 0.9}       # 軸以外は捨てる
    assert rec["skill"] == "intermediate"      # 不正値は既定値に
    assert len(rec["comment"]) == 500          # 長すぎる文は切る


def test_rate_limited(public_server):
    url, _ = public_server
    codes = [_post(f"{url}/api/propose", {"text": "波"})[0] for _ in range(31)]
    assert codes[:30] == [200] * 30
    assert codes[30] == 429


def test_too_long_text_rejected(public_server):
    url, _ = public_server
    status, _ = _post(f"{url}/api/propose", {"text": "あ" * 2001})
    assert status == 400


def test_rate_limiter_window():
    rl = RateLimiter(2, 10)
    assert rl.allow("a", 0) and rl.allow("a", 1)
    assert not rl.allow("a", 2)
    assert rl.allow("b", 2)
    assert rl.allow("a", 12)


def test_client_key_prefers_forwarded():
    assert client_key({"X-Forwarded-For": "1.2.3.4, 10.0.0.1"}, "9.9.9.9") == "1.2.3.4"
    assert client_key({}, "9.9.9.9") == "9.9.9.9"


def test_github_store_request(monkeypatch):
    sent = {}

    class Res:
        status = 201
        def __enter__(self): return self
        def __exit__(self, *a): return False

    def fake_urlopen(req, timeout=0):
        sent["url"] = req.full_url
        sent["method"] = req.get_method()
        sent["auth"] = req.get_header("Authorization")
        sent["body"] = json.loads(req.data)
        return Res()

    monkeypatch.setattr(public.urllib.request, "urlopen", fake_urlopen)
    store = GitHubFeedbackStore(token="tok", repo="o/r", branch="feedback")
    path = store.save({"text": "波", "verdict": "good"})
    assert sent["method"] == "PUT"
    assert sent["url"].startswith("https://api.github.com/repos/o/r/contents/data/feedback/public/")
    assert sent["url"].endswith(path.rsplit("/", 1)[1])
    assert sent["auth"] == "Bearer tok"
    assert sent["body"]["branch"] == "feedback"
    assert json.loads(base64.b64decode(sent["body"]["content"]))["text"] == "波"


def test_smoke_feedback_kept_apart():
    store = GitHubFeedbackStore(token="tok", repo="o/r")
    assert store.path_for({"comment": "smoke test (automated)"}).startswith("data/feedback/smoke/")
    assert store.path_for({"comment": "テスト的に使ってみた"}).startswith("data/feedback/public/")
    assert store.path_for({}).startswith("data/feedback/public/")


def test_store_requires_settings():
    with pytest.raises(ValueError):
        GitHubFeedbackStore(token="", repo="o/r")


def test_learn_reads_public_feedback(tmp_path):
    from surf_feel.learn import load_feedback

    jl = tmp_path / "feedback.jsonl"
    jl.write_text(json.dumps({"ts": "2026-01-02", "text": "b"}) + "\n", encoding="utf-8")
    pub = tmp_path / "public"
    pub.mkdir()
    (pub / "1.json").write_text(json.dumps({"ts": "2026-01-01", "text": "a"}), encoding="utf-8")
    assert [r["text"] for r in load_feedback(jl, pub)] == ["a", "b"]
