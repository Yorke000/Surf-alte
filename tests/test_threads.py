"""Threads の自動投稿(tools/threads)。API は叩かず、差し替えた関数で確かめる。"""

import importlib.util
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


def _load(name: str, filename: str):
    spec = importlib.util.spec_from_file_location(name, ROOT / "tools" / "threads" / filename)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


post = _load("threads_post", "post.py")


def _ago(**kw) -> str:
    return (datetime.now(timezone.utc) - timedelta(**kw)).isoformat()


def _queue(tmp_path: Path, *texts: str) -> Path:
    path = tmp_path / "queue.json"
    path.write_text(json.dumps({
        "posts": [{"id": f"p{i+1:03d}", "text": t, "status": "pending", "at": _ago(minutes=30 - i)} for i, t in enumerate(texts)]
    }, ensure_ascii=False), encoding="utf-8")
    return path


def test_validate_limits():
    assert post.validate({"text": "あ" * 500}) == []
    assert any("500" in e for e in post.validate({"text": "あ" * 501}))
    assert post.validate({"text": "  "}) != []
    many_links = " ".join(f"https://example.com/{i}" for i in range(6))
    assert any("リンク" in e for e in post.validate({"text": many_links}))


def test_emoji_counts_as_utf8_bytes():
    # Threads は絵文字を UTF-8 のバイト数で数える
    assert post._effective_len("🌊") == 4
    assert post._effective_len("あ") == 1


def test_token_is_scrubbed_from_errors():
    assert "SECRET" not in post._scrub("HTTP 400: access_token=SECRET&x=1")


def test_dry_run_does_not_touch_the_api(tmp_path, monkeypatch):
    calls = []
    monkeypatch.setattr(post, "_fetch_json", lambda *a, **k: calls.append(a) or {})
    monkeypatch.setenv("THREADS_USER_ID", "1")
    monkeypatch.setenv("THREADS_ACCESS_TOKEN", "t")
    queue = _queue(tmp_path, "海の話")

    assert post.main(["--dry-run", "--queue", str(queue)]) == 0
    assert calls == []
    assert json.loads(queue.read_text(encoding="utf-8"))["posts"][0]["id"] == "p001"


def test_posts_in_two_steps_then_moves_to_log(tmp_path, monkeypatch):
    seen = []

    def fake(method, url, params=None):
        seen.append(url)
        if url.endswith("/threads_publishing_limit?fields=quota_usage%2Cconfig&access_token=t"):
            return {"data": [{"quota_usage": 3, "config": {"quota_total": 250}}]}
        if method == "GET" and "/threads?" in url:
            return {"data": []}
        if url.endswith("/threads"):
            assert params["media_type"] == "TEXT"
            return {"id": "container-1"}
        if url.endswith("/threads_publish"):
            assert params["creation_id"] == "container-1"
            return {"id": "thread-1"}
        raise AssertionError(url)

    monkeypatch.setattr(post, "_fetch_json", fake)
    monkeypatch.setattr(post, "LOG_PATH", tmp_path / "log.jsonl")
    monkeypatch.setenv("THREADS_USER_ID", "1")
    monkeypatch.setenv("THREADS_ACCESS_TOKEN", "t")
    queue = _queue(tmp_path, "1本目", "2本目")

    assert post.main(["--queue", str(queue)]) == 0

    # 1本だけ出て、queue には2本目が残る
    left = json.loads(queue.read_text(encoding="utf-8"))["posts"]
    assert [p["id"] for p in left] == ["p002"]
    log = [json.loads(line) for line in (tmp_path / "log.jsonl").read_text(encoding="utf-8").splitlines()]
    assert len(log) == 1 and log[0]["status"] == "posted" and log[0]["thread_id"] == "thread-1"
    # 枠の確認 → 最近の投稿の確認 → コンテナ → 公開 の順で呼ぶ
    assert seen[0].find("threads_publishing_limit") > 0
    assert "/threads?" in seen[1]
    assert seen[2].endswith("/threads") and seen[3].endswith("/threads_publish")


def test_nothing_pending_does_nothing(tmp_path, monkeypatch, capsys):
    calls = []
    monkeypatch.setattr(post, "_fetch_json", lambda *a, **k: calls.append(a) or {})
    queue = _queue(tmp_path)
    assert post.main(["--queue", str(queue)]) == 0
    assert calls == []
    assert "投稿待ちはありません" in capsys.readouterr().out


def test_invalid_text_is_not_posted(tmp_path, monkeypatch):
    calls = []
    monkeypatch.setattr(post, "_fetch_json", lambda *a, **k: calls.append(a) or {})
    monkeypatch.setattr(post, "LOG_PATH", tmp_path / "log.jsonl")
    monkeypatch.setenv("THREADS_USER_ID", "1")
    monkeypatch.setenv("THREADS_ACCESS_TOKEN", "t")
    queue = _queue(tmp_path, "あ" * 501)

    assert post.main(["--queue", str(queue)]) == 1
    assert calls == []
    assert json.loads(queue.read_text(encoding="utf-8"))["posts"][0]["id"] == "p001"
    log = (tmp_path / "log.jsonl").read_text(encoding="utf-8")
    assert "error" in log


def test_missing_secrets_is_a_config_error_not_a_post_attempt(tmp_path, monkeypatch):
    calls = []
    monkeypatch.setattr(post, "_fetch_json", lambda *a, **k: calls.append(a) or {})
    monkeypatch.setattr(post, "LOG_PATH", tmp_path / "log.jsonl")
    monkeypatch.delenv("THREADS_USER_ID", raising=False)
    monkeypatch.delenv("THREADS_ACCESS_TOKEN", raising=False)
    queue = _queue(tmp_path, "海の話")

    assert post.main(["--queue", str(queue)]) == 2
    assert calls == []
    assert not (tmp_path / "log.jsonl").exists()


def test_add_checks_the_text_before_stacking(tmp_path, capsys):
    queue = _queue(tmp_path)
    assert post.main(["--add", "海の話", "--queue", str(queue)]) == 0
    assert post.main(["--add", "あ" * 501, "--queue", str(queue)]) == 2
    posts = json.loads(queue.read_text(encoding="utf-8"))["posts"]
    assert [p["text"] for p in posts] == ["海の話"]


class FakeThreads:
    """Threads 側の動きをまねる。同じコンテナは何度公開しても投稿は1本。"""

    def __init__(self):
        self.containers, self.live, self.status = {}, {}, {}
        self.drop_publish = 0      # 公開は済むのに応答が切れる回数
        self.fail_list = False
        self.urls = []

    def __call__(self, method, url, params=None):
        self.urls.append(url)
        if "/me?" in url:
            return {"id": "777", "username": "surffeel.app"}
        if "threads_publishing_limit" in url:
            return {"data": [{"quota_usage": 0}]}
        if method == "GET" and "/threads?" in url:
            if self.fail_list:
                raise post.ThreadsError("接続できません")
            return {"data": [{"id": f"t-{c}", "text": p["text"]} for c, p in self.live.items()]}
        if method == "GET":
            cid = url.split("?")[0].rsplit("/", 1)[1]
            return {"status": self.status.get(cid, "PUBLISHED" if cid in self.live else "FINISHED")}
        if url.endswith("/threads"):
            cid = f"c{len(self.containers) + 1}"
            self.containers[cid] = params
            return {"id": cid}
        cid = params["creation_id"]
        self.live[cid] = self.containers.get(cid, {"text": "前の回の文面"})
        if self.drop_publish:
            self.drop_publish -= 1
            raise post.ThreadsError("応答が途中で切れました")
        return {"id": f"t-{cid}"}


def _fake(tmp_path, monkeypatch):
    fake = FakeThreads()
    monkeypatch.setattr(post, "_fetch_json", fake)
    monkeypatch.setattr(post.time, "sleep", lambda s: None)
    monkeypatch.setattr(post, "LOG_PATH", tmp_path / "log.jsonl")
    monkeypatch.setenv("THREADS_USER_ID", "1")
    monkeypatch.setenv("THREADS_ACCESS_TOKEN", "t")
    return fake


def _posts(queue):
    return json.loads(queue.read_text(encoding="utf-8"))["posts"]


def test_lost_reply_after_publish_does_not_post_twice(tmp_path, monkeypatch):
    fake = _fake(tmp_path, monkeypatch)
    fake.drop_publish = 1
    queue = _queue(tmp_path, "海の話")
    assert post.main(["--queue", str(queue)]) == 0
    assert list(fake.live) == ["c1"] and _posts(queue) == []


def test_next_run_does_not_repost_when_every_reply_was_lost(tmp_path, monkeypatch):
    fake = _fake(tmp_path, monkeypatch)
    fake.drop_publish = 99
    queue = _queue(tmp_path, "海の話")
    assert post.main(["--queue", str(queue)]) == 1
    assert _posts(queue)[0]["container_id"] == "c1"
    fake.drop_publish = 0
    assert post.main(["--queue", str(queue)]) == 0
    assert list(fake.containers) == ["c1"] and len(fake.live) == 1 and _posts(queue) == []


def test_lost_queue_commit_does_not_repost(tmp_path, monkeypatch):
    # 投稿はできたが、queue を戻すコミットに失敗した場合
    fake = _fake(tmp_path, monkeypatch)
    queue = _queue(tmp_path, "1行目\n\n2行目")
    before = queue.read_text(encoding="utf-8")
    assert post.main(["--queue", str(queue)]) == 0
    queue.write_text(before, encoding="utf-8")
    assert post.main(["--queue", str(queue)]) == 0
    assert len(fake.live) == 1 and _posts(queue) == []


def test_resumes_container_but_recreates_expired_one(tmp_path, monkeypatch):
    for status, used in (("FINISHED", "old"), ("EXPIRED", "c1")):
        fake = _fake(tmp_path, monkeypatch)
        fake.status["old"] = status
        queue = _queue(tmp_path, "海の話")
        data = json.loads(queue.read_text(encoding="utf-8"))
        data["posts"][0]["container_id"] = "old"
        queue.write_text(json.dumps(data), encoding="utf-8")
        assert post.main(["--queue", str(queue)]) == 0
        assert list(fake.live) == [used]


def test_does_not_post_when_recent_posts_cannot_be_read(tmp_path, monkeypatch):
    fake = _fake(tmp_path, monkeypatch)
    fake.fail_list = True
    queue = _queue(tmp_path, "海の話")
    assert post.main(["--queue", str(queue)]) == 1
    assert fake.containers == {} and len(_posts(queue)) == 1


def test_timeout_while_reading_is_a_threads_error(monkeypatch):
    def slow(*a, **k):
        raise TimeoutError("timed out")
    monkeypatch.setattr(post.urllib.request, "urlopen", slow)
    with pytest.raises(post.ThreadsError):
        post._fetch_json("GET", "https://example.com")


def test_topic_is_sent_and_checked(tmp_path, monkeypatch):
    fake = _fake(tmp_path, monkeypatch)
    queue = _queue(tmp_path)
    assert post.main(["--add", "海の話", "--topic", "サーフィン", "--queue", str(queue)]) == 0
    assert post.main(["--add", "海の話", "--topic", "a.b", "--queue", str(queue)]) == 2
    assert post.main(["--add", "海の話", "--topic", "あ" * 51, "--queue", str(queue)]) == 2
    data = json.loads(queue.read_text(encoding="utf-8"))
    data["posts"][0]["at"] = _ago(minutes=5)
    queue.write_text(json.dumps(data), encoding="utf-8")
    assert post.main(["--queue", str(queue)]) == 0
    assert fake.containers["c1"]["topic_tag"] == "サーフィン"


def test_user_id_is_looked_up_from_the_token(tmp_path, monkeypatch):
    fake = _fake(tmp_path, monkeypatch)
    monkeypatch.delenv("THREADS_USER_ID")
    queue = _queue(tmp_path, "海の話")
    assert post.main(["--queue", str(queue)]) == 0
    assert any(u.endswith("/777/threads_publish") for u in fake.urls)
    assert post.main(["--check"]) == 0


def _set_at(queue, *ats):
    data = json.loads(queue.read_text(encoding="utf-8"))
    for p, at in zip(data["posts"], ats):
        p["at"] = at
    queue.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")


def test_only_posts_whose_time_has_come(tmp_path, monkeypatch):
    fake = _fake(tmp_path, monkeypatch)
    queue = _queue(tmp_path, "先の分", "日時なし", "来ている分", "読めない日時")
    _set_at(queue, _ago(hours=-2), None, _ago(minutes=10), "あした")
    assert post.main(["--queue", str(queue)]) == 0
    assert [p["text"] for p in fake.live.values()] == ["来ている分"]
    assert post.main(["--queue", str(queue)]) == 0
    assert len(fake.live) == 1
    assert [p["text"] for p in _posts(queue)] == ["先の分", "日時なし", "読めない日時"]


def test_too_late_posts_are_skipped_not_piled_up(tmp_path, monkeypatch):
    fake = _fake(tmp_path, monkeypatch)
    queue = _queue(tmp_path, "朝の分", "昼の分")
    _set_at(queue, _ago(hours=5), _ago(minutes=20))
    before = queue.read_text(encoding="utf-8")
    assert post.main(["--dry-run", "--queue", str(queue)]) == 0
    assert queue.read_text(encoding="utf-8") == before
    assert post.main(["--queue", str(queue)]) == 0
    assert [p["text"] for p in fake.live.values()] == ["昼の分"] and _posts(queue) == []
    log = [json.loads(x) for x in (tmp_path / "log.jsonl").read_text(encoding="utf-8").splitlines()]
    assert [(x["status"], x["text"]) for x in log] == [("skipped", "朝の分"), ("posted", "昼の分")]


def test_add_reads_the_time_as_china_time(tmp_path):
    queue = _queue(tmp_path)
    assert post.main(["--add", "海の話", "--at", "2099-01-02 07:10", "--queue", str(queue)]) == 0
    assert _posts(queue)[0]["at"] == "2099-01-02T07:10+08:00"
    assert post.main(["--add", "海の話", "--at", "2020-01-02 07:10", "--queue", str(queue)]) == 2
    assert post.main(["--add", "海の話", "--at", "あした", "--queue", str(queue)]) == 2
    assert len(_posts(queue)) == 1
