"""提案精度の評価ハーネス(自己改善ループの物差し)。

data/eval_cases.json(+ フィードバック由来の data/eval_cases_feedback.json)の
各ケースについて、自由記述 → 翻訳 → マッチングを走らせ、
第1候補が accept に入っているか(top-1)、上位2件に入っているか(top-2)を測る。

使い方:
    surf-feel-eval                 # オフライン翻訳で dev/test/feedback を評価
    surf-feel-eval --online        # Claude API で翻訳(結果は保存して次回から使い回す)
    surf-feel-eval --cached        # 保存済みの Claude 翻訳で評価(API なし)
    surf-feel-eval --failures      # 外したケースを一覧表示
"""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import dataclass, field
from pathlib import Path

from .dictionary import DATA_DIR, Board, load_boards, load_vocab
from .match import rank_boards
from .models import FeelVector, RiderProfile, VocabEntry
from .translate import translate

EVAL_PATH = DATA_DIR / "eval_cases.json"
FEEDBACK_EVAL_PATH = DATA_DIR / "eval_cases_feedback.json"
# 公開版のフィードバック由来(split が public)。知らない人の文章なので git には入れない
PUBLIC_EVAL_PATH = DATA_DIR / "eval_cases_public.json"
# 英語・繁体字中国語の評価ケース(split が en / zh)
I18N_EVAL_PATH = DATA_DIR / "eval_cases_i18n.json"
# Claude 翻訳の結果(文章 → フィール)。一度払った翻訳を使い回し、API のない環境でも
# オンライン翻訳での精度を再現・チューニングできるようにコミットしておく
ONLINE_CACHE_PATH = DATA_DIR / "eval_feel_online.json"


def load_online_cache(path: Path | None = None) -> dict[str, FeelVector]:
    path = path or ONLINE_CACHE_PATH
    if not path.exists():
        return {}
    raw = json.loads(path.read_text(encoding="utf-8"))
    return {text: FeelVector(**feel) for text, feel in raw.get("feels", {}).items()}


def save_online_cache(cache: dict[str, FeelVector], model: str, path: Path | None = None) -> None:
    path = path or ONLINE_CACHE_PATH
    data = {
        "_note": "surf-feel-eval --online が保存する Claude 翻訳の結果。--cached で API なしに再評価できる",
        "model": model,
        "feels": {t: f.model_dump() for t, f in sorted(cache.items())},
    }
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def fill_online_cache(cases: list[dict], cache: dict[str, FeelVector]) -> int:
    """まだ翻訳していない文章だけ Claude で翻訳し、1件ごとに保存する。失敗しても途中まで残る。"""
    from .translate import DEFAULT_MODEL

    todo = [c["text"] for c in cases if c["text"] not in cache]
    todo = list(dict.fromkeys(todo))
    if not todo:
        return 0
    print(f"Claude で {len(todo)} 件を翻訳します({DEFAULT_MODEL}。1件あたり数秒〜十数秒)", file=sys.stderr)
    for i, text in enumerate(todo, 1):
        cache[text] = translate(text, offline=False)
        save_online_cache(cache, DEFAULT_MODEL)
        print(f"  [{i}/{len(todo)}] {text[:30]}", file=sys.stderr)
    return len(todo)


@dataclass
class CaseResult:
    case: dict
    ranked: list[str]
    feel: FeelVector

    @property
    def top1(self) -> bool:
        return self.ranked[0] in self.case["accept"]

    @property
    def top2(self) -> bool:
        return bool(set(self.ranked[:2]) & set(self.case["accept"]))


@dataclass
class Report:
    results: list[CaseResult] = field(default_factory=list)

    def split(self, name: str) -> list[CaseResult]:
        return [r for r in self.results if r.case.get("split") == name]

    @staticmethod
    def rate(rs: list[CaseResult], attr: str) -> float:
        return sum(getattr(r, attr) for r in rs) / len(rs) if rs else 0.0

    def summary(self) -> dict[str, dict[str, float]]:
        out = {}
        for name in ("dev", "test", "feedback", "public", "en", "zh"):
            rs = self.split(name)
            if rs:
                out[name] = {
                    "n": len(rs),
                    "top1": round(self.rate(rs, "top1"), 3),
                    "top2": round(self.rate(rs, "top2"), 3),
                }
        out["all"] = {
            "n": len(self.results),
            "top1": round(self.rate(self.results, "top1"), 3),
            "top2": round(self.rate(self.results, "top2"), 3),
        }
        return out


def load_cases(paths: list[Path] | None = None) -> list[dict]:
    paths = paths or [EVAL_PATH, FEEDBACK_EVAL_PATH, PUBLIC_EVAL_PATH, I18N_EVAL_PATH]
    cases: list[dict] = []
    for p in paths:
        if p.exists():
            cases.extend(json.loads(p.read_text(encoding="utf-8")).get("cases", []))
    return cases


def profile_of(case: dict) -> RiderProfile:
    return RiderProfile(
        weight_kg=float(case.get("weight", 65)),
        skill=case.get("skill", "intermediate"),
        wave_note=case.get("wave", ""),
        frequency=case.get("freq", "weekly"),
    )


def evaluate(
    cases: list[dict],
    boards: dict[str, Board] | None = None,
    vocab: list[VocabEntry] | None = None,
    offline: bool = True,
    feel_cache: dict[str, FeelVector] | None = None,
    **rank_kwargs,
) -> Report:
    """全ケースを評価する。feel_cache を渡すと翻訳結果を使い回す(API節約・チューニング用)。"""
    boards = boards if boards is not None else load_boards()
    vocab = vocab if vocab is not None else load_vocab()
    report = Report()
    for case in cases:
        key = case["text"]
        if feel_cache is not None and key in feel_cache:
            feel = feel_cache[key]
        else:
            feel = translate(case["text"], offline=offline, vocab=vocab)
            if feel_cache is not None:
                feel_cache[key] = feel
        profile = profile_of(case)
        ranked = rank_boards(
            feel, boards, vocab, profile=profile, text=case["text"], **rank_kwargs
        )
        report.results.append(CaseResult(case, [m.board_id for m in ranked], feel))
    return report


# --tune で探索するパラメータ空間(match.rank_boards の引数名と一致)
TUNE_GRID: dict[str, list[float]] = {
    "board_weight": [0.4, 0.5, 0.6, 0.7],
    "center": [0.0, 0.3, 0.4, 0.5],
    "wave_weight": [0.3, 0.6, 0.8],
    "hint_bonus": [0.0, 0.08, 0.15],
    "class_penalty": [0.3, 0.45, 0.6],
    "top_n_vocab": [3, 5, 10],
}


def tune(
    cases: list[dict],
    offline: bool = True,
    grid: dict[str, list[float]] | None = None,
    feel_cache: dict[str, FeelVector] | None = None,
) -> tuple[dict[str, float], Report, Report]:
    """dev split でグリッドサーチし、最良パラメータと (dev, test) のレポートを返す。

    スコアは top1 を主、top2 を従(同点の差を分ける)とする。
    test split は選択に使わず、最後に確認するだけ(過学習の検出用)。
    """
    import itertools

    grid = grid or TUNE_GRID
    boards, vocab = load_boards(), load_vocab()
    dev = [c for c in cases if c.get("split") in ("dev", "feedback", "public")]
    test = [c for c in cases if c.get("split") == "test"]
    cache: dict[str, FeelVector] = dict(feel_cache or {})
    from . import match as m

    defaults = {k: getattr(m, k.upper()) for k in grid}
    spans = {k: (max(v) - min(v)) or 1.0 for k, v in grid.items()}

    def distance(params: dict[str, float]) -> float:
        return sum(abs(params[k] - defaults[k]) / spans[k] for k in params)

    # 同点なら現行の既定値に近い組を選ぶ(効かない変更はしない)
    best: tuple[float, float, dict[str, float], Report] | None = None
    keys = list(grid)
    for values in itertools.product(*(grid[k] for k in keys)):
        params = dict(zip(keys, values))
        rep = evaluate(dev, boards, vocab, offline, cache, **params)
        score = Report.rate(rep.results, "top1") + 0.1 * Report.rate(rep.results, "top2")
        dist = distance(params)
        if best is None or score > best[0] + 1e-9 or (
            abs(score - best[0]) <= 1e-9 and dist < best[1]
        ):
            best = (score, dist, params, rep)
    assert best is not None
    test_rep = evaluate(test, boards, vocab, offline, cache, **best[2])
    return best[2], best[3], test_rep


def format_report(report: Report, boards: dict[str, Board], failures: bool) -> str:
    lines = ["━━━ 提案精度 ━━━"]
    for name, s in report.summary().items():
        lines.append(f"  {name:<9} n={s['n']:<3} top1={s['top1']:.0%}  top2={s['top2']:.0%}")
    if failures:
        lines.append("")
        lines.append("━━━ 外したケース ━━━")
        for r in report.results:
            if r.top1:
                continue
            got = " > ".join(boards[b].name for b in r.ranked[:3])
            want = " / ".join(boards[b].name if b in boards else b for b in r.case["accept"])
            mark = "△" if r.top2 else "×"
            lines.append(f"  {mark} [{r.case['id']}] {r.case['text'][:40]}")
            lines.append(f"      出力: {got}")
            lines.append(f"      正解: {want}")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="surf-feel-eval", description="提案精度を評価する")
    parser.add_argument("--online", action="store_true",
                        help="Claude API で翻訳する(結果は data/eval_feel_online.json に保存し、次回は使い回す)")
    parser.add_argument("--cached", action="store_true",
                        help="保存済みの Claude 翻訳だけで評価する(API を呼ばない。未翻訳のケースは除外)")
    parser.add_argument("--failures", action="store_true", help="外したケースを表示")
    parser.add_argument("--json", action="store_true", help="サマリーをJSONで出力")
    parser.add_argument("--tune", action="store_true",
                        help="dev でマッチングの重みをグリッドサーチし、test で確認する")
    args = parser.parse_args(argv)

    boards = load_boards()
    cases = load_cases()
    cache: dict[str, FeelVector] | None = None
    if args.online or args.cached:
        cache = load_online_cache()
        if args.online:
            from .credentials import has_credentials
            if not has_credentials():
                print("Claude API の認証情報(APIキー / ant auth login)が見つかりません。", file=sys.stderr)
                return 1
            fill_online_cache(cases, cache)
        else:
            missing = [c for c in cases if c["text"] not in cache]
            if missing:
                print(f"(未翻訳の {len(missing)} 件は除外して評価します)", file=sys.stderr)
            cases = [c for c in cases if c["text"] in cache]
    if args.tune:
        params, dev_rep, test_rep = tune(cases, feel_cache=cache)
        print("最良パラメータ(dev):", json.dumps(params))
        for name, rep in (("dev", dev_rep), ("test", test_rep)):
            print(f"  {name:<5} top1={Report.rate(rep.results, 'top1'):.0%}"
                  f"  top2={Report.rate(rep.results, 'top2'):.0%}")
        print("採用するなら src/surf_feel/match.py の定数を更新してください。")
        return 0
    report = evaluate(cases, boards=boards, offline=cache is None, feel_cache=cache)
    if args.json:
        print(json.dumps(report.summary(), ensure_ascii=False, indent=2))
    else:
        print(format_report(report, boards, args.failures))
    return 0


if __name__ == "__main__":
    sys.exit(main())
