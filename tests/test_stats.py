"""アクセス集計のテスト(GitHub には繋がず、保存部分は差し替える)。"""

from datetime import datetime, timezone

from surf_feel.stats import Stats, clean_ref, is_bot, load_days, referrer_host, report, today

IPHONE = "Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X) AppleWebKit/605.1.15 Mobile/15E148 Safari/604.1"


def test_is_bot():
    assert not is_bot(IPHONE)
    assert is_bot("curl/8.5.0")
    assert is_bot("")
    assert is_bot("Mozilla/5.0 (compatible; Googlebot/2.1; +http://www.google.com/bot.html)")
    assert is_bot("Twitterbot/1.0")
    assert is_bot("facebookexternalhit/1.1")


def test_clean_ref():
    assert clean_ref("x") == "x"
    assert clean_ref("S-Line") == "s-line"
    assert clean_ref("a b") == ""
    assert clean_ref("<script>") == ""
    assert clean_ref("a" * 40) == ""
    assert clean_ref(None) == ""


def test_referrer_host():
    assert referrer_host("https://www.reddit.com/r/surfing/comments/1", "surf-feel.example.com") == "reddit.com"
    assert referrer_host("https://t.co/abc") == "t.co"
    assert referrer_host("https://surf-feel.example.com/b/log", "surf-feel.example.com") == ""
    assert referrer_host("") == ""
    assert referrer_host("not a url") == ""


def test_day_boundary_is_japan_time():
    # UTC の 15:00 は日本の翌日 0:00
    assert today(datetime(2026, 12, 18, 14, 59, tzinfo=timezone.utc)) == "2026-12-18"
    assert today(datetime(2026, 12, 18, 15, 0, tzinfo=timezone.utc)) == "2026-12-19"


def test_hit_and_visitor_count_once_per_day():
    st = Stats()
    now = datetime(2026, 12, 18, 3, 0, tzinfo=timezone.utc)
    st.hit("view", "view.lang.ja", "", now=now)
    st.hit("view", now=now)
    assert st.visitor("203.0.113.5", now=now) is True
    assert st.visitor("203.0.113.5", now=now) is False
    assert st.visitor("203.0.113.6", now=now) is True
    assert st.pending() == {"2026-12-18": {"view": 2, "view.lang.ja": 1, "visitor": 2}}


def test_visitor_address_is_not_kept():
    st = Stats()
    st.visitor("203.0.113.5")
    assert "203.0.113.5" not in repr(st.__dict__)


def test_too_many_keys_go_to_other():
    import surf_feel.stats as mod

    st = Stats()
    for i in range(mod.MAX_KEYS_PER_DAY + 5):
        st.hit(f"view.ref.r{i}")
    counts = next(iter(st.pending().values()))
    assert len(counts) == mod.MAX_KEYS_PER_DAY + 1
    assert counts["other"] == 5


def test_flush_adds_to_saved_counts_and_keeps_failures(monkeypatch):
    saved = {}
    fail = {"on": True}

    def fake_save(self, day, delta):
        if fail["on"]:
            return False
        bucket = saved.setdefault(day, {})
        for k, n in delta.items():
            bucket[k] = bucket.get(k, 0) + n
        return True

    monkeypatch.setattr(Stats, "_save_day", fake_save)
    st = Stats("token", "owner/repo")
    now = datetime(2026, 12, 18, 3, 0, tzinfo=timezone.utc)
    st.hit("view", now=now)
    assert st.flush() is False          # 失敗した分は残る
    st.hit("view", "propose", now=now)
    fail["on"] = False
    assert st.flush() is True
    assert saved == {"2026-12-18": {"view": 2, "propose": 1}}
    assert st.pending() == {}


def test_flush_without_token_does_nothing():
    st = Stats()
    st.hit("view")
    assert st.flush() is False
    assert st.pending()


def test_report(tmp_path):
    (tmp_path / "2026-12-18.json").write_text(
        '{"date": "2026-12-18", "counts": {"visitor": 3, "view": 5, "view.ref.x": 4, '
        '"view.from.reddit.com": 1, "propose": 2, "propose.board.log": 2, "share.x": 1}}',
        encoding="utf-8")
    text = report(load_days(tmp_path))
    assert "2026-12-18  3  5  0  2  0  1" in text
    assert "x 4" in text and "reddit.com 1" in text and "log 2" in text
    assert report({}) == "まだ集計がありません。"
