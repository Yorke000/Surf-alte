"""シンプルなWebフォーム(Phase 4)。

標準ライブラリのみで動く軽量サーバー。CLI と同じパイプラインを
POST /api/propose で提供し、static/index.html のフォームから叩く。

使い方:
    surf-feel-web            # http://localhost:8765
    surf-feel-web --port 8000 --offline
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from .axes import AXIS_KEYS
from .credentials import has_credentials
from .i18n import (
    DEFAULT_LANG, LANGS, axis_label, board_text, fin_label, guess_lang, localize_range, message,
    normalize_lang,
)
from .dictionary import DATA_DIR, load_boards, load_vocab
from .match import rank_boards
from .models import RiderProfile
from .propose import build_proposal
from .temperament import read_temperament
from .translate import is_weak_signal, translate
from .public import (
    MAX_BODY_BYTES, MAX_TEXT_CHARS, GitHubFeedbackStore, RateLimiter, client_key,
)
from .share import (
    encode_feel, parse_feel, render_board_page, render_index, render_temperament_page, robots_txt,
    sitemap_xml,
)
from .stats import Stats, clean_ref, is_bot, referrer_host
from .twist import FIN_LABELS

STATIC_DIR = Path(__file__).resolve().parent / "static"
STARTED = time.monotonic()  # このプロセスが起動した時点
FEEDBACK_PATH = DATA_DIR / "feedback" / "feedback.jsonl"

VERDICTS = {"good", "partial", "bad"}
SHARE_CHANNELS = {"native", "x", "line", "threads", "facebook", "copy"}
EXAMPLES_PATH = DATA_DIR / "examples.json"


def load_examples() -> list[dict]:
    """入力欄の下の例文(「例から選ぶ」ボタン)。"""
    return json.loads(EXAMPLES_PATH.read_text(encoding="utf-8"))["examples"]


def example_key(value: object) -> str:
    """送られてきた例文のキー。知らないものは空。"""
    v = str(value or "")
    return v if v in {e["key"] for e in load_examples()} else ""

SKILLS = {"beginner", "intermediate", "advanced"}
FREQS = {"weekly", "monthly", "rarely"}


def _short(value, limit: int) -> str:
    return str(value or "").strip()[:limit]


def meta(public: bool = False, lang: str = DEFAULT_LANG) -> dict:
    """フォームの選択肢(板の種類・フィン)と、公開版かどうか。"""
    return {
        "public": public,
        "lang": lang,
        "boards": [{"id": b.id, "name": board_text(b, lang)["name"]}
                   for b in load_boards().values()],
        "fins": [{"id": k, "name": fin_label(k, lang)} for k in FIN_LABELS],
        "examples": [{"key": e["key"], **e.get(lang, e["ja"])} for e in load_examples()],
    }


def _err(lang: str, key: str, ja: str, **kwargs) -> ValueError:
    return ValueError(message(lang, key, **kwargs) or ja)


def run_pipeline(payload: dict, offline: bool) -> dict:
    """フォーム入力 → 提案 JSON。CLI と同じ流れ。"""
    lang = normalize_lang(payload.get("lang"))
    text = (payload.get("text") or "").strip()
    if not text:
        raise _err(lang, "err_empty", "自由記述(text)が空です")
    if len(text) > MAX_TEXT_CHARS:
        raise _err(lang, "err_too_long", f"自由記述は {MAX_TEXT_CHARS} 文字以内で書いてください",
                   n=MAX_TEXT_CHARS)

    profile = RiderProfile(
        weight_kg=float(payload.get("weight") or 65),
        skill=payload.get("skill") or "intermediate",
        wave_note=payload.get("wave") or "",
        frequency=payload.get("freq") or "weekly",
    )

    boards = load_boards()
    vocab = load_vocab()
    feel = translate(text, offline=offline, vocab=vocab)
    ranked = rank_boards(feel, boards, vocab, profile=profile, text=text)
    current_board = payload.get("current_board") or None
    if current_board and current_board not in boards:
        raise _err(lang, "err_board", f"未知のボードID: {current_board}")
    current_fin = payload.get("current_fin") or None
    if current_fin and current_fin not in FIN_LABELS:
        raise _err(lang, "err_fin", f"未知のフィン: {current_fin}")
    # 例文ボタンの文章のままなら、文章に出てくる板(ノーズ→ログ)を本人の板とみなさない
    proposal = build_proposal(text, feel, ranked, boards, profile, offline=offline,
                              current_board=current_board, current_fin=current_fin, lang=lang,
                              infer_current=not example_key(payload.get("example")))

    primary = boards[proposal.primary_board_id]
    secondary = boards[proposal.secondary_board_id]
    dims = proposal.dimensions.model_dump()
    for k in ("length_range", "width_range", "thickness_range"):
        dims[k] = localize_range(dims[k], lang)
    return {
        "lang": lang,
        "feel": proposal.feel_vector.model_dump(),
        "boards": [{"id": b.id, "name": board_text(b, lang)["name"]} for b in boards.values()],
        "axes": [
            {
                "key": k,
                "label": axis_label(k, lang),
                "value": round(getattr(proposal.feel_vector, k), 2),
            }
            for k in AXIS_KEYS
        ],
        "feel_summary": proposal.feel_summary,
        "weak_signal": is_weak_signal(proposal.feel_vector),
        # 板の前に「あなたはこういう人」を返す(手がかりが弱いときは None)
        "temperament": read_temperament(proposal.feel_vector, lang),
        "primary": {
            "id": primary.id,
            "name": board_text(primary, lang)["name"],
            "reason": proposal.primary_reason,
            "fin_setup": proposal.fin_setup,
            "dimensions": dims,
        },
        "secondary": {
            "id": secondary.id,
            "name": board_text(secondary, lang)["name"],
            "reason": proposal.secondary_reason,
        },
        "usage_note": proposal.usage_note,
        "twist": _twist_json(proposal, boards, lang),
        "offline": offline,
        # シェア用のページ。入力した文章は含めない(板の種類と6軸の数字だけ)
        "share_path": f"/b/{primary.id}?lang={lang}&f={encode_feel(proposal.feel_vector.model_dump())}",
    }


def _twist_json(proposal, boards, lang: str = DEFAULT_LANG) -> dict | None:
    t = proposal.twist
    if t is None:
        return None
    nxt = None
    if t.next_board:
        nxt = {"id": t.next_board.board_id,
               "name": board_text(boards[t.next_board.board_id], lang)["name"],
               "note": t.next_board.note}
    return {
        "mode": t.mode,
        "base": {"id": t.base_board_id, "name": board_text(boards[t.base_board_id], lang)["name"]},
        "base_is_current": t.base_is_current,
        "headline": t.headline,
        "fin_ideas": [i.model_dump() for i in t.fin_ideas],
        "next": nxt,
        "discoveries": [
            {"kind": d.kind, "title": d.title, "body": d.body,
             "board": {"id": d.board_id, "name": board_text(boards[d.board_id], lang)["name"]}}
            for d in t.discoveries
        ],
    }


def save_feedback(
    payload: dict, path: Path | None = None, store: GitHubFeedbackStore | None = None
) -> dict:
    """提案へのフィードバックを保存する。surf-feel-learn が読む。

    store を渡すと(公開版)GitHub に、なければ JSONL に1行追記する。
    """
    path = path or FEEDBACK_PATH
    text = _short(payload.get("text"), MAX_TEXT_CHARS)
    verdict = payload.get("verdict")
    if not text:
        raise ValueError("フィードバックに自由記述(text)がありません")
    if verdict not in VERDICTS:
        raise ValueError(f"verdict は {sorted(VERDICTS)} のいずれかです")
    boards = load_boards()
    actual = payload.get("actual_board") or ""
    if actual and actual not in boards:
        raise ValueError(f"未知のボードID: {actual}")
    for key in ("primary", "secondary"):
        if payload.get(key) not in boards:
            raise ValueError(f"{key} が不正です")
    current_board = payload.get("current_board") or ""
    if current_board and current_board not in boards:
        raise ValueError(f"未知のボードID: {current_board}")
    current_fin = payload.get("current_fin") or ""
    if current_fin and current_fin not in FIN_LABELS:
        raise ValueError(f"未知のフィン: {current_fin}")
    raw_feel = payload.get("feel") or {}
    feel = {k: float(raw_feel[k]) for k in AXIS_KEYS if isinstance(raw_feel, dict) and k in raw_feel}

    record = {
        "ts": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "text": text,
        "wave": _short(payload.get("wave"), 200),
        "skill": payload.get("skill") if payload.get("skill") in SKILLS else "intermediate",
        "weight": float(payload.get("weight") or 65),
        "freq": payload.get("freq") if payload.get("freq") in FREQS else "weekly",
        "feel": feel,
        "primary": payload["primary"],
        "secondary": payload["secondary"],
        "verdict": verdict,
        "actual_board": actual,
        "comment": _short(payload.get("comment"), 500),
        "current_board": current_board,
        "current_fin": current_fin,
        "offline": bool(payload.get("offline")),
        "lang": normalize_lang(payload.get("lang")),
    }
    ref = clean_ref(payload.get("ref"))
    if ref:  # どの経路(?ref=)から来た人か
        record["ref"] = ref
    example = example_key(payload.get("example"))
    if example:  # 例文をそのまま使った(本人の言葉ではない)
        record["example"] = example
    if store is not None:
        record["source"] = "public"
        store.save(record)
        return record
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as f:
        f.write(json.dumps(record, ensure_ascii=False) + "\n")
    return record


class Handler(BaseHTTPRequestHandler):
    offline: bool = False
    public: bool = False
    store: GitHubFeedbackStore | None = None
    stats: Stats | None = None
    verification: str = ""
    # 公開版のみ: 接続元ごとに 10分あたり 提案30回 / フィードバック10回 / 操作の記録60回まで
    propose_limiter = RateLimiter(30, 600)
    feedback_limiter = RateLimiter(10, 600)
    event_limiter = RateLimiter(60, 600)
    _head_only = False

    def _send(self, code: int, body: bytes, content_type: str, cache: str = "") -> None:
        self.send_response(code)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        if cache:
            self.send_header("Cache-Control", cache)
        self.end_headers()
        if not self._head_only:
            self.wfile.write(body)

    def _send_json(self, code: int, obj: dict) -> None:
        self._send(code, json.dumps(obj, ensure_ascii=False).encode("utf-8"),
                   "application/json; charset=utf-8")

    def _origin(self) -> str:
        """このサーバーの外向きのURL(https://ホスト名)。ヘッダーが変なら空文字。"""
        import re

        host = self.headers.get("X-Forwarded-Host") or self.headers.get("Host") or ""
        proto = (self.headers.get("X-Forwarded-Proto") or "http").split(",")[0].strip()
        if not re.fullmatch(r"[A-Za-z0-9.-]+(:\d+)?", host) or proto not in ("http", "https"):
            return ""
        return f"{proto}://{host}"

    def _route(self) -> str:
        """クエリ(?以降)を除いたパス。SNS で共有すると ?fbclid=... などが付くため。"""
        return self.path.split("?", 1)[0].split("#", 1)[0]

    def _query(self) -> dict:
        from urllib.parse import parse_qs, urlsplit

        try:
            return {k: v[0] for k, v in parse_qs(urlsplit(self.path).query).items()}
        except ValueError:
            return {}

    def _count_view(self, kind: str, lang: str, query: dict, *extra: str) -> None:
        """ページが開かれた回数を数える(公開版のみ)。人以外(bot)は別枠にする。"""
        st = self.stats
        if st is None:
            return
        if is_bot(self.headers.get("User-Agent", "")):
            st.hit(f"bot.{kind}")
            return
        # Threads のプロフィールのリンクには utm_source=threads が付く。?ref= が無ければそれを使う
        ref = clean_ref(query.get("ref")) or clean_ref(query.get("utm_source"))
        src = referrer_host(self.headers.get("Referer", ""),
                            self.headers.get("X-Forwarded-Host") or self.headers.get("Host") or "")
        source = f"{kind}.ref.{ref}" if ref else f"{kind}.from.{src}" if src else f"{kind}.direct"
        st.hit(kind, f"{kind}.lang.{lang}", source, *extra)
        st.visitor(client_key(self.headers, self.client_address[0]))

    def do_HEAD(self) -> None:  # noqa: N802
        self._head_only = True
        self.do_GET()

    def do_GET(self) -> None:  # noqa: N802
        import re

        path = self._route()
        if path in ("/", "/index.html"):
            query = self._query()
            explicit = normalize_lang(query["lang"]) if query.get("lang") else ""
            # リンクのプレビュー画像(og:image)は絶対URLが必要なので、ここで埋める
            html = render_index(self._origin(), explicit, self.verification)
            self._count_view("view", guess_lang(explicit, self.headers.get("Accept-Language", "")), query)
            self._send(200, html.encode("utf-8"), "text/html; charset=utf-8")
        elif path == "/healthz":  # 眠らせないためのアクセス先(集計に入れない)
            # 起動してからの秒数も返す。眠らずに動き続けているかを外から確かめるため
            up = int(time.monotonic() - STARTED)
            self._send(200, f"ok up={up}s\n".encode("ascii"), "text/plain; charset=utf-8")
        elif path == "/og.png":
            self._send(200, (STATIC_DIR / "og.png").read_bytes(), "image/png", "public, max-age=86400")
        elif re.fullmatch(r"/og/[a-z]+\.[A-Za-z-]+\.png", path):
            board_id, lang = path[4:-4].split(".", 1)
            image = STATIC_DIR / "og" / f"{board_id}.{lang}.png"
            if lang in LANGS and board_id in load_boards() and image.exists():
                self._send(200, image.read_bytes(), "image/png", "public, max-age=86400")
            else:  # 画像がなければ共通の画像を返す
                self._send(200, (STATIC_DIR / "og.png").read_bytes(), "image/png")
        elif path.startswith("/b/"):
            boards = load_boards()
            board = boards.get(path[3:])
            if board is None:
                self._send_json(404, {"error": "not found"})
                return
            query = self._query()
            lang = guess_lang(query.get("lang"), self.headers.get("Accept-Language", ""))
            feel = parse_feel(query.get("f"))
            html = render_board_page(board, boards, lang, self._origin(), feel)
            kind = "shareview" if feel is not None else "boardview"
            self._count_view(kind, lang, query, f"{kind}.board.{board.id}")
            self._send(200, html.encode("utf-8"), "text/html; charset=utf-8")
        elif path == "/t":  # 6つのサーフ気質の紹介
            query = self._query()
            lang = guess_lang(query.get("lang"), self.headers.get("Accept-Language", ""))
            html = render_temperament_page(lang, self._origin())
            self._count_view("temperview", lang, query)
            self._send(200, html.encode("utf-8"), "text/html; charset=utf-8")
        elif path == "/robots.txt":
            self._send(200, robots_txt(self._origin()).encode("utf-8"), "text/plain; charset=utf-8")
        elif path == "/sitemap.xml":
            xml = sitemap_xml(self._origin(), list(load_boards()))
            self._send(200, xml.encode("utf-8"), "application/xml; charset=utf-8")
        elif path == "/api/meta":
            self._send_json(200, meta(self.public, normalize_lang(self._query().get("lang"))))
        else:
            self._send_json(404, {"error": "not found"})

    feedback_path: Path | None = None

    def do_POST(self) -> None:  # noqa: N802
        path = self._route()
        if path not in ("/api/propose", "/api/feedback", "/api/event"):
            self._send_json(404, {"error": "not found"})
            return
        try:
            length = int(self.headers.get("Content-Length", 0))
            if length > MAX_BODY_BYTES:
                self._send_json(413, {"error": "入力が長すぎます"})
                return
            if self.public:
                limiter = {"/api/feedback": self.feedback_limiter,
                           "/api/event": self.event_limiter}.get(path, self.propose_limiter)
                if not limiter.allow(client_key(self.headers, self.client_address[0])):
                    self._send_json(429, {"error": "短い時間にたくさん送られました。少し待ってからもう一度お試しください"})
                    return
            payload = json.loads(self.rfile.read(length) or b"{}")
            if not isinstance(payload, dict):
                raise ValueError("入力の形式が不正です")
            if path == "/api/event":  # シェア・例文のボタンが押された回数だけ数える
                name, channel = payload.get("name"), payload.get("channel")
                if name == "share" and channel in SHARE_CHANNELS:
                    self._count("event", f"share.{channel}")
                elif name == "example" and example_key(channel):
                    self._count("event", f"example.{channel}")
                else:
                    raise ValueError("unknown event")
                self._send_json(200, {"ok": True})
                return
            ref = clean_ref(payload.get("ref"))
            if path == "/api/feedback":
                record = save_feedback(payload, self.feedback_path, store=self.store)
                self._count("feedback", f"feedback.{record['verdict']}",
                            f"feedback.ref.{ref}" if ref else "")
                self._send_json(200, {"ok": True})
                return
            result = run_pipeline(payload, offline=self.offline)
            example = example_key(payload.get("example"))
            self._count("propose", f"propose.lang.{result['lang']}",
                        f"propose.example.{example}" if example else "propose.own",
                        f"propose.board.{result['primary']['id']}",
                        "propose.weak" if result["weak_signal"] else "",
                        f"propose.ref.{ref}" if ref else "")
            self._send_json(200, result)
        except ValueError as exc:
            self._send_json(400, {"error": str(exc)})
        except Exception as exc:  # 予期しない失敗もフォームに返す
            print(f"[web] error: {type(exc).__name__}: {exc}", file=sys.stderr)
            if self.public:  # 公開版では内部の詳細を見せない
                self._send_json(500, {"error": "サーバーでエラーが起きました。時間をおいてお試しください"})
            else:
                self._send_json(500, {"error": f"{type(exc).__name__}: {exc}"})

    def _count(self, kind: str, *keys: str) -> None:
        """操作の回数を数える(公開版のみ)。人以外(点検の curl など)は別枠。"""
        if self.stats is None:
            return
        if is_bot(self.headers.get("User-Agent", "")):
            self.stats.hit(f"bot.{kind}")
        elif kind == "event":
            self.stats.hit(*keys)
        else:
            self.stats.hit(kind, *keys)

    def log_message(self, fmt: str, *args) -> None:
        print(f"[web] {fmt % args}", file=sys.stderr)


def make_server(
    port: int, offline: bool, feedback_path: Path | None = None, host: str = "127.0.0.1",
    public: bool = False, store: GitHubFeedbackStore | None = None,
    stats: Stats | None = None, verification: str = "",
) -> ThreadingHTTPServer:
    attrs = {"offline": offline, "feedback_path": feedback_path, "public": public, "store": store,
             "stats": stats, "verification": verification}
    if public:  # サーバーごとに制限のカウントを持つ
        attrs["propose_limiter"] = RateLimiter(30, 600)
        attrs["feedback_limiter"] = RateLimiter(10, 600)
        attrs["event_limiter"] = RateLimiter(60, 600)
    handler = type("BoundHandler", (Handler,), attrs)
    return ThreadingHTTPServer((host, port), handler)


def lan_address() -> str | None:
    """同じ Wi-Fi の端末から見えるこの PC の IP アドレス(分からなければ None)。"""
    import socket

    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        # UDP の connect はパケットを送らない。経路から自分側のアドレスを知るだけ
        s.connect(("192.0.2.1", 80))
        return s.getsockname()[0]
    except OSError:
        return None
    finally:
        s.close()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="surf-feel-web", description="Webフォームを起動する")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--offline", action="store_true",
                        help="Claude API を使わずに動かす(簡易翻訳+テンプレート生成)")
    parser.add_argument("--lan", action="store_true",
                        help="同じ Wi-Fi の iPhone などからも開けるようにする")
    parser.add_argument("--public", action="store_true",
                        help="公開版として起動(常にオフライン翻訳、フィードバックは GitHub に保存、"
                             "ポートは環境変数 PORT)")
    args = parser.parse_args(argv)

    if args.public:
        import os

        try:
            store = GitHubFeedbackStore.from_env()
        except ValueError as exc:
            print(f"公開版の設定が足りません: {exc}", file=sys.stderr)
            return 1
        port = int(os.environ.get("PORT", args.port))
        # アクセスの回数(人数・経路・提案数など)を、同じリポジトリの別ブランチに足し込む
        stats = Stats(store.token, store.repo, os.environ.get("SURF_FEEL_STATS_BRANCH", "stats"))
        server = make_server(port, offline=True, host="0.0.0.0", public=True, store=store,
                             stats=stats,
                             verification=os.environ.get("SURF_FEEL_SITE_VERIFICATION", ""))
        print(f"surf-feel web(公開版): port {port} / フィードバック → {store.repo} の {store.branch} ブランチ"
              f" / 集計 → {stats.branch} ブランチ")
        import signal

        def _stop(signum, frame):  # 再デプロイで止められるときも、集計を保存してから終わる
            raise KeyboardInterrupt

        signal.signal(signal.SIGTERM, _stop)
        stats.start()
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
        finally:
            stats.stop()
        return 0

    offline = args.offline
    if not offline and not has_credentials():
        print("(Claude API の認証情報(APIキー / ant auth login)が見つからないため --offline モードで起動します)", file=sys.stderr)
        offline = True

    host = "0.0.0.0" if args.lan else "127.0.0.1"
    try:
        server = make_server(args.port, offline, host=host)
    except OSError as exc:
        if exc.errno in (48, 98):  # macOS / Linux の Address already in use
            print(f"ポート {args.port} はすでに使われています。前に起動した surf-feel-web が別のターミナルで"
                  "動いていませんか？ そのターミナルで Ctrl+C を押して止めるか、"
                  f"--port {args.port + 1} のように別の番号で起動してください。", file=sys.stderr)
            return 1
        raise
    mode = "offline" if offline else "Claude API"
    print(f"surf-feel web: http://localhost:{args.port}  (モード: {mode})")
    if args.lan:
        ip = lan_address()
        where = f"http://{ip}:{args.port}" if ip else f"http://<このMacのIPアドレス>:{args.port}"
        print(f"iPhone など同じ Wi-Fi の端末からは: {where}")
        print("  ※ 同じ Wi-Fi の人は誰でも開けます(Claude API の利用料はこの Mac の認証で発生)。"
              "家の Wi-Fi など信頼できる場所でだけ使い、終わったら Ctrl+C で止めてください")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
