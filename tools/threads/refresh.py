"""Threads のアクセストークンを更新する(GitHub Actions から月1回)。

Threads の長期トークンは60日で切れる。切れる前に更新して、リポジトリの Secrets を書き換える。
Secrets の書き換えには、secrets を編集できる権限を持つ Personal Access Token(GH_PAT)が要る。

GH_PAT が無いときは、API を叩かずに終わる(新しいトークンを受け取っても置き場所が無いため)。

使い方:
    python tools/threads/refresh.py
"""

from __future__ import annotations

import base64
import json
import os
import re
import sys
import urllib.error
import urllib.parse
import urllib.request

GRAPH = "https://graph.threads.net"
SECRET_NAME = "THREADS_ACCESS_TOKEN"


def _scrub(text: str) -> str:
    return re.sub(r"(access_token=)[^&\s\"']+", r"\1***", str(text))


def _get_json(url: str, token: str | None = None) -> dict:
    req = urllib.request.Request(url, method="GET")
    if token:
        req.add_header("Authorization", f"Bearer {token}")
    req.add_header("Accept", "application/vnd.github+json")
    try:
        with urllib.request.urlopen(req, timeout=60) as res:
            return json.loads(res.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8", "replace")
        raise RuntimeError(_scrub(f"HTTP {e.code}: {body[:300]}")) from None


def _put_json(url: str, token: str, payload: dict) -> None:
    data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(url, data=data, method="PUT")
    req.add_header("Authorization", f"Bearer {token}")
    req.add_header("Accept", "application/vnd.github+json")
    req.add_header("Content-Type", "application/json")
    try:
        with urllib.request.urlopen(req, timeout=60) as res:
            res.read()
    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8", "replace")
        raise RuntimeError(_scrub(f"HTTP {e.code}: {body[:300]}")) from None


def refresh(token: str) -> dict:
    """長期トークンを更新する。返り値に新しい access_token と expires_in(秒)。"""
    url = f"{GRAPH}/refresh_access_token?" + urllib.parse.urlencode(
        {"grant_type": "th_refresh_token", "access_token": token})
    got = _get_json(url)
    if not got.get("access_token"):
        raise RuntimeError(_scrub(f"更新できませんでした: {got}"))
    return got


def _seal(public_key: str, value: str) -> str:
    """GitHub の Secrets 用に、libsodium の sealed box で暗号化する(PyNaCl が要る)。"""
    from nacl import encoding, public

    pk = public.PublicKey(public_key.encode("utf-8"), encoding.Base64Encoder())
    sealed = public.SealedBox(pk).encrypt(value.encode("utf-8"))
    return base64.b64encode(sealed).decode("utf-8")


def update_secret(repo: str, pat: str, name: str, value: str) -> None:
    key = _get_json(f"https://api.github.com/repos/{repo}/actions/secrets/public-key", pat)
    _put_json(
        f"https://api.github.com/repos/{repo}/actions/secrets/{name}",
        pat,
        {"encrypted_value": _seal(key["key"], value), "key_id": key["key_id"]},
    )


def main() -> int:
    token = os.environ.get("THREADS_ACCESS_TOKEN", "").strip()
    pat = os.environ.get("GH_PAT", "").strip()
    repo = os.environ.get("GITHUB_REPOSITORY", "").strip()

    if not pat or not repo:
        print("GH_PAT(と GITHUB_REPOSITORY)が無いので、何もしません。", file=sys.stderr)
        print("トークンを自動で更新するには、secrets を編集できる Personal Access Token を "
              "GH_PAT という名前で置いてください。", file=sys.stderr)
        return 0
    if not token:
        print("THREADS_ACCESS_TOKEN がありません", file=sys.stderr)
        return 2

    got = refresh(token)
    update_secret(repo, pat, SECRET_NAME, got["access_token"])
    days = int(got.get("expires_in", 0)) // 86400
    print(f"新しいトークンで {SECRET_NAME} を更新しました(有効期限 {days} 日)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
