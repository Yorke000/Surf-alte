"""Threads の自動投稿(tools/threads)。API は叩かず、差し替えた関数で確かめる。"""

import importlib.util
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _load(name: str, filename: str):
    spec = importlib.util.spec_from_file_location(name, ROOT / "tools" / "threads" / filename)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


post = _load("threads_post", "post.py")


def _queue(tmp_path: Path, *texts: str) -> Path:
    path = tmp_path / "queue.json"
    path.write_text(json.dumps({
        "posts": [{"id": f"p{i+1:03d}", "text": t, "status": "pending"} for i, t in enumerate(texts)]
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
    # 枠の確認 → コンテナ → 公開 の順で呼ぶ
    assert seen[0].find("threads_publishing_limit") > 0
    assert seen[1].endswith("/threads") and seen[2].endswith("/threads_publish")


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
