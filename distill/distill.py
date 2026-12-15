"""蒸留バッチ処理(Phase 1 の中核)。

収集済みテキスト(distill/raw/*.txt)をチャンク分割し、Claude API の
バッチ処理でフィール語彙を抽出、data/vocab_distilled.json に蓄積する。

RAGではない: 元テキストは辞書に入らない。抽出時に言い換えられた語彙
+フィール軸スコア+ボード特性のみが残り、元ソースは --purge-raw で破棄できる。

使い方:
    python distill/distill.py estimate        # チャンク数と概算コストを表示(API不要)
    python distill/distill.py submit          # バッチ投入(batch_id が表示される)
    python distill/distill.py collect              # 直前に投入したバッチを回収→辞書へマージ
    python distill/distill.py collect --purge-raw  # 回収後に元ソースを破棄
    python distill/distill.py collect <batch_id>   # バッチを指定して回収
    python distill/distill.py run --sync      # バッチを使わず逐次実行(少量向け・即時)
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path

import anthropic
from anthropic.types.message_create_params import MessageCreateParamsNonStreaming
from anthropic.types.messages.batch_create_params import Request

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from prompts import BOARD_IDS, EXTRACT_SCHEMA, EXTRACT_SYSTEM, extract_user_prompt  # noqa: E402
from surf_feel.models import VocabEntry  # noqa: E402

DISTILL_DIR = Path(__file__).resolve().parent
RAW_DIR = DISTILL_DIR / "raw"
DATA_DIR = DISTILL_DIR.parent / "data"
DISTILLED_PATH = DATA_DIR / "vocab_distilled.json"
# submit したバッチIDを覚えておき、collect で番号を省略できるようにする
LAST_BATCH_PATH = DISTILL_DIR / ".last_batch"

MODEL = os.environ.get("SURF_FEEL_MODEL", "claude-opus-5-5")
# Opus 5.5 は常に思考してから答える(思考も max_tokens に含まれる)ので余裕を持たせる
MAX_TOKENS = 16000
EFFORT = os.environ.get("SURF_FEEL_EFFORT", "medium")
CHUNK_CHARS = 6000
CHUNK_OVERLAP = 400


def to_entry(raw: dict, chunk_id: str) -> VocabEntry | None:
    """抽出結果1件を VocabEntry に。ボードIDが1つもないものは捨てる(マッチングに効かないため)。"""
    ids = [b for b in raw.pop("board_ids", []) if b in BOARD_IDS]
    traits = ids + [t for t in raw.get("board_traits", []) if t not in ids]
    if not ids:
        return None
    raw["board_traits"] = traits
    raw.setdefault("source", chunk_id)
    return VocabEntry(**raw)


def chunk_text(text: str, size: int = CHUNK_CHARS, overlap: int = CHUNK_OVERLAP) -> list[str]:
    chunks = []
    start = 0
    while start < len(text):
        chunks.append(text[start : start + size])
        start += size - overlap
    return chunks


def build_requests() -> list[Request]:
    requests: list[Request] = []
    for txt in sorted(RAW_DIR.glob("*.txt")):
        for i, chunk in enumerate(chunk_text(txt.read_text(encoding="utf-8"))):
            chunk_id = f"{txt.stem}-{i:03d}"
            requests.append(
                Request(
                    custom_id=chunk_id,
                    params=MessageCreateParamsNonStreaming(
                        model=MODEL,
                        max_tokens=MAX_TOKENS,
                        system=EXTRACT_SYSTEM,
                        messages=[
                            {"role": "user", "content": extract_user_prompt(chunk_id, chunk)}
                        ],
                        output_config={
                            "effort": EFFORT,
                            "format": {"type": "json_schema", "schema": EXTRACT_SCHEMA},
                        },
                    ),
                )
            )
    return requests


# 概算用の価格 (USD per 1M tokens)。バッチAPIは50%オフ
PRICES = {
    "claude-opus-5-5": (4.0, 20.0),
    "claude-sonnet-5-5": (2.0, 10.0),
    "claude-haiku-5-5": (0.10, 0.50),
    "claude-opus-4-8": (5.0, 25.0),
}
# 思考トークンの分だけ出力が増える目安(effort=medium)
THINKING_OVERHEAD = 1.5


def iter_chunks() -> list[tuple[str, str]]:
    """(chunk_id, text) のリストを返す。"""
    out: list[tuple[str, str]] = []
    for txt in sorted(RAW_DIR.glob("*.txt")):
        for i, chunk in enumerate(chunk_text(txt.read_text(encoding="utf-8"))):
            out.append((f"{txt.stem}-{i:03d}", chunk))
    return out


def approx_tokens(text: str) -> int:
    """英語はおおむね 4 文字 ≈ 1 トークン、日本語は 1 文字 ≈ 1 トークンとして概算する。"""
    ascii_chars = sum(1 for ch in text if ord(ch) < 128)
    return ascii_chars // 4 + (len(text) - ascii_chars)


def estimate() -> None:
    """API を呼ばずにチャンク数・トークン量・コストの概算を表示する。"""
    chunks = iter_chunks()
    if not chunks:
        print("distill/raw/ に .txt がありません。先に fetch_subtitles.py を実行してください。")
        sys.exit(1)
    system_tokens = len(EXTRACT_SYSTEM) // 3  # 日本語プロンプトは文字あたり重め
    in_tokens = sum(approx_tokens(c) + system_tokens for _, c in chunks)
    out_tokens = int(len(chunks) * 800 * THINKING_OVERHEAD)  # 抽出JSON + 思考の目安

    files = len(set(cid.rsplit("-", 1)[0] for cid, _ in chunks))
    print(f"ソース: {files} ファイル / {len(chunks)} チャンク")
    print(f"概算トークン: 入力 ≈ {in_tokens:,} / 出力 ≈ {out_tokens:,}(思考込みの目安)")
    print()
    print(f"{'モデル':<20} {'バッチ(50%オフ)':>16} {'逐次(通常価格)':>16}")
    for model, (pin, pout) in PRICES.items():
        full = (in_tokens * pin + out_tokens * pout) / 1e6
        print(f"{model:<20} {'$%.2f' % (full / 2):>16} {'$%.2f' % full:>16}")
    print(f"\n現在のモデル設定: {MODEL} / effort={EFFORT}(SURF_FEEL_MODEL / SURF_FEEL_EFFORT で変更可)")


def run_sync(purge_raw: bool = False) -> None:
    """バッチAPIを使わず逐次実行する。少量チャンク向け(結果が即時に得られる)。"""
    chunks = iter_chunks()
    if not chunks:
        print("distill/raw/ に .txt がありません。先に fetch_subtitles.py を実行してください。")
        sys.exit(1)
    client = anthropic.Anthropic()
    new_entries: list[VocabEntry] = []
    errors = 0
    for n, (chunk_id, chunk) in enumerate(chunks, 1):
        print(f"[{n}/{len(chunks)}] {chunk_id} ...", end=" ", flush=True)
        try:
            response = client.messages.create(
                model=MODEL,
                max_tokens=MAX_TOKENS,
                system=EXTRACT_SYSTEM,
                messages=[{"role": "user", "content": extract_user_prompt(chunk_id, chunk)}],
                output_config={
                    "effort": EFFORT,
                    "format": {"type": "json_schema", "schema": EXTRACT_SCHEMA},
                },
            )
            if response.stop_reason in ("refusal", "max_tokens"):
                raise RuntimeError(f"stop_reason={response.stop_reason}")
            text = next((b.text for b in response.content if b.type == "text"), "")
            payload = json.loads(text)
            got = 0
            for e in payload.get("entries", []):
                entry = to_entry(e, chunk_id)
                if entry:
                    new_entries.append(entry)
                    got += 1
            print(f"{got} 語彙")
        except Exception as exc:
            print(f"失敗 ({type(exc).__name__})")
            errors += 1
    merge_into_dictionary(new_entries)
    print(f"\n抽出 {len(new_entries)} 語彙 / エラー {errors} 件 → {DISTILLED_PATH}")
    if purge_raw:
        removed = 0
        for f in RAW_DIR.glob("*"):
            f.unlink()
            removed += 1
        print(f"元ソースを破棄しました({removed} ファイル)")


def submit() -> None:
    requests = build_requests()
    if not requests:
        print("distill/raw/ に .txt がありません。先に fetch_subtitles.py を実行してください。")
        sys.exit(1)
    client = anthropic.Anthropic()
    batch = client.messages.batches.create(requests=requests)
    LAST_BATCH_PATH.write_text(batch.id, encoding="utf-8")
    print(f"バッチ投入完了: {batch.id}({len(requests)} チャンク)")
    print("回収コマンド: python distill/distill.py collect --purge-raw")


def resolve_batch_id(client: anthropic.Anthropic, batch_id: str | None) -> str:
    """番号の指定がなければ、直前に submit したバッチ(なければ最新のバッチ)を使う。"""
    if batch_id:
        return batch_id
    if LAST_BATCH_PATH.exists():
        found = LAST_BATCH_PATH.read_text(encoding="utf-8").strip()
        print(f"直前に投入したバッチを回収します: {found}")
        return found
    latest = next(iter(client.messages.batches.list(limit=1)), None)
    if latest is None:
        print("回収できるバッチがありません。先に submit を実行してください。")
        sys.exit(1)
    print(f"最新のバッチを回収します: {latest.id}")
    return latest.id


def collect(batch_id: str | None, purge_raw: bool = False, wait: bool = True) -> None:
    client = anthropic.Anthropic()
    batch_id = resolve_batch_id(client, batch_id)

    if wait:
        while True:
            batch = client.messages.batches.retrieve(batch_id)
            if batch.processing_status == "ended":
                break
            counts = batch.request_counts
            print(f"処理中… succeeded={counts.succeeded} processing={counts.processing}")
            time.sleep(30)

    new_entries: list[VocabEntry] = []
    errors = 0
    for result in client.messages.batches.results(batch_id):
        if result.result.type != "succeeded":
            errors += 1
            continue
        msg = result.result.message
        if msg.stop_reason in ("refusal", "max_tokens"):
            print(f"[warn] {result.custom_id}: stop_reason={msg.stop_reason}", file=sys.stderr)
            errors += 1
            continue
        text = next((b.text for b in msg.content if b.type == "text"), "")
        try:
            payload = json.loads(text)
            for e in payload.get("entries", []):
                entry = to_entry(e, result.custom_id)
                if entry:
                    new_entries.append(entry)
        except (json.JSONDecodeError, ValueError) as exc:
            print(f"[warn] {result.custom_id}: パース失敗 ({exc})", file=sys.stderr)
            errors += 1

    merge_into_dictionary(new_entries)
    print(f"抽出 {len(new_entries)} 語彙 / エラー {errors} 件 → {DISTILLED_PATH}")

    if purge_raw:
        removed = 0
        for f in RAW_DIR.glob("*"):
            f.unlink()
            removed += 1
        print(f"元ソースを破棄しました({removed} ファイル)")


def merge_into_dictionary(new_entries: list[VocabEntry]) -> None:
    """表現をキーに重複排除しつつ vocab_distilled.json へマージする。"""
    existing: dict[str, dict] = {}
    if DISTILLED_PATH.exists():
        for e in json.loads(DISTILLED_PATH.read_text(encoding="utf-8")).get("entries", []):
            existing[e["expression"]] = e
    for entry in new_entries:
        existing[entry.expression] = entry.model_dump()
    DISTILLED_PATH.write_text(
        json.dumps({"entries": list(existing.values())}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


def main() -> int:
    parser = argparse.ArgumentParser(description="フィール語彙の蒸留バッチ処理")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("estimate", help="チャンク数と概算コストを表示する(API不要)")
    sub.add_parser("submit", help="raw/*.txt をチャンク分割してバッチ投入する")
    p_collect = sub.add_parser("collect", help="バッチ結果を回収して辞書にマージする")
    p_collect.add_argument("batch_id", nargs="?",
                           help="省略すると直前に submit したバッチ")
    p_collect.add_argument("--purge-raw", action="store_true", help="回収後に元ソースを削除する")
    p_collect.add_argument("--no-wait", action="store_true", help="完了待ちをしない")
    p_run = sub.add_parser("run", help="バッチを使わず逐次実行する(少量向け・即時)")
    p_run.add_argument("--sync", action="store_true", help="(明示フラグ)逐次実行を確認する")
    p_run.add_argument("--purge-raw", action="store_true", help="完了後に元ソースを削除する")
    args = parser.parse_args()

    if args.command == "estimate":
        estimate()
    elif args.command == "submit":
        submit()
    elif args.command == "run":
        run_sync(purge_raw=args.purge_raw)
    else:
        collect(args.batch_id, purge_raw=args.purge_raw, wait=not args.no_wait)
    return 0


if __name__ == "__main__":
    sys.exit(main())
