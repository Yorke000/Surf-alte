"""自由記述 → フィール軸ベクトルへの翻訳。

メイン入力は「波乗り体験の中で一番気持ちよかった瞬間」の自由記述。
LLM がそれをフィール6軸のベクトルに翻訳する。

オフライン(APIキーなし・テスト)用に、キーワードベースの簡易翻訳も用意する。
"""

from __future__ import annotations

import os

from .axes import AXIS_INFO, AXIS_KEYS
from .models import FeelVector, VocabEntry
from .textutil import ngram_overlap, term_hits

DEFAULT_MODEL = os.environ.get("SURF_FEEL_MODEL", "claude-opus-5-5")


def _axes_rubric() -> str:
    return "\n".join(
        f"- {k}({AXIS_INFO[k]['label']}): {AXIS_INFO[k]['description']}"
        for k in AXIS_KEYS
    )


TRANSLATE_SYSTEM = f"""あなたはサーフィンのフィーリングを言語化する専門家です。
ユーザーが語る「波乗りで一番気持ちよかった瞬間」の自由記述を読み、
その体験がどのフィール軸に根ざしているかを 0.0〜1.0 でスコアリングしてください。

フィール軸の定義:
{_axes_rubric()}

スコアリングの方針:
- 記述に明確に現れているフィールは 0.7 以上を付ける
- 記述と矛盾するフィール(例: 「何もしないのが最高」なら response)は 0.2 以下に抑える
- 言及がなく判断できない軸は 0.3〜0.5 の中庸に置く
- 「速さ」への言及は、掘れた波の縦の速さなら response、走り続ける速さなら glide に振り分ける
- 全軸を高くしない。体験の核になっている軸を際立たせる
"""


def translate_with_claude(text: str, model: str = DEFAULT_MODEL) -> FeelVector:
    """Claude API で自由記述をフィールベクトルに翻訳する。"""
    import anthropic

    client = anthropic.Anthropic()
    response = client.messages.parse(
        model=model,
        max_tokens=16000,
        system=TRANSLATE_SYSTEM,
        messages=[{"role": "user", "content": text}],
        output_format=FeelVector,
    )
    parsed = response.parsed_output
    if parsed is None:
        raise RuntimeError("フィール軸への翻訳結果を取得できませんでした")
    return parsed


# --- オフライン用の簡易翻訳(キーワード + 語彙辞書の文字n-gram近傍) ---

_KEYWORDS: dict[str, list[str]] = {
    "glide": ["滑り出", "走り続け", "走ってる", "走って", "グライド", "スピードに乗", "一掻き", "ひと掻き",
              "パドルが軽", "楽にパドル", "うねりから", "うねりをつかま", "伸びていく", "推進", "加速",
              "長く乗", "長い波", "乗りつな", "乗り継", "遠くのうねり", "沖で", "楽にテイクオフ",
              "浮力", "走り切", "セクションを抜け", "置いていかれず", "勝手に走", "前に出る", "走れ", "最後まで",
              "ロングライド", "浮遊感", "漂", "波を掴", "波をつかん", "波をつかめ", "波を捕ま", "波をつかま"],
    "flow": ["ターンがつなが", "ターンをつな", "途切れな", "線を描", "線がつなが", "線を引", "リズム",
             "流れるよう", "レールからレール", "連続", "つながる", "つないで", "弧を描", "カービング",
             "大きく曲が", "丸く", "流れ込", "次のターン", "回ターン", "ターンを決", "ターンをきめ",
             "ターンを重ね", "ターンを刻", "何回もターン", "ターンを入れ"],
    "hold": ["ハイライン", "レールが噛", "レールを入れ", "張り付", "安心感", "レールを差し", "噛んだ",
             "噛み", "ラインをキープ", "ラインを外さ", "ぶれな", "バタつかな", "ドロップ", "ボトムターン",
             "壁に", "一直線"],
    "loose": ["テールが抜け", "ドリフト", "ルース", "滑らせ", "流す", "流して", "レイバック", "遊び",
              "横に滑", "くるっと", "振り回", "テールを流", "フィンが抜け", "抜けて"],
    "response": ["キレ", "クイック", "縦に", "縦の", "リップ", "即座", "反応", "切り返し", "アクション",
                 "蹴った", "当て込", "エアー", "スプレー", "小刻み", "細かく", "鋭く", "返せ", "振って",
                 "パンプ", "カットバック", "向きを変え", "方向を変え"],
    "stillness": ["何もしな", "静か", "静けさ", "ゆっくり", "トリム", "任せ", "ただ立って", "ただ走",
                  "穏やか", "のんびり", "ゆったり", "動かなくて", "眺め", "音が消え", "ノーズ",
                  "ハングファイブ", "クロスステップ", "安定", "気楽", "楽に", "急がな", "急がず",
                  "波の力だけ", "浮遊感", "漂", "動かさず", "動かさな"],
}

# 語彙辞書との文字n-gram一致率がこの値以上なら「近い表現」とみなす
VOCAB_OVERLAP_MIN = 0.3
# キーワード由来のスコアと語彙辞書由来のスコアの混合比
VOCAB_BLEND = 0.4


def _keyword_scores(text: str) -> dict[str, float]:
    scores: dict[str, float] = {}
    for axis, words in _KEYWORDS.items():
        pos = neg = 0
        for w in words:
            p, n = term_hits(text, w)
            pos += p
            neg += n
        if pos:
            scores[axis] = min(1.0, 0.3 + 0.3 * pos)
        elif neg:
            scores[axis] = 0.05  # 明示的に退けられた軸
        else:
            scores[axis] = 0.2
    return scores


def _vocab_scores(text: str, vocab: list[VocabEntry]) -> dict[str, float] | None:
    """自由記述に近い語彙表現(文字n-gram)のフィールを加重平均する。"""
    scored = [(ngram_overlap(text, e.expression), e) for e in vocab]
    hits = sorted((t for t in scored if t[0] >= VOCAB_OVERLAP_MIN),
                  key=lambda t: t[0], reverse=True)[:3]
    if not hits:
        return None
    total = sum(w for w, _ in hits)
    return {
        k: sum(w * getattr(e.feel_axes, k) for w, e in hits) / total for k in AXIS_KEYS
    }


# 6軸の最大と最小の差がこれ未満なら「ほとんど読み取れなかった」とみなす
WEAK_SIGNAL_SPREAD = 0.1


def is_weak_signal(feel: FeelVector) -> bool:
    """フィールがほぼ平ら(文章から手がかりを読み取れなかった)かどうか。"""
    values = [getattr(feel, k) for k in AXIS_KEYS]
    return max(values) - min(values) < WEAK_SIGNAL_SPREAD


def translate_heuristic(text: str, vocab: list[VocabEntry] | None = None) -> FeelVector:
    """キーワード + 語彙辞書による簡易翻訳。テスト・オフライン動作用。

    語彙辞書が育つほど(蒸留・フィードバック)、オフライン翻訳の精度も上がる。
    """
    scores = _keyword_scores(text)
    if vocab:
        vs = _vocab_scores(text, vocab)
        if vs:
            scores = {
                k: (1 - VOCAB_BLEND) * scores[k] + VOCAB_BLEND * vs[k] for k in AXIS_KEYS
            }
    return FeelVector(**{k: round(min(1.0, max(0.0, v)), 3) for k, v in scores.items()})


def translate(
    text: str,
    offline: bool = False,
    model: str = DEFAULT_MODEL,
    vocab: list[VocabEntry] | None = None,
) -> FeelVector:
    if offline:
        return translate_heuristic(text, vocab=vocab)
    return translate_with_claude(text, model=model)
