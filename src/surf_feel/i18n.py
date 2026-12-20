"""表示言語(日本語・英語・繁体字中国語)の切り替え。

判断ロジック(ランキング・一捻り)はいつも日本語のボードカタログで動かし、
画面に出す文字だけをここで言語ごとに差し替える。
ボードの説明文の翻訳は data/i18n/boards.<lang>.json に置く。
"""

from __future__ import annotations

import json
from functools import lru_cache

from .dictionary import DATA_DIR, Board

LANGS = ("ja", "en", "zh-TW")
DEFAULT_LANG = "ja"
I18N_DIR = DATA_DIR / "i18n"


def normalize_lang(value: object) -> str:
    """'en-US' → 'en'、'zh-Hant' / 'zh-HK' → 'zh-TW' のように丸める。不明は日本語。"""
    v = str(value or "").strip().lower().replace("_", "-")
    if v.startswith("ja"):
        return "ja"
    if v.startswith("en"):
        return "en"
    if v.startswith("zh"):
        return "zh-TW"  # 簡体字のユーザーにも繁体字で返す(読める)
    return DEFAULT_LANG



def guess_lang(explicit: object = "", accept_language: str = "") -> str:
    """画面の言語(ブラウザ側と同じ決め方): URL の指定 → ブラウザの言語 → 英語。"""
    candidates = [str(explicit or "")] + [p.split(";")[0] for p in (accept_language or "").split(",")]
    for cand in candidates:
        v = cand.strip().lower()
        if v.startswith("ja"):
            return "ja"
        if v.startswith("zh"):
            return "zh-TW"
        if v.startswith("en"):
            return "en"
    return "en"

AXIS_LABELS: dict[str, dict[str, str]] = {
    "en": {
        "glide": "Glide", "flow": "Flow", "hold": "Hold",
        "loose": "Loose", "response": "Response", "stillness": "Stillness",
    },
    "zh-TW": {
        "glide": "滑行感", "flow": "流暢感", "hold": "咬浪感",
        "loose": "鬆動感", "response": "反應性", "stillness": "寧靜感",
    },
}

FIN_LABELS: dict[str, dict[str, str]] = {
    "en": {
        "single": "Single", "2+1": "2+1 (center + side bites)", "twin": "Twin",
        "keel": "Twin keel", "twin_stab": "Twin + stabilizer", "thruster": "Tri (thruster)",
        "quad": "Quad", "bonzer": "Bonzer",
    },
    "zh-TW": {
        "single": "單舵", "2+1": "2+1(中間舵+側舵)", "twin": "雙舵",
        "keel": "雙龍骨舵", "twin_stab": "雙舵+穩定舵", "thruster": "三舵",
        "quad": "四舵", "bonzer": "Bonzer",
    },
}

# 提案文・一捻り・エラーの文面。{name} などは format で埋める
MESSAGES: dict[str, dict[str, str]] = {
    "en": {
        "feel_summary": "At the core of your ride are {a} and {b}. That combination is what made this your best moment out there.",
        "primary_reason": "{character}. Fins: {fin_setup}. {fin_reason}.",
        "secondary_reason": "Second pick: {name}. {character}.",
        "usage_note": "Make the {p} your everyday board, and bring out the {s} when the waves or your mood change.",
        "twist_same": "The {name} you ride now is already the best fit for this feel. No need to change your board or fins. Only if you want a different day on the same board, fins are the easy way to play.",
        "twist_next": "For days when the waves are different, the {name}. {character}.",
        "twist_current": "You can steer your current {name} toward this feel with fins. If you switch boards, the first pick is the {primary}.",
        "twist_none": "If you already own a {name}, just changing fins can shift how it rides.",
        "language_hint": "Write your answer in English.",
        "err_empty": "Please describe your ride.",
        "err_too_long": "Please keep it under {n} characters.",
        "err_board": "Unknown board.",
        "err_fin": "Unknown fin setup.",
    },
    "zh-TW": {
        "feel_summary": "你這次乘浪的核心是{a}和{b}。正是這個組合，造就了你最舒服的那一刻。",
        "primary_reason": "{character}。舵：{fin_setup}。{fin_reason}。",
        "secondary_reason": "第二推薦是{name}。{character}。",
        "usage_note": "平常以{p}為主，當浪況或心情不同時，再換上{s}。",
        "twist_same": "你現在騎的{name}，就是最符合這個感覺的板。板和舵都不用換。只有想在同一塊板上換個心情時，再用舵玩點變化。",
        "twist_next": "如果想為浪況不同的日子多準備一塊，可以考慮{name}。{character}。",
        "twist_current": "就算維持現在的{name}，也能靠換舵靠近這個感覺。如果要換板，第一推薦是{primary}。",
        "twist_none": "如果你已經有{name}，光是換舵就能讓乘感有所變化。",
        "language_hint": "請用繁體中文(台灣用語)回答。",
        "err_empty": "請描述你的乘浪經驗。",
        "err_too_long": "請在 {n} 個字以內描述。",
        "err_board": "未知的板型。",
        "err_fin": "未知的舵設定。",
    },
}


def message(lang: str, key: str, **kwargs) -> str | None:
    """日本語(既定)のときは None を返す。呼び出し側は日本語の文面を使う。"""
    if lang == DEFAULT_LANG:
        return None
    return MESSAGES[lang][key].format(**kwargs)


def axis_label(key: str, lang: str = DEFAULT_LANG) -> str:
    from .axes import AXIS_INFO

    if lang == DEFAULT_LANG:
        return AXIS_INFO[key]["label"]
    return AXIS_LABELS[lang][key]


@lru_cache(maxsize=None)
def _board_texts(lang: str) -> dict:
    path = I18N_DIR / f"boards.{lang}.json"
    if not path.exists():
        return {}
    return json.loads(path.read_text(encoding="utf-8"))


def board_text(board: Board, lang: str = DEFAULT_LANG) -> dict[str, str]:
    """板の名前・性格・フィンの説明を、指定の言語で返す(翻訳がなければ日本語)。"""
    base = {
        "name": board.name, "character": board.character,
        "fin_setup": board.fin_setup, "fin_reason": board.fin_reason,
    }
    if lang == DEFAULT_LANG:
        return base
    tr = _board_texts(lang).get(board.id, {})
    return {k: tr.get(k, v) for k, v in base.items()}


def fin_option_text(board: Board, option: dict, lang: str = DEFAULT_LANG) -> tuple[str, str]:
    """fin_options の1件の (setup, note) を指定の言語で返す。"""
    if lang == DEFAULT_LANG:
        return option["setup"], option["note"]
    tr = _board_texts(lang).get(board.id, {}).get("fin_options", {}).get(option["key"], {})
    return tr.get("setup", option["setup"]), tr.get("note", option["note"])


def fin_label(key: str, lang: str = DEFAULT_LANG) -> str:
    from .twist import FIN_LABELS as JA_FIN_LABELS

    if lang == DEFAULT_LANG:
        return JA_FIN_LABELS[key]
    return FIN_LABELS[lang].get(key, JA_FIN_LABELS[key])


def localize_range(text: str, lang: str = DEFAULT_LANG) -> str:
    """寸法の「5'4"〜5'8"」の波ダッシュを、日本語以外では「–」にする。"""
    return text if lang == DEFAULT_LANG else text.replace("〜", "–")
