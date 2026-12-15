"""語彙辞書とボードカタログのロード。

ストレージに残るのは元テキストではなく、抽出済みのフィール語彙辞書
(vocab_seed.json + distill パイプラインが追記する vocab_distilled.json)。
"""

from __future__ import annotations

import json
from pathlib import Path

from .models import FeelVector, VocabEntry

# リポジトリ直下の data/ を既定とする
DATA_DIR = Path(__file__).resolve().parents[2] / "data"

SEED_PATH = DATA_DIR / "vocab_seed.json"
DISTILLED_PATH = DATA_DIR / "vocab_distilled.json"
BOARDS_PATH = DATA_DIR / "boards.json"
# surf-feel-learn がフィードバックから学習したボードのフィール補正(採用時のみ生成)
LEARNED_PATH = DATA_DIR / "learned_boards.json"

WAVE_KINDS = ("small", "medium", "big", "hollow")


class Board:
    def __init__(self, raw: dict):
        self.id: str = raw["id"]
        self.name: str = raw["name"]
        self.feel = FeelVector(**raw["feel"])
        self.fin_setup: str = raw["fin_setup"]
        self.fin_reason: str = raw["fin_reason"]
        self.volume_factor: float = raw["volume_factor"]
        self.character: str = raw["character"]
        self.dims: dict = raw["dims"]
        # 波質ごとの適性(0〜1)。未指定の波質は 1.0 扱い
        self.wave_fit: dict[str, float] = raw.get("wave_fit", {})
        # スキル別の補正係数。未指定のスキルは 1.0 扱い
        self.skill_fit: dict[str, float] = raw.get("skill_fit", {})
        # short / mid / long
        self.length_class: str = raw.get("length_class", "")
        # フィンの代替セッティング(「一捻り」提案で使う)
        self.fin_options: list[dict] = raw.get("fin_options", [])


def load_boards(
    path: Path = BOARDS_PATH, learned_path: Path | None = LEARNED_PATH
) -> dict[str, Board]:
    raw = json.loads(path.read_text(encoding="utf-8"))
    boards = {b["id"]: Board(b) for b in raw["boards"]}
    if learned_path is not None and learned_path.exists():
        learned = json.loads(learned_path.read_text(encoding="utf-8"))
        for bid, feel in learned.get("feel", {}).items():
            if bid in boards:
                boards[bid].feel = FeelVector(**feel)
    return boards


def load_vocab(
    seed_path: Path = SEED_PATH,
    distilled_path: Path = DISTILLED_PATH,
) -> list[VocabEntry]:
    """シード辞書と蒸留済み辞書をマージして返す。表現の重複は後勝ちで除去。"""
    entries: dict[str, VocabEntry] = {}
    for path in (seed_path, distilled_path):
        if not path.exists():
            continue
        raw = json.loads(path.read_text(encoding="utf-8"))
        for e in raw.get("entries", []):
            entry = VocabEntry(**e)
            entries[entry.expression] = entry
    return list(entries.values())
