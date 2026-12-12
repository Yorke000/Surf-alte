"""Claude API の認証情報があるかどうかの判定。

APIキーの環境変数だけを見ると、APIキーなしの認証(`ant auth login` のブラウザ
サインインや Workload Identity Federation)が使えるのにオフラインに落ちてしまう。
SDK(anthropic.Anthropic())が自動で拾う経路をひととおり確認する。
"""

from __future__ import annotations

import os
from pathlib import Path

_ENV_VARS = (
    "ANTHROPIC_API_KEY",
    "ANTHROPIC_AUTH_TOKEN",
    "ANTHROPIC_PROFILE",
    "ANTHROPIC_FEDERATION_RULE_ID",  # Workload Identity Federation
)


def has_credentials() -> bool:
    if any(os.environ.get(v) for v in _ENV_VARS):
        return True
    # `ant auth login` のプロファイル(~/.config/anthropic/)
    config_home = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")
    profile_dir = config_home / "anthropic"
    return profile_dir.is_dir() and any(profile_dir.iterdir())
