"""公開版(surf-feel-web --public)のための部品。

- 翻訳は常にオフライン(API 料金がかからない)
- フィードバックは GitHub のリポジトリの専用ブランチに1件1ファイルで保存する。
  ホスティング先のディスクは再起動で消えるため。main ではなく専用ブランチなので、
  保存のたびにアプリが再デプロイされることもない
- 同じ接続元からの連続アクセスを制限する(荒らし・誤操作対策)

環境変数:
    SURF_FEEL_GITHUB_TOKEN   リポジトリの Contents に書き込める GitHub のトークン(必須)
    SURF_FEEL_GITHUB_REPO    保存先リポジトリ(例: owner/repo)
    SURF_FEEL_FEEDBACK_BRANCH 保存先ブランチ(既定: feedback)
"""

from __future__ import annotations

import base64
import json
import os
import threading
import time
import urllib.error
import urllib.request
import uuid
from collections import deque
from datetime import datetime, timezone

# 保存先のパス(リポジトリ内)。surf-feel-learn はここも読む
PUBLIC_FEEDBACK_DIR = "data/feedback/public"
# 点検(.github/workflows/smoke.yml)が送るテストの評価の置き場。学習・集計には使わない
SMOKE_FEEDBACK_DIR = "data/feedback/smoke"
SMOKE_COMMENT_PREFIX = "smoke test"
GITHUB_API = "https://api.github.com"

# リクエスト本文の上限(バイト)と自由記述の上限(文字)
MAX_BODY_BYTES = 32 * 1024
MAX_TEXT_CHARS = 2000


class GitHubFeedbackStore:
    """フィードバック1件を GitHub の Contents API で1ファイルとして保存する。"""

    def __init__(self, token: str, repo: str, branch: str = "feedback"):
        if not token or not repo:
            raise ValueError("SURF_FEEL_GITHUB_TOKEN と SURF_FEEL_GITHUB_REPO が必要です")
        self.token = token
        self.repo = repo
        self.branch = branch

    @classmethod
    def from_env(cls) -> "GitHubFeedbackStore":
        return cls(
            token=os.environ.get("SURF_FEEL_GITHUB_TOKEN", ""),
            repo=os.environ.get("SURF_FEEL_GITHUB_REPO", ""),
            branch=os.environ.get("SURF_FEEL_FEEDBACK_BRANCH", "feedback"),
        )

    def path_for(self, record: dict) -> str:
        stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
        folder = SMOKE_FEEDBACK_DIR if is_smoke(record) else PUBLIC_FEEDBACK_DIR
        return f"{folder}/{stamp}-{uuid.uuid4().hex[:8]}.json"

    def save(self, record: dict) -> str:
        path = self.path_for(record)
        body = json.dumps({
            "message": "公開版のフィードバック",
            "content": base64.b64encode(
                (json.dumps(record, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
            ).decode("ascii"),
            "branch": self.branch,
        }).encode("utf-8")
        req = urllib.request.Request(
            f"{GITHUB_API}/repos/{self.repo}/contents/{path}",
            data=body,
            method="PUT",
            headers={
                "Authorization": f"Bearer {self.token}",
                "Accept": "application/vnd.github+json",
                "X-GitHub-Api-Version": "2022-11-28",
                "Content-Type": "application/json",
                "User-Agent": "surf-feel",
            },
        )
        try:
            with urllib.request.urlopen(req, timeout=15) as res:
                if res.status not in (200, 201):
                    raise RuntimeError(f"GitHub への保存に失敗しました({res.status})")
        except urllib.error.HTTPError as exc:
            raise RuntimeError(f"GitHub への保存に失敗しました({exc.code})") from exc
        return path


def is_smoke(record: dict) -> bool:
    """点検用のテスト送信か(本物の利用者の評価と混ぜない)。"""
    return str(record.get("comment") or "").startswith(SMOKE_COMMENT_PREFIX)


class RateLimiter:
    """接続元ごとに、一定時間あたりの回数を制限する(メモリ上、再起動でリセット)。"""

    def __init__(self, limit: int, window_sec: float):
        self.limit = limit
        self.window = window_sec
        self._hits: dict[str, deque] = {}
        self._lock = threading.Lock()

    def allow(self, key: str, now: float | None = None) -> bool:
        now = time.monotonic() if now is None else now
        with self._lock:
            q = self._hits.setdefault(key, deque())
            while q and now - q[0] > self.window:
                q.popleft()
            if len(q) >= self.limit:
                return False
            q.append(now)
            # 古い接続元が溜まり続けないように掃除する
            if len(self._hits) > 10000:
                for k in [k for k, v in self._hits.items() if not v]:
                    del self._hits[k]
            return True


def client_key(headers, fallback: str) -> str:
    """ホスティングのプロキシ越しでも接続元を区別する(X-Forwarded-For の先頭)。"""
    forwarded = headers.get("X-Forwarded-For", "")
    return forwarded.split(",")[0].strip() or fallback
