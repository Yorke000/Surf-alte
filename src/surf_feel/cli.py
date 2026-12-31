"""CLI エントリポイント。

使い方:
    surf-feel --text "頭サイズのハイラインをただ走ってるだけで最高だった" \\
              --weight 68 --skill intermediate --freq weekly

    surf-feel            # 対話モード
    surf-feel --offline  # APIキーなしで動かす(簡易翻訳+テンプレート生成)
    surf-feel --board midlength --fin 2+1   # いまの板とフィンを伝えると「一捻り」が具体的になる
"""

from __future__ import annotations

import argparse
import sys
import unicodedata

from .axes import AXIS_KEYS
from .credentials import has_credentials
from .dictionary import load_boards, load_vocab
from .i18n import (
    DEFAULT_LANG, LANGS, axis_label, board_text, detect_lang, localize_range, message,
)
from .match import rank_boards
from .models import Proposal, RiderProfile
from .propose import build_proposal
from .translate import translate
from .twist import FIN_LABELS


def _bar(value: float, width: int = 20) -> str:
    filled = round(value * width)
    return "█" * filled + "░" * (width - filled)


def _width(text: str) -> int:
    """画面に出るときの幅(全角は2桁)を数える。"""
    return sum(2 if unicodedata.east_asian_width(c) in "WF" else 1 for c in text)


def _pad(text: str, columns: int) -> str:
    return text + " " * max(0, columns - _width(text))


def _row(label: str, value: str) -> str:
    return f"  {_pad(label, 12)}: {value}"


def render(proposal: Proposal, boards, lang: str = DEFAULT_LANG) -> str:
    def t(key: str, ja: str, **kwargs) -> str:
        m = message(lang, key, **kwargs)
        if m:
            return m
        return ja.format(**kwargs) if kwargs else ja

    p = boards[proposal.primary_board_id]
    s = boards[proposal.secondary_board_id]
    p_name = board_text(p, lang)["name"]
    s_name = board_text(s, lang)["name"]
    d = proposal.dimensions
    sep = "・" if lang == DEFAULT_LANG else ", "

    lines = []
    lines.append("")
    lines.append(f"━━━ {t('cli_feel_title', 'あなたのフィール')} ━━━")
    for k in AXIS_KEYS:
        v = getattr(proposal.feel_vector, k)
        lines.append(f"  {_pad(axis_label(k, lang), 12)} {_bar(v)} {v:.2f}")
    lines.append("")
    lines.append(proposal.feel_summary)
    lines.append("")
    lines.append(f"━━━ {t('cli_primary', '第1候補: {name}', name=p_name)} ━━━")
    lines.append(proposal.primary_reason)
    lines.append("")
    lines.append(_row(t("label_fin", "フィン"), proposal.fin_setup))
    lines.append(_row(
        t("label_volume", "推奨ボリューム"),
        localize_range(f"{d.volume_min_l}〜{d.volume_max_l} L", lang),
    ))
    lines.append(_row(t("label_length", "長さ"), localize_range(d.length_range, lang)))
    lines.append(_row(t("label_width", "幅"), localize_range(d.width_range, lang)))
    lines.append(_row(t("label_thickness", "厚み"), localize_range(d.thickness_range, lang)))
    lines.append("")
    lines.append(f"━━━ {t('cli_secondary', '第2候補: {name}', name=s_name)} ━━━")
    lines.append(proposal.secondary_reason)
    lines.append("")
    lines.append(f"━━━ {t('cli_usage', '使い分け')} ━━━")
    lines.append(proposal.usage_note)
    lines.append("")
    tw = proposal.twist
    if tw:
        lines.append(f"━━━ {t('cli_twist', '一捻り')} ━━━")
        lines.append(tw.headline)
        for idea in tw.fin_ideas:
            lean = f"(→ {sep.join(idea.leans)})" if idea.leans else ""
            lines.append(f"  {t('label_fin_idea', 'フィン')}: {idea.setup} {lean}")
            lines.append(f"    {idea.note}")
        if tw.next_board:
            lines.append(f"  {t('label_next_board', '次の一本')}: {tw.next_board.note}")
        lines.append("")
    return "\n".join(lines)


def _interactive_input() -> tuple[str, RiderProfile]:
    print("波乗り体験の中で「一番気持ちよかった瞬間」を、思い出せる限り自由に書いてください。")
    print("(波のサイズ、何をしていたか、どこが気持ちよかったか…)\n")
    text = input("> ").strip()
    if not text:
        print("入力が空です。", file=sys.stderr)
        sys.exit(1)

    print("\n-- 以下は補正用の補助入力です(Enter でデフォルト) --")
    weight = input("体重 kg [65]: ").strip() or "65"
    skill = input("スキル beginner/intermediate/advanced [intermediate]: ").strip() or "intermediate"
    wave = input("ホームポイントの波質・サイズ(自由記述、省略可): ").strip()
    freq = input("入水頻度 weekly/monthly/rarely [weekly]: ").strip() or "weekly"

    profile = RiderProfile(
        weight_kg=float(weight), skill=skill, wave_note=wave, frequency=freq
    )
    return text, profile


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="surf-feel",
        description="言語化できないフィーリングを言語化し、それに合うボードを提案する",
    )
    parser.add_argument("--text", help="一番気持ちよかった瞬間の自由記述")
    parser.add_argument("--weight", type=float, default=65.0, help="体重 kg")
    parser.add_argument(
        "--skill", choices=["beginner", "intermediate", "advanced"], default="intermediate"
    )
    parser.add_argument("--wave", default="", help="ホームポイントの波質(自由記述)")
    parser.add_argument(
        "--freq", choices=["weekly", "monthly", "rarely"], default="weekly", help="入水頻度"
    )
    parser.add_argument("--board", choices=sorted(load_boards()), help="いま乗っている板の種類(任意)")
    parser.add_argument("--fin", choices=sorted(FIN_LABELS), help="いまのフィンセッティング(任意)")
    parser.add_argument(
        "--offline", action="store_true",
        help="Claude API を使わずに動かす(簡易翻訳+テンプレート生成)",
    )
    parser.add_argument(
        "--lang", choices=["auto", *LANGS], default="auto",
        help="出力の言語。auto は自由記述の言語に合わせる(既定)",
    )
    args = parser.parse_args(argv)

    if args.text:
        text = args.text
        profile = RiderProfile(
            weight_kg=args.weight, skill=args.skill,
            wave_note=args.wave, frequency=args.freq,
        )
    else:
        text, profile = _interactive_input()

    offline = args.offline
    if not offline and not has_credentials():
        print("(Claude API の認証情報(APIキー / ant auth login)が見つからないため --offline モードで実行します)\n", file=sys.stderr)
        offline = True

    boards = load_boards()
    vocab = load_vocab()

    lang = args.lang if args.lang != "auto" else detect_lang(text)

    feel = translate(text, offline=offline, vocab=vocab)
    ranked = rank_boards(feel, boards, vocab, profile=profile, text=text)
    proposal = build_proposal(
        text, feel, ranked, boards, profile, offline=offline,
        current_board=args.board, current_fin=args.fin, lang=lang,
    )
    print(render(proposal, boards, lang))
    return 0


if __name__ == "__main__":
    sys.exit(main())
