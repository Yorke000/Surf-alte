"""Threads への自動投稿(GitHub Actions から1回に1本)。

queue.json のうち、日時(at)が来ているものを1本だけ Threads API で出す。
日時の無いものは出さない。予定から4時間を過ぎたものも出さず、log に skipped と残して外す。
出す前に文面を検査し(500字・リンク5本まで)、出したら queue から外して log.jsonl に残す。

API の流れは2段階: コンテナを作る → 公開する。コンテナは24時間で失効する。

同じ文面を2回出さないための決まり:
  - 出す前に自分の最近の投稿を読み、同じ文面があれば「出せている」とみなす(読めなければ出さない)。
  - 公開できたか分からないまま終わったら、コンテナの ID を queue に残し、次の回はそれを公開し直す
    (公開済みのコンテナをもう一度公開しても、同じ投稿の ID が返るだけで増えない)。

使い方:
    python tools/threads/post.py --list          # 投稿待ちを見る(API を叩かない)
    python tools/threads/post.py --dry-run       # 検査とプレビューだけ
    python tools/threads/post.py                 # 1本出す(環境変数が必要)
    python tools/threads/post.py --add "文面" --topic サーフィン --at "2027-01-02 07:10"
    python tools/threads/post.py --check         # 残りの投稿枠を見る

環境変数:
    THREADS_USER_ID         Threads のユーザーID(省略可。無ければトークンから調べる)
    THREADS_ACCESS_TOKEN    アクセストークン(60日で切れる。refresh.py で更新)
"""

from __future__ import annotations

import argparse
import http.client
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

API = "https://graph.threads.net/v1.0"
HERE = Path(__file__).resolve().parent
QUEUE_PATH = HERE / "queue.json"
LOG_PATH = HERE / "log.jsonl"

MAX_CHARS = 500      # 本文は 500 文字まで(絵文字は UTF-8 のバイト数で数える)
MAX_LINKS = 5        # 1投稿に置けるリンクは5本まで
DAILY_LIMIT = 250    # 24時間で API から出せる投稿数(プロフィール単位)
MAX_TOPIC = 50       # トピックは1〜50文字。「.」と「&」は使えない
RECENT_POSTS = 50    # 同じ文面が出ていないか見るために読む、自分の最近の投稿の数
LOCAL = timezone(timedelta(hours=8))  # at に時差が書かれていなければ中国時間とみなす
MAX_LATE = timedelta(hours=4)         # 予定からこれ以上遅れたものは出さない(まとめ出しを防ぐ)
CONTAINER_WAIT = 120  # 公開できるようになるまで待つ上限(秒)


class ThreadsError(RuntimeError):
    """投稿に失敗したとき。メッセージにトークンは入れない。"""


def _scrub(text: str) -> str:
    """ログや例外にトークンが混ざらないようにする。"""
    return re.sub(r"(access_token=)[^&\s\"']+", r"\1***", str(text))


def _effective_len(text: str) -> int:
    """Threads の数え方に合わせた文字数(絵文字は UTF-8 のバイト数)。"""
    total = 0
    for ch in text:
        total += len(ch.encode("utf-8")) if ord(ch) > 0xFFFF else 1
    return total


def count_links(text: str) -> int:
    return len(re.findall(r"https?://", text or ""))


def validate(post: dict) -> list[str]:
    """投稿前に落とすべき理由を返す(空なら問題なし)。"""
    errors: list[str] = []
    text = (post.get("text") or "").strip()
    if not text:
        errors.append("文面が空です")
        return errors
    n = _effective_len(text)
    if n > MAX_CHARS:
        errors.append(f"本文が {MAX_CHARS} 文字を超えています({n} 文字)")
    links = count_links(text)
    if links > MAX_LINKS:
        errors.append(f"リンクが {MAX_LINKS} 本を超えています({links} 本)")
    topic = post.get("topic")
    if topic is not None:
        topic = str(topic).strip()
        if not 1 <= len(topic) <= MAX_TOPIC:
            errors.append(f"トピックは 1〜{MAX_TOPIC} 文字です({len(topic)} 文字)")
        if "." in topic or "&" in topic:
            errors.append("トピックに「.」と「&」は使えません")
    try:
        parse_at(post.get("at"))
    except ValueError:
        errors.append(f"日時が読めません({post.get('at')})。例: 2027-01-02 07:10")
    return errors


def parse_at(value: object) -> datetime | None:
    """at を読む。空なら None、読めなければ ValueError。"""
    if not value:
        return None
    at = datetime.fromisoformat(str(value).strip())
    return at if at.tzinfo else at.replace(tzinfo=LOCAL)


def split_by_time(posts: list[dict], now: datetime) -> tuple[list[dict], list[dict]]:
    """(いま出してよいもの・予定の早い順, 遅れすぎて出さないもの) に分ける。

    まだ先のもの、日時が無い・読めないものはどちらにも入れない(queue に残る)。
    """
    due, late = [], []
    for p in posts:
        try:
            at = parse_at(p.get("at"))
        except ValueError:
            continue
        if at is None or at > now:
            continue
        (late if now - at > MAX_LATE else due).append((at, p))
    due.sort(key=lambda x: x[0])
    return [p for _, p in due], [p for _, p in late]


# --- API ---


def _fetch_json(method: str, url: str, params: dict | None = None) -> dict:
    """リクエストを投げて JSON を返す。テストではこの関数を差し替える。"""
    data = urllib.parse.urlencode(params or {}).encode("utf-8") if params else None
    req = urllib.request.Request(url, data=data, method=method)
    if data:
        req.add_header("Content-Type", "application/x-www-form-urlencoded")
    try:
        with urllib.request.urlopen(req, timeout=60) as res:
            body = res.read().decode("utf-8")
    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8", "replace")
        raise ThreadsError(_scrub(f"HTTP {e.code}: {body[:300]}")) from None
    except urllib.error.URLError as e:
        raise ThreadsError(_scrub(f"接続できません: {e.reason}")) from None
    except (OSError, http.client.HTTPException) as e:
        # 応答を読む途中の時間切れや切断。相手側では処理が済んでいることがある
        raise ThreadsError(_scrub(f"応答が途中で切れました: {e}")) from None
    try:
        return json.loads(body)
    except json.JSONDecodeError:
        raise ThreadsError(_scrub(f"JSON ではない応答: {body[:300]}")) from None


def resolve_user_id(token: str) -> str:
    """設定された ID を使う。無ければトークンの持ち主の ID を API で調べる。"""
    user_id = os.environ.get("THREADS_USER_ID", "").strip()
    if user_id:
        return user_id
    got = _fetch_json("GET", f"{API}/me?" + urllib.parse.urlencode(
        {"fields": "id,username", "access_token": token}))
    if not got.get("id"):
        raise ThreadsError(_scrub(f"ユーザーIDを調べられませんでした: {got}"))
    return str(got["id"])


def quota(user_id: str, token: str) -> dict:
    url = f"{API}/{user_id}/threads_publishing_limit"
    got = _fetch_json("GET", url + "?" + urllib.parse.urlencode(
        {"fields": "quota_usage,config", "access_token": token}))
    rows = got.get("data") or [{}]
    row = rows[0] if isinstance(rows[0], dict) else {}
    return {
        "used": row.get("quota_usage", 0),
        "total": (row.get("config") or {}).get("quota_total", DAILY_LIMIT),
    }


def _same_text(a: str, b: str) -> bool:
    return "".join((a or "").split()) == "".join((b or "").split())


def find_posted(user_id: str, token: str, text: str) -> str | None:
    """同じ文面が最近の自分の投稿にあれば、その ID を返す。"""
    got = _fetch_json("GET", f"{API}/{user_id}/threads?" + urllib.parse.urlencode(
        {"fields": "id,text", "limit": RECENT_POSTS, "access_token": token}))
    rows = got.get("data")
    if not isinstance(rows, list):
        raise ThreadsError(_scrub(f"最近の投稿を読めませんでした: {got}"))
    for row in rows:
        if _same_text(row.get("text", ""), text):
            return str(row["id"])
    return None


def create_container(user_id: str, token: str, text: str, topic: str | None = None) -> str:
    params = {"media_type": "TEXT", "text": text, "access_token": token}
    if topic:
        params["topic_tag"] = topic
    got = _fetch_json("POST", f"{API}/{user_id}/threads", params)
    container_id = got.get("id")
    if not container_id:
        raise ThreadsError(_scrub(f"コンテナを作れませんでした: {got}"))
    return str(container_id)


def container_status(token: str, container_id: str) -> str:
    got = _fetch_json("GET", f"{API}/{container_id}?" + urllib.parse.urlencode(
        {"fields": "status,error_message", "access_token": token}))
    return str(got.get("status", ""))


def publish(user_id: str, token: str, container_id: str) -> str:
    """コンテナを公開する。すぐ公開できないことがあるので、少し粘る。

    同じコンテナなら何度公開しても投稿は1本なので、応答が切れたときもそのまま試し直す。
    """
    last: Exception | None = None
    waited = 0
    while waited <= CONTAINER_WAIT:
        try:
            got = _fetch_json("POST", f"{API}/{user_id}/threads_publish", {
                "creation_id": container_id,
                "access_token": token,
            })
            thread_id = got.get("id")
            if not thread_id:
                raise ThreadsError(_scrub(f"公開できませんでした: {got}"))
            return str(thread_id)
        except ThreadsError as e:
            last = e
            time.sleep(10)
            waited += 10
    raise ThreadsError(f"公開できませんでした({CONTAINER_WAIT}秒待って断念): {last}")


# --- queue と log ---


def load_queue(path: Path | None = None) -> dict:
    path = path or QUEUE_PATH
    if not path.exists():
        return {"note": "", "posts": []}
    return json.loads(path.read_text(encoding="utf-8"))


def save_queue(data: dict, path: Path | None = None) -> None:
    path = path or QUEUE_PATH
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def pending_posts(data: dict) -> list[dict]:
    return [p for p in data.get("posts", []) if p.get("status", "pending") == "pending"]


def append_log(entry: dict, path: Path | None = None) -> None:
    path = path or LOG_PATH
    with path.open("a", encoding="utf-8") as f:
        f.write(json.dumps(entry, ensure_ascii=False) + "\n")


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _next_id(data: dict) -> str:
    used = {str(p.get("id", "")) for p in data.get("posts", [])}
    if LOG_PATH.exists():
        for line in LOG_PATH.read_text(encoding="utf-8").splitlines():
            try:
                used.add(str(json.loads(line).get("id", "")))
            except json.JSONDecodeError:
                continue
    n = 1
    while f"p{n:03d}" in used:
        n += 1
    return f"p{n:03d}"


def post_one(post: dict, *, dry_run: bool = False) -> str | None:
    """1本出す。出したら thread_id を返す(dry-run なら None)。"""
    errors = validate(post)
    if errors:
        raise ThreadsError("; ".join(errors))

    text = post["text"].strip()
    topic = str(post.get("topic") or "").strip() or None
    if dry_run:
        print(f"[dry-run] {post.get('id', '')}: {_effective_len(text)} 文字 / リンク {count_links(text)} 本"
              f" / トピック {topic or 'なし'}")
        print(text)
        return None

    token = os.environ.get("THREADS_ACCESS_TOKEN", "").strip()
    if not token:
        raise ThreadsError("THREADS_ACCESS_TOKEN が要ります")
    user_id = resolve_user_id(token)

    q = quota(user_id, token)
    if q["used"] >= DAILY_LIMIT:
        raise ThreadsError(f"投稿枠が残っていません({q['used']}/{q['total']})")
    print(f"投稿枠: {q['used']}/{q['total']} 使用済み")

    already = find_posted(user_id, token, text)
    if already:
        print(f"同じ文面がすでに出ています。出さずに済みにします: {already}")
        return already

    container_id = post.get("container_id")
    if container_id:
        # 前の回の続き。失効・失敗がはっきりしているときだけ作り直す
        status = container_status(token, container_id)
        print(f"前の回のコンテナ: {container_id} ({status})")
        if status in ("EXPIRED", "ERROR"):
            container_id = None
    if not container_id:
        container_id = create_container(user_id, token, text, topic)
        post["container_id"] = container_id  # 失敗しても main が queue に残す
        print(f"コンテナ: {container_id}")
    thread_id = publish(user_id, token, container_id)
    print(f"公開: {thread_id}")
    return thread_id


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="threads-post", description="Threads へ queue.json の、日時が来ている1本を投稿する",
    )
    parser.add_argument("--dry-run", action="store_true", help="検査とプレビューだけ(投稿しない)")
    parser.add_argument("--list", action="store_true", help="投稿待ちを一覧する")
    parser.add_argument("--check", action="store_true", help="残りの投稿枠を見る")
    parser.add_argument("--add", metavar="TEXT", help="投稿待ちに1本足す")
    parser.add_argument("--topic", help="--add と一緒に使う。付けるトピック(1つ)")
    parser.add_argument("--at", help="--add と一緒に使う。出す日時(中国時間)。例: 2027-01-02 07:10")
    parser.add_argument("--queue", default=str(QUEUE_PATH), help="queue のパス")
    args = parser.parse_args(argv)

    queue_path = Path(args.queue)
    data = load_queue(queue_path)

    if args.add:
        text = args.add.strip()
        if not text:
            print("文面が空です", file=sys.stderr)
            return 2
        post = {"id": _next_id(data), "text": text, "status": "pending"}
        if args.topic is not None:
            post["topic"] = args.topic.strip()
        if args.at is not None:
            post["at"] = args.at.strip()
        errors = validate(post)
        if not errors and post.get("at"):
            at = parse_at(post["at"])
            post["at"] = at.isoformat(timespec="minutes")
            if at <= datetime.now(timezone.utc):
                errors.append(f"日時が過ぎています({post['at']})")
        if errors:
            print("投稿できません: " + "; ".join(errors), file=sys.stderr)
            return 2
        data.setdefault("posts", []).append(post)
        save_queue(data, queue_path)
        print(f"追加しました: {post['id']} ({post.get('at') or '日時なし。付けるまで出ません'})")
        return 0

    if args.list:
        posts = pending_posts(data)
        if not posts:
            print("投稿待ちはありません")
            return 0
        for p in posts:
            text = (p.get("text") or "").replace("\n", " / ")
            print(f"{p.get('id', '?')}: {p.get('at') or '日時なし(出ません)'} {_effective_len(p.get('text') or '')}文字"
                  f" [{p.get('topic') or 'トピックなし'}] {text[:60]}")
        return 0

    if args.check:
        token = os.environ.get("THREADS_ACCESS_TOKEN", "").strip()
        if not token:
            print("THREADS_ACCESS_TOKEN が要ります", file=sys.stderr)
            return 2
        try:
            user_id = resolve_user_id(token)
            q = quota(user_id, token)
            find_posted(user_id, token, "")  # 最近の投稿を読めるか(読めないと投稿も止まる)
        except ThreadsError as e:
            print(f"確認できませんでした: {e}", file=sys.stderr)
            return 1
        print(f"投稿枠: {q['used']}/{q['total']} 使用済み")
        return 0

    posts = pending_posts(data)
    if not posts:
        print("投稿待ちはありません(何もしません)")
        return 0

    due, late = split_by_time(posts, datetime.now(timezone.utc))
    for p in late:
        print(f"予定を過ぎすぎたので出しません: {p.get('id')} ({p.get('at')})")
    if late and not args.dry_run:
        gone = {p.get("id") for p in late}
        data["posts"] = [p for p in data["posts"] if p.get("id") not in gone]
        save_queue(data, queue_path)
        for p in late:
            append_log({"id": p.get("id"), "at": _now(), "status": "skipped",
                        "planned": p.get("at"), "text": p.get("text", ""),
                        "container_id": p.get("container_id")})
    if not due:
        print("いま出すものはありません")
        return 0

    post = due[0]
    # 設定が足りないときは「投稿の失敗」ではなく設定の問題。ログには残さない
    if not args.dry_run:
        missing = [k for k in ("THREADS_ACCESS_TOKEN",)
                   if not os.environ.get(k, "").strip()]
        if missing:
            print("設定が足りません: " + ", ".join(missing), file=sys.stderr)
            return 2

    try:
        thread_id = post_one(post, dry_run=args.dry_run)
    except ThreadsError as e:
        if post.get("container_id"):
            save_queue(data, queue_path)  # 次の回が同じコンテナから続けられるように
        append_log({"id": post.get("id"), "at": _now(), "status": "error", "error": str(e)})
        print(f"失敗しました: {e}", file=sys.stderr)
        return 1

    if args.dry_run:
        return 0

    data["posts"] = [p for p in data.get("posts", []) if p.get("id") != post.get("id")]
    save_queue(data, queue_path)
    append_log({
        "id": post.get("id"), "at": _now(), "status": "posted",
        "thread_id": thread_id, "text": post.get("text", ""),
        "topic": post.get("topic"), "planned": post.get("at"),
    })
    return 0


if __name__ == "__main__":
    sys.exit(main())
