"""フィードバックからの自己改善(surf-feel-learn)。

Webフォームの「この提案、しっくりきましたか？」で集まった
data/feedback/feedback.jsonl を読み、次の3つを行う。

1. 評価ケース化: 正解が分かるフィードバックを data/eval_cases_feedback.json に書き出す
   - 実際の板(actual_board)が選ばれていれば、それを正解にする
   - 「第1候補がしっくり」なら第1候補、「第2候補の方が近い」なら第2候補を正解にする
   - 「どちらも違う」で実際の板が不明なものは、正解が分からないので要確認リストに回す
2. ボードのフィール補正: 正解ボードごとに、そのボードを選んだ人のフィールの平均へ
   ボードのフィールプロファイルを少しだけ寄せた候補を作る
3. 採用判定: 候補で dev / test / feedback を評価し、どの split も悪化せず、
   全体が改善したときだけ data/learned_boards.json に保存する(--dry-run なら保存しない)

使い方:
    surf-feel-learn            # 学習して、良くなれば採用
    surf-feel-learn --dry-run  # 何が起きるかだけ表示
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from pathlib import Path

from .axes import AXIS_KEYS
from .dictionary import LEARNED_PATH, Board, load_boards, load_vocab
from .evaluate import (
    EVAL_PATH, FEEDBACK_EVAL_PATH, PUBLIC_EVAL_PATH, Report, evaluate, load_online_cache,
    save_online_cache,
)
from .models import FeelVector
from .translate import translate_heuristic
from .dictionary import DATA_DIR
from .public import PUBLIC_FEEDBACK_DIR
from .web import FEEDBACK_PATH

# 公開版のフィードバック(非公開リポジトリから取り込んだもの。git には入れない)
PUBLIC_DIR = DATA_DIR.parent / PUBLIC_FEEDBACK_DIR

# ボードのフィールを、ユーザー平均へどれだけ寄せるか
LEARNING_RATE = 0.3
# この件数以上の正解フィードバックが集まったボードだけ補正する
MIN_SAMPLES = 3


def load_feedback(path: Path = FEEDBACK_PATH, public_dir: Path | None = PUBLIC_DIR) -> list[dict]:
    """手元の feedback.jsonl と、公開版のフィードバック(1件1ファイル)を時刻順に読む。"""
    rows = []
    if path.exists():
        for line in path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line:
                rows.append(json.loads(line))
    if public_dir is not None and public_dir.exists():
        for f in sorted(public_dir.glob("*.json")):
            rows.append(json.loads(f.read_text(encoding="utf-8")))
    rows.sort(key=lambda r: r.get("ts", ""))
    return rows


def label_of(fb: dict) -> str | None:
    """フィードバック1件の正解ボードID。分からなければ None。"""
    if fb.get("actual_board"):
        return fb["actual_board"]
    if fb.get("verdict") == "good":
        return fb.get("primary")
    if fb.get("verdict") == "partial":
        return fb.get("secondary")
    return None


def accepted_of(fb: dict) -> list[str]:
    """評価ケースで正解とみなす板。乗っていた板に加えて、本人が認めた提案も正解にする。

    「実際の板」はその日乗っていた板で、提案が別の板でも「しっくりきた」なら
    その提案も外れではない(例: 腰の波でショートに乗っていた人に小波用ハイブリッド → good)。
    """
    accept = []
    if fb.get("actual_board"):
        accept.append(fb["actual_board"])
    endorsed = {"good": fb.get("primary"), "partial": fb.get("secondary")}.get(fb.get("verdict"))
    if endorsed and endorsed not in accept:
        accept.append(endorsed)
    return accept


def is_public(fb: dict) -> bool:
    """公開版で集めた(知らない人の)フィードバックかどうか。"""
    return fb.get("source") == "public"


def feedback_to_cases(rows: list[dict], split: str = "feedback", prefix: str = "fb") -> list[dict]:
    cases = []
    for i, fb in enumerate(rows):
        accept = accepted_of(fb)
        if not accept or fb.get("example"):  # 例文をそのまま使ったものは本人の言葉ではない
            continue
        case = {
            "id": f"{prefix}{i + 1:03d}",
            "split": split,
            "text": fb["text"],
            "accept": accept,
            "skill": fb.get("skill", "intermediate"),
            "weight": fb.get("weight", 65),
            "freq": fb.get("freq", "weekly"),
        }
        if fb.get("wave"):
            case["wave"] = fb["wave"]
        cases.append(case)
    return cases


def _feel_of(fb: dict, vocab) -> FeelVector:
    """記録されたフィール(オンライン翻訳ならClaudeの結果)を優先し、なければ再翻訳。"""
    feel = fb.get("feel") or {}
    if all(k in feel for k in AXIS_KEYS):
        return FeelVector(**{k: feel[k] for k in AXIS_KEYS})
    return translate_heuristic(fb["text"], vocab=vocab)


def add_online_feels(rows: list[dict], cache: dict[str, FeelVector]) -> int:
    """Claude 翻訳で提案したときのフィールを、評価用の保存結果に足す(API を呼ばずに済む)。"""
    added = 0
    for fb in rows:
        feel = fb.get("feel") or {}
        if is_public(fb):  # 保存結果は git に入るので、公開版の文章は入れない
            continue
        if fb.get("offline") or fb["text"] in cache or not all(k in feel for k in AXIS_KEYS):
            continue
        cache[fb["text"]] = FeelVector(**{k: feel[k] for k in AXIS_KEYS})
        added += 1
    return added


def propose_board_feels(
    rows: list[dict], boards: dict[str, Board], vocab,
    lr: float = LEARNING_RATE, min_samples: int = MIN_SAMPLES,
) -> dict[str, dict[str, float]]:
    """ボードごとに、正解フィードバックのフィール平均へ寄せた新しいフィールを返す。"""
    groups: dict[str, list[FeelVector]] = {}
    for fb in rows:
        label = label_of(fb)
        if label in boards:
            groups.setdefault(label, []).append(_feel_of(fb, vocab))
    proposals = {}
    for bid, feels in groups.items():
        if len(feels) < min_samples:
            continue
        cur = boards[bid].feel
        new = {}
        for k in AXIS_KEYS:
            mean = sum(getattr(f, k) for f in feels) / len(feels)
            new[k] = round(getattr(cur, k) + lr * (mean - getattr(cur, k)), 3)
        proposals[bid] = new
    return proposals


def _summary(rep: Report) -> dict[str, float]:
    return {name: s["top1"] for name, s in rep.summary().items()}


def confusion(rows: list[dict], boards: dict[str, Board]) -> list[tuple[str, int]]:
    """よく外す組み合わせ(提案 → 実際)を多い順に。"""
    c: Counter[str] = Counter()
    for fb in rows:
        label = label_of(fb)
        if label and fb.get("primary") not in accepted_of(fb):
            got = boards[fb["primary"]].name if fb.get("primary") in boards else fb.get("primary")
            want = boards[label].name if label in boards else label
            c[f"{got} → {want}"] += 1
    return c.most_common(5)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="surf-feel-learn",
                                     description="フィードバックから提案ロジックを改善する")
    parser.add_argument("--dry-run", action="store_true", help="保存せずに結果だけ表示")
    parser.add_argument("--feedback", type=Path, default=FEEDBACK_PATH)
    args = parser.parse_args(argv)

    rows = load_feedback(args.feedback)
    if not rows:
        print(f"フィードバックがまだありません({args.feedback})。")
        print("surf-feel-web で提案を出し、「この提案、しっくりきましたか？」に答えてください。")
        return 0

    verdicts = Counter(fb.get("verdict") for fb in rows)
    print(f"━━━ フィードバック {len(rows)} 件 ━━━")
    print(f"  第1候補がしっくり: {verdicts['good']}  第2候補の方が近い: {verdicts['partial']}"
          f"  どちらも違う: {verdicts['bad']}")

    current = load_boards()  # 既存の学習結果を含む
    vocab = load_vocab()

    own = [fb for fb in rows if not is_public(fb)]
    public = [fb for fb in rows if is_public(fb)]
    cases_own = feedback_to_cases(own)
    cases_public = feedback_to_cases(public, split="public", prefix="pub")
    cases_fb = cases_own + cases_public
    unknown = [fb for fb in rows if label_of(fb) is None]
    if not args.dry_run:
        FEEDBACK_EVAL_PATH.write_text(
            json.dumps({"_note": "surf-feel-learn が feedback.jsonl から自動生成", "cases": cases_own},
                       ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        if public:  # 知らない人の文章を含むので、git に入れないファイルへ
            PUBLIC_EVAL_PATH.write_text(
                json.dumps({"_note": "surf-feel-learn が公開版のフィードバックから自動生成。"
                                     "git には入れない", "cases": cases_public},
                           ensure_ascii=False, indent=2) + "\n",
                encoding="utf-8",
            )
        elif PUBLIC_EVAL_PATH.exists():
            PUBLIC_EVAL_PATH.unlink()
    cache = load_online_cache()
    if add_online_feels(rows, cache) and not args.dry_run:
        from .translate import DEFAULT_MODEL
        save_online_cache(cache, DEFAULT_MODEL)
    dest = "(--dry-run のため未保存)" if args.dry_run else f"→ {FEEDBACK_EVAL_PATH.name}"
    print(f"  内訳: 自分 {len(own)} 件 / 公開版 {len(public)} 件")
    print(f"  正解つきの評価ケース: {len(cases_fb)} 件 {dest}")

    pairs = confusion(rows, current)
    if pairs:
        print("\n━━━ よく外している組み合わせ(提案 → 実際) ━━━")
        for pair, n in pairs:
            print(f"  {n}件  {pair}")

    base_cases = json.loads(EVAL_PATH.read_text(encoding="utf-8"))["cases"]
    all_cases = base_cases + cases_fb
    before = _summary(evaluate(all_cases, boards=current, vocab=vocab))

    proposals = propose_board_feels(rows, current, vocab)
    print("\n━━━ ボードのフィール補正 ━━━")
    if not proposals:
        print(f"  まだ補正できるボードがありません(1ボードあたり {MIN_SAMPLES} 件以上の正解が必要)")
    else:
        candidate = load_boards()
        for bid, feel in proposals.items():
            candidate[bid].feel = FeelVector(**feel)
        after = _summary(evaluate(all_cases, boards=candidate, vocab=vocab))
        print(f"  対象: {', '.join(current[b].name for b in proposals)}")
        for name in before:
            print(f"  {name:<9} top1 {before[name]:.0%} → {after.get(name, 0):.0%}")
        no_worse = all(after.get(k, 0) >= v - 1e-9 for k, v in before.items())
        improved = after["all"] > before["all"] + 1e-9
        if no_worse and improved:
            if args.dry_run:
                print("  → 改善するので採用対象です(--dry-run のため保存していません)")
            else:
                learned = {"feel": {}}
                if LEARNED_PATH.exists():
                    learned = json.loads(LEARNED_PATH.read_text(encoding="utf-8"))
                learned.setdefault("feel", {}).update(proposals)
                learned["_note"] = "surf-feel-learn がフィードバックから学習したボードのフィール。boards.json より優先"
                LEARNED_PATH.write_text(json.dumps(learned, ensure_ascii=False, indent=2) + "\n",
                                        encoding="utf-8")
                print(f"  → 採用しました({LEARNED_PATH.name}。消せば元の boards.json の値に戻ります)")
        else:
            print("  → 悪化する split があるか改善しないため、採用しませんでした")

    if unknown:
        print(f"\n━━━ 要確認: 正解が分からないフィードバック {len(unknown)} 件 ━━━")
        print("  「どちらも違う」で実際の板が未選択のもの。コメントを見て、合う板やボード種類の")
        print("  不足がないか確認してください(新しいボードタイプが必要なサインかもしれません)。")
        for fb in unknown[-5:]:
            note = f" / コメント: {fb['comment']}" if fb.get("comment") else ""
            print(f"  - {fb['text'][:40]}{note}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
