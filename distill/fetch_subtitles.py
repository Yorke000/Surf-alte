"""YouTube 字幕の収集(Phase 1 のコーパス入口)。

yt-dlp で字幕(自動生成含む)をテキストとして distill/raw/ に保存する。
raw/ は .gitignore 済み — 元ソースは蒸留後に破棄する設計。

使い方:
    python distill/fetch_subtitles.py "https://www.youtube.com/watch?v=..."
    python distill/fetch_subtitles.py --channel "https://www.youtube.com/@needessentials./videos" --limit 20
    python distill/fetch_subtitles.py --sources distill/sources.txt   # リストの検索ワード・URLを全部
"""

from __future__ import annotations

import argparse
import re
import subprocess
import sys
from pathlib import Path

DISTILL_DIR = Path(__file__).resolve().parent
RAW_DIR = DISTILL_DIR / "raw"
# 取得済みの動画ID(yt-dlp の download archive)。同じ動画を二度蒸留しないためにコミットしておく
ARCHIVE_PATH = DISTILL_DIR / "archive.txt"
# 短すぎる動画(Shorts)と長すぎる動画(配信・Vlog)はフィールの密度が低いので除く
DURATION_FILTER = "duration >= 120 & duration <= 2400"


def parse_sources(path: Path) -> list[tuple[str, int, str]]:
    """sources.txt を (言語, 本数, URLまたは検索ワード) のリストにする。"""
    out = []
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        parts = [p.strip() for p in line.split("|")]
        if len(parts) != 3 or not parts[1].isdigit():
            raise ValueError(f"sources の書式が不正です: {line}")
        out.append((parts[0], int(parts[1]), parts[2]))
    return out


def to_target(query_or_url: str, limit: int) -> str:
    """URL はそのまま、検索ワードは yt-dlp の ytsearchN: 形式にする。"""
    if query_or_url.startswith(("http://", "https://")):
        return query_or_url
    return f"ytsearch{limit}:{query_or_url}"


def fetch(
    url: str, limit: int | None = None, lang: str = "en.*", cookies_from_browser: str | None = None
) -> None:
    RAW_DIR.mkdir(parents=True, exist_ok=True)
    cmd = [
        "yt-dlp",
        "--skip-download",
        "--ignore-errors",  # 1本失敗しても残りの動画は取りにいく
        "--write-auto-subs",
        "--write-subs",
        "--sub-langs", lang,
        # 変換(--convert-subs)は ffmpeg が必要なので使わず、.vtt のまま保存して自前でテキスト化する
        "-o", str(RAW_DIR / "%(id)s.%(ext)s"),
        "--download-archive", str(ARCHIVE_PATH),
        "--force-write-archive",  # --skip-download でも取得済みとして記録する
        "--match-filters", DURATION_FILTER,
    ]
    if limit:
        cmd += ["--playlist-end", str(limit)]
    if cookies_from_browser:
        # ブラウザでログイン中の YouTube のセッションを使う(ボット判定・再読み込みエラー対策)
        cmd += ["--cookies-from-browser", cookies_from_browser]
    cmd.append(url)
    # --ignore-errors 時は一部失敗でも非0で終わるので、取れた分の変換に進む
    result = subprocess.run(cmd)
    if result.returncode != 0:
        print("一部の動画で字幕を取得できませんでした(取得できた分は続けて処理します)。\n"
              "  - 「Sign in to confirm you're not a bot」→ YouTube にボット扱いされています。"
              "このスクリプトに --cookies-from-browser chrome などを付けて再実行してください\n"
              "  - 「The page needs to be reloaded」→ yt-dlp が古い可能性。"
              "pip install -U \"yt-dlp[default]\" で更新してください\n"
              "  - 「There are no subtitles」→ その動画には指定の言語の字幕がありません(スキップでOK)",
              file=sys.stderr)


_VTT_HEADERS = ("WEBVTT", "Kind:", "Language:", "NOTE", "STYLE", "REGION")


def subs_to_text(path: Path) -> str:
    """SRT / VTT からタイムスタンプ・番号・タグ・重複行を除去してプレーンテキスト化する。"""
    lines: list[str] = []
    seen_recent: list[str] = []
    for line in path.read_text(encoding="utf-8", errors="ignore").splitlines():
        line = line.strip()
        if not line or line.isdigit() or "-->" in line or line.startswith(_VTT_HEADERS):
            continue
        line = re.sub(r"<[^>]+>", "", line)  # 自動字幕の単語タイミング・色タグを除去
        line = re.sub(r"\s+", " ", line).strip()
        # YouTube の自動字幕は直前の行を繰り返しながら流れるので、直近の行と同じなら捨てる
        if line and line not in seen_recent:
            lines.append(line)
            seen_recent = (seen_recent + [line])[-3:]
    return "\n".join(lines)


# 旧名(互換のため残す)
srt_to_text = subs_to_text


def convert_all() -> int:
    subs = sorted(list(RAW_DIR.glob("*.vtt")) + list(RAW_DIR.glob("*.srt")))
    # 1本の動画に en / en-US / en-orig など複数の字幕があるときは、一番長いものを使う
    best: dict[str, str] = {}
    for sub in subs:
        vid = sub.name.split(".")[0]  # 動画ID.en.vtt → 動画ID
        text = subs_to_text(sub)
        if len(text) > len(best.get(vid, "")):
            best[vid] = text
    count = 0
    for vid, text in best.items():
        txt = RAW_DIR / f"{vid}.txt"
        txt.write_text(text, encoding="utf-8")
        count += 1
        print(f"converted: {txt.name} ({len(text)} 文字)")
    if not subs:
        print("字幕ファイル(.vtt / .srt)が1つもダウンロードされていません。"
              "字幕のない動画(音楽だけの映像など)ばかりだった可能性があります。"
              "--limit を増やしてください。", file=sys.stderr)
    return count


def main() -> int:
    parser = argparse.ArgumentParser(description="YouTube字幕を収集してテキスト化する")
    parser.add_argument("url", nargs="?", help="動画またはチャンネル/プレイリストのURL")
    parser.add_argument("--channel", help="チャンネルURL(url の代わりに)")
    parser.add_argument("--sources", type=Path, help="収集元リスト(例: distill/sources.txt)")
    parser.add_argument("--limit", type=int, help="取得する動画数の上限")
    parser.add_argument("--lang", default="en.*",
                        help="字幕言語(yt-dlp の指定。default: en.* = en / en-US / en-GB などすべて)")
    parser.add_argument("--cookies-from-browser", metavar="BROWSER",
                        help="chrome / safari / firefox など。YouTube に弾かれるときに使う")
    parser.add_argument("--convert-only", action="store_true", help="既存 .srt のテキスト化のみ行う")
    args = parser.parse_args()

    if args.sources and not args.convert_only:
        sources = parse_sources(args.sources)
        for i, (lang, limit, q) in enumerate(sources, 1):
            print(f"\n━━━ [{i}/{len(sources)}] {q}({lang}, {limit}本) ━━━")
            fetch(to_target(q, limit), limit=limit, lang=lang,
                  cookies_from_browser=args.cookies_from_browser)
    elif not args.convert_only:
        target = args.channel or args.url
        if not target:
            parser.error("URL か --channel か --sources を指定してください")
        fetch(target, limit=args.limit, lang=args.lang,
              cookies_from_browser=args.cookies_from_browser)
    convert_all()
    return 0


if __name__ == "__main__":
    sys.exit(main())
