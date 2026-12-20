"""公開版のアクセス集計(どの経路から人が来て、どこまで進んだか)。

集めるのは「回数」だけ。IPアドレスや入力した文章は保存しない。
  - view      ページを開いた回数(lang / ref / from で内訳)
  - visitor   その日に初めて来た人の数(判定用の値はメモリの中だけで、保存しない)
  - propose   提案を出した回数
  - feedback  評価を送った回数
  - share.*   シェアボタンを押した回数
  - shareview シェアされたページが開かれた回数

メモリ上で数え、一定間隔で GitHub(非公開リポジトリの stats ブランチ)の
data/stats/<日付>.json に足し込む。ホスティング先は再起動でメモリが消えるため。

読み方:
    python -m surf_feel.stats <data/stats のあるフォルダ>
"""

from __future__ import annotations

import base64
import hashlib
import json
import re
import sys
import threading
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

GITHUB_API = "https://api.github.com"
STATS_DIR = "data/stats"
JST = timezone(timedelta(hours=9))

# 1日に持つキーの上限(変な ref を大量に送られても膨らまないように)
MAX_KEYS_PER_DAY = 400
MAX_VISITORS_PER_DAY = 50000

_REF_RE = re.compile(r"[a-z0-9][a-z0-9_-]{0,23}")
_HOST_RE = re.compile(r"[a-z0-9][a-z0-9.-]{0,60}")
_BOT_RE = re.compile(
    r"bot|crawl|spider|preview|facebookexternalhit|slurp|headless|lighthouse|monitor|"
    r"whatsapp|telegram|discord|slack|embed|fetch|scan|render", re.I)


def is_bot(user_agent: str) -> bool:
    """人のブラウザ以外(検索エンジン、リンクのプレビュー取得、curl など)。"""
    ua = user_agent or ""
    return not ua.startswith("Mozilla/") or bool(_BOT_RE.search(ua))


def clean_ref(value: object) -> str:
    """URL の ?ref=... を集計用のキーにする。使えない文字があれば空。"""
    v = str(value or "").strip().lower()
    return v if _REF_RE.fullmatch(v) else ""


def referrer_host(referer: str, own_host: str = "") -> str:
    """Referer ヘッダーからホスト名だけを取り出す(自分のサイト内の移動は空)。"""
    from urllib.parse import urlsplit

    try:
        host = (urlsplit(referer or "").hostname or "").lower()
    except ValueError:
        return ""
    if host.startswith("www."):
        host = host[4:]
    own = (own_host or "").split(":")[0].lower()
    if not host or host == own or not _HOST_RE.fullmatch(host):
        return ""
    return host


def today(now: datetime | None = None) -> str:
    return (now or datetime.now(timezone.utc)).astimezone(JST).strftime("%Y-%m-%d")


class Stats:
    """回数を数えて、GitHub に足し込む。token が空ならメモリの中だけで数える。"""

    def __init__(self, token: str = "", repo: str = "", branch: str = "stats",
                 interval_sec: float = 900):
        self.token = token
        self.repo = repo
        self.branch = branch
        self.interval = interval_sec
        self._lock = threading.Lock()
        self._pending: dict[str, dict[str, int]] = {}   # まだ保存していない分
        self._keys: dict[str, set] = {}                 # その日に使ったキー
        self._visitors: dict[str, set] = {}             # その日に来た人(ハッシュ、メモリのみ)
        self._timer: threading.Timer | None = None

    # ---- 数える ----

    def hit(self, *keys: str, now: datetime | None = None) -> None:
        day = today(now)
        with self._lock:
            known = self._keys.setdefault(day, set())
            bucket = self._pending.setdefault(day, {})
            for key in keys:
                if not key:
                    continue
                if key not in known and len(known) >= MAX_KEYS_PER_DAY:
                    key = "other"
                known.add(key)
                bucket[key] = bucket.get(key, 0) + 1

    def visitor(self, client: str, now: datetime | None = None) -> bool:
        """その日に初めての接続元なら visitor を1増やす。接続元そのものは保存しない。"""
        day = today(now)
        digest = hashlib.sha256(f"{day}|{client}".encode("utf-8")).digest()[:8]
        with self._lock:
            for old in [d for d in self._visitors if d != day]:
                del self._visitors[old]
                self._keys.pop(old, None)
            seen = self._visitors.setdefault(day, set())
            if digest in seen or len(seen) >= MAX_VISITORS_PER_DAY:
                return False
            seen.add(digest)
        self.hit("visitor", now=now)
        return True

    def pending(self) -> dict[str, dict[str, int]]:
        with self._lock:
            return {d: dict(c) for d, c in self._pending.items()}

    # ---- 保存する ----

    def _request(self, method: str, path: str, body: dict | None = None) -> tuple[int, dict]:
        req = urllib.request.Request(
            f"{GITHUB_API}/repos/{self.repo}/contents/{path}"
            + (f"?ref={self.branch}" if method == "GET" else ""),
            data=json.dumps(body).encode("utf-8") if body is not None else None,
            method=method,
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
                return res.status, json.loads(res.read() or b"{}")
        except urllib.error.HTTPError as exc:
            return exc.code, {}

    def _save_day(self, day: str, delta: dict[str, int]) -> bool:
        path = f"{STATS_DIR}/{day}.json"
        status, current = self._request("GET", path)
        counts: dict[str, int] = {}
        sha = None
        if status == 200:
            sha = current.get("sha")
            try:
                counts = json.loads(base64.b64decode(current.get("content", ""))).get("counts", {})
            except (ValueError, AttributeError):
                counts = {}
        elif status != 404:
            return False
        for key, n in delta.items():
            counts[key] = int(counts.get(key, 0)) + n
        text = json.dumps({"date": day, "counts": dict(sorted(counts.items()))},
                          ensure_ascii=False, indent=1) + "\n"
        body = {
            "message": f"集計 {day}",
            "content": base64.b64encode(text.encode("utf-8")).decode("ascii"),
            "branch": self.branch,
        }
        if sha:
            body["sha"] = sha
        status, _ = self._request("PUT", path, body)
        return status in (200, 201)

    def flush(self) -> bool:
        """まだ保存していない分を GitHub に足し込む。失敗した分は次回に回す。"""
        if not self.token or not self.repo:
            return False
        with self._lock:
            pending, self._pending = self._pending, {}
        ok = True
        for day, delta in pending.items():
            saved = False
            try:
                saved = self._save_day(day, delta)
            except Exception as exc:  # 集計の失敗でアプリを止めない
                print(f"[stats] error: {type(exc).__name__}: {exc}", file=sys.stderr)
            if not saved:
                ok = False
                with self._lock:
                    bucket = self._pending.setdefault(day, {})
                    for key, n in delta.items():
                        bucket[key] = bucket.get(key, 0) + n
        return ok

    def start(self) -> None:
        """一定間隔で flush し続ける(バックグラウンド)。"""
        def tick() -> None:
            self.flush()
            self.start()

        self._timer = threading.Timer(self.interval, tick)
        self._timer.daemon = True
        self._timer.start()

    def stop(self) -> None:
        if self._timer is not None:
            self._timer.cancel()
        self.flush()


# ---- 読む ----

def load_days(folder: Path) -> dict[str, dict[str, int]]:
    days: dict[str, dict[str, int]] = {}
    for path in sorted(Path(folder).glob("*.json")):
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except ValueError:
            continue
        days[raw.get("date", path.stem)] = raw.get("counts", {})
    return days


def breakdown(counts: dict[str, int], prefix: str) -> list[tuple[str, int]]:
    """'view.ref.' のような接頭辞で始まるキーを、多い順に返す。"""
    items = [(k[len(prefix):], n) for k, n in counts.items() if k.startswith(prefix)]
    return sorted(items, key=lambda x: (-x[1], x[0]))


def report(days: dict[str, dict[str, int]]) -> str:
    if not days:
        return "まだ集計がありません。"
    cols = ["visitor", "view", "shareview", "propose", "feedback", "share"]
    head = ["日付", "人数", "表示", "シェア閲覧", "提案", "評価", "シェア"]
    lines = ["  ".join(head)]
    total: dict[str, int] = {}
    for day, counts in days.items():
        row = dict(counts)
        row["share"] = sum(n for k, n in counts.items() if k.startswith("share."))
        lines.append("  ".join([day] + [str(row.get(c, 0)) for c in cols]))
        for key, n in counts.items():
            total[key] = total.get(key, 0) + n
    for title, prefix in (
        ("どこから来たか(?ref=)", "view.ref."), ("どこから来たか(リンク元)", "view.from."),
        ("言語", "view.lang."), ("経路ごとの提案数", "propose.ref."),
        ("出た第1候補", "propose.board."), ("押されたシェア", "share."),
        ("押された例文", "example."), ("例文のまま提案", "propose.example."),
    ):
        items = breakdown(total, prefix)
        if items:
            lines.append(f"\n{title}: " + ", ".join(f"{k} {n}" for k, n in items[:12]))
    own = total.get("propose.own", 0)
    if own:
        lines.append(f"\n自分の言葉で書いた提案: {own}")
    direct = total.get("view.direct", 0)
    if direct:
        lines.append(f"\nリンク元なし(直接・アプリ内ブラウザなど): {direct}")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    folder = Path(args[0]) if args else Path("data/stats")
    print(report(load_days(folder)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
