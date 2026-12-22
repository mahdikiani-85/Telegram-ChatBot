"""Comprehensive test suite for the 8-feature upgrade pack:
1. Live currency, gold, silver & crypto rates + multi-currency converter (`services/rates.py`)
2. Trailing ellipsis (`...`) removal from streaming & status UI strings
3. Song / music search & downloader (`services/music.py`)
4. Multi-platform downloader (TikTok, X/Twitter, SoundCloud, Spotify, Pinterest)
   + YouTube FadeHost client-ladder fix + Instagram multi-slide carousel fix (`services/media.py`)
5. Styled Persian RTL PDF generator + single/multi-file ZIP code generator (`services/filegen.py`)
6. Natural-language auto-routing to `/pic` image generation (`services/filegen.py`)
7. Live weather forecast & University-of-Tehran prayer times (`services/weather_prayer.py`)
8. Admin-only custom system prompt / persona creator with personal vs global activation
   (`services/personas.py` + `handlers/panel_ext.py`)
"""
from __future__ import annotations

import json
import os
import re
import shutil
import sys
import zipfile
from types import SimpleNamespace

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from services import filegen as fg
from services import media as media_svc
from services import music as music_svc
from services import personas as persona_svc
from services import rates as rates_svc
from services import streaming as stream_mod
from services import weather_prayer as wp_svc


def _ns(**kw):
    return SimpleNamespace(**kw)


# ============================================================
# 1. Currency, Gold, Silver & Crypto Rates + Converter
# ============================================================
@pytest.mark.parametrize(
    "text, expected_from, expected_amount, expected_to",
    [
        ("دلار", "USD", 1.0, None),
        ("تتر", "USDT", 1.0, None),
        ("23 دلار", "USD", 23.0, None),
        ("۲۳ دلار", "USD", 23.0, None),
        ("23$", "USD", 23.0, None),
        ("یوان چین", "CNY", 1.0, None),
        ("CNY", "CNY", 1.0, None),
        ("Chinese Yuan", "CNY", 1.0, None),
        ("طلا", "GOLD_18", 1.0, None),
        ("نقره", "SILVER", 1.0, None),
        ("سکه امامی", "COIN_EMAMI", 1.0, None),
        ("100 EUR به USD", "EUR", 100.0, "USD"),
        ("100 یورو به دلار", "EUR", 100.0, "USD"),
        ("5000000 تومان به دلار", "IRT", 5_000_000.0, "USD"),
    ],
)
def test_parse_rate_query_matches_persian_and_english(text, expected_from, expected_amount, expected_to):
    q = rates_svc.parse_rate_query(text)
    assert q is not None, f"Failed to parse: {text}"
    assert q["source"] == expected_from
    assert abs(q["amount"] - expected_amount) < 1e-6
    assert q["target"] == expected_to


@pytest.mark.parametrize(
    "chat_text",
    [
        "سلام بچه‌ها امروز هوا چطوره؟",
        "دیروز رفتم بازار دیدم همه چیز گرون شده و دلار هم بالا رفته بود خیلی ناراحت شدم",
        "من عاشق این آهنگم",
        "https://example.com/usd",
    ],
)
def test_parse_rate_query_rejects_normal_conversation(chat_text):
    assert rates_svc.parse_rate_query(chat_text) is None


def test_format_rate_response_single_amount_and_cross_conversion(monkeypatch):
    rates_svc.clear_rates_cache()
    fake_tgju = {
        "price_dollar_rl": {"p": "820,000", "dp": "1.25", "dt": "high"},
        "price_eur": {"p": "890,000", "dp": "0.5", "dt": "low"},
        "price_cny": {"p": "113,000", "dp": "0.2", "dt": "high"},
        "geram18": {"p": "64,500,000", "dp": "0.9", "dt": "high"},
        "silver_999": {"p": "950,000", "dp": "0.4", "dt": "high"},
    }
    monkeypatch.setattr(rates_svc, "_fetch_tgju_current", lambda: fake_tgju)
    monkeypatch.setattr(rates_svc, "_fetch_nobitex_stats", lambda: {"usdt-rls": {"latest": "825000", "dayChange": "0.3"}})
    monkeypatch.setattr(rates_svc, "_fetch_fx_usd_rates", lambda: {"USD": 1.0, "EUR": 0.92, "CNY": 7.25})
    monkeypatch.setattr(rates_svc, "_fetch_coingecko_usd", lambda cg_id: (95000.0, 2.1))

    # Single query: Chinese Yuan
    q_cny = rates_svc.parse_rate_query("Chinese Yuan")
    res_cny = rates_svc.format_rate_response(q_cny)
    assert res_cny and "یوان چین" in res_cny and "CNY" in res_cny

    # Multiplied amount: 23 دلار -> 23 * 82000 = 1,886,000 تومان
    q_23 = rates_svc.parse_rate_query("23 دلار")
    res_23 = rates_svc.format_rate_response(q_23)
    assert res_23 and "۱,۸۸۶,۰۰۰" in res_23

    # Cross conversion: 100 EUR to USD
    q_cross = rates_svc.parse_rate_query("100 EUR به USD")
    res_cross = rates_svc.format_rate_response(q_cross)
    assert res_cross and "یورو" in res_cross and "دلار آمریکا" in res_cross


def test_rate_card_png_generation_fiat_metal_crypto_and_conversion(monkeypatch):
    from services import rate_card as rc

    # Keep test offline/hermetic (never hit flagcdn during unit tests)
    monkeypatch.setattr(rc, "_fetch_flag_image", lambda cc: None)

    for asset, amt in (
        ({"code": "USD", "name_en": "US Dollar", "name_fa": "دلار", "kind": "fiat", "toman": 90898.0, "usd": 1.0, "high_toman": 91543.0, "low_toman": 89842.0, "change_pct": 0.30}, 1.0),
        ({"code": "CNY", "name_en": "Chinese Yuan", "name_fa": "یوان چین", "kind": "fiat", "toman": 12540.0, "usd": 0.138, "change_pct": -0.42}, 23.0),
        ({"code": "GOLD_18", "name_en": "18K Gold (Gram)", "name_fa": "طلای ۱۸ عیار", "kind": "metal", "toman": 6842000.0, "usd": 75.0, "change_pct": 0.85}, 1.0),
        ({"code": "COIN_EMAMI", "name_en": "Emami Gold Coin", "name_fa": "سکه امامی", "kind": "metal", "toman": 78500000.0, "usd": 860.0, "change_pct": 0.5}, 1.0),
        ({"code": "SILVER", "name_en": "Silver (Gram)", "name_fa": "نقره", "kind": "metal", "toman": 95400.0, "usd": 1.05, "change_pct": 0.54}, 1.0),
        ({"code": "BTC", "name_en": "Bitcoin", "name_fa": "بیت‌کوین", "kind": "crypto", "toman": 8650000000.0, "usd": 95150.0, "change_pct": 1.64}, 1.0),
    ):
        png = rc.render_rate_card_png(asset, amount=amt)
        assert isinstance(png, bytes)
        assert png.startswith(b"\x89PNG\r\n\x1a\n")
        assert len(png) > 15_000
    assert rc.BOT_BRAND_HANDLE == "@TheLLawlietBot"

    # Verify all 15 embedded official SVG crypto icons rasterize cleanly
    from services import crypto_icons as ci

    for sym in ("BTC", "ETH", "USDT", "TON", "SOL", "BNB", "XRP", "DOGE", "TRX", "LTC", "ADA", "AVAX", "NOT", "SHIB", "DOT"):
        assert sym in ci.CRYPTO_SVGS
        icon = ci.get_crypto_icon_rgba(sym, size=96)
        assert icon is not None and icon.size == (96, 96) and icon.mode == "RGBA"

    # Verify 3D SVG metal badges (gold ingot, silver ingot, gold coin)
    for mcode in ("GOLD_18", "GOLD_24", "GOLD_MESGHAL", "GOLD_OUNCE", "SILVER", "COIN_EMAMI"):
        micon = ci.get_metal_icon_rgba(mcode, size=96)
        assert micon is not None and micon.size == (96, 96) and micon.mode == "RGBA"


# ============================================================
# 2. Trailing Ellipsis ("...") Removal from Status Strings
# ============================================================
def test_no_trailing_ellipsis_in_streaming_and_status_strings():
    msg = _ns(chat=_ns(id=1, type="private"), from_user=_ns(id=1), message_id=1)
    entry = {"cancel": False, "placeholder_id": None, "draft_id": 12, "token": "abc"}
    pt = stream_mod.ProgressTracker(_ns(), msg, entry)
    rendered = pt.render_text()
    assert rendered == "✦ در حال پردازش"
    assert "..." not in rendered

    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    checked_files = [
        "services/streaming.py",
        "services/search.py",
        "services/url_inspector.py",
        "services/debate.py",
        "handlers/chat.py",
        "handlers/surfaces.py",
        "handlers/basics.py",
        "handlers/medialink.py",
        "handlers/admin.py",
        "handlers/memory_cmds.py",
        "handlers/growth.py",
        "handlers/panel_ext.py",
        "handlers/utilities.py",
    ]
    bad = []
    for rel in checked_files:
        path = os.path.join(root, rel)
        with open(path, encoding="utf-8") as fh:
            for lineno, line in enumerate(fh, 1):
                stripped = line.lstrip()
                if stripped.startswith("#"):
                    continue
                if re.search(r"در حال [^\"\n']*\.\.\.", line):
                    bad.append(f"{rel}:{lineno}: {line.strip()}")
    assert bad == [], f"Found trailing '...' in status strings:\n" + "\n".join(bad)


# ============================================================
# 3. Song / Music Search & Downloader
# ============================================================
@pytest.mark.parametrize(
    "text, expected_sub",
    [
        ("آهنگ تقدیر از شادمهر", "تقدیر شادمهر"),
        ("اهنگ برف", "برف"),
        ("موزیک Blinding Lights از The Weeknd", "Blinding Lights The Weeknd"),
        ("دانلود آهنگ گنجشکک اشی مشی", "گنجشکک اشی مشی"),
    ],
)
def test_parse_song_query_extracts_clean_query(text, expected_sub):
    q = music_svc.parse_song_query(text)
    assert q is not None
    assert expected_sub.lower() in q.lower()


@pytest.mark.parametrize(
    "non_song",
    [
        "این آهنگ خیلی قشنگ بود واقعا خوشم اومد",
        "سلام آهنگ چیه؟",
        "آهنگ",
        "https://open.spotify.com/track/abc",
    ],
)
def test_parse_song_query_rejects_chat_prose(non_song):
    assert music_svc.parse_song_query(non_song) is None


def test_music_candidate_scoring_prefers_normal_song_over_hour_mix():
    normal = {"title": "Shadmehr Aghili - Taghdir (Official Audio)", "duration": 245}
    hour_mix = {"title": "Shadmehr 1 hour mix slowed reverb", "duration": 3600}
    short_clip = {"title": "Shadmehr #shorts", "duration": 18}
    assert music_svc._score_candidate(normal) > music_svc._score_candidate(hour_mix)
    assert music_svc._score_candidate(normal) > music_svc._score_candidate(short_clip)


# ============================================================
# 4. Multi-Platform Media + YT FadeHost + IG Multi-Slide Carousel
# ============================================================
@pytest.mark.parametrize(
    "url, expected_platform",
    [
        ("https://www.tiktok.com/@user/video/7123456789012345678", "tiktok"),
        ("https://vm.tiktok.com/ZM8abc123/", "tiktok"),
        ("https://x.com/openai/status/1899999999999999999", "twitter"),
        ("https://twitter.com/user/status/1899999999999999999", "twitter"),
        ("https://soundcloud.com/artist/track-name", "soundcloud"),
        ("https://open.spotify.com/track/4cOdK2wGLETKBW3PvgPWqT", "spotify"),
        ("https://www.pinterest.com/pin/123456789012345678/", "pinterest"),
        ("https://pin.it/abc123XYZ", "pinterest"),
    ],
)
def test_detect_social_media_link_standalone_only(url, expected_platform):
    det = media_svc.detect_social_media_link(url)
    assert det == (expected_platform, url)
    # Link + question must NOT trigger auto-download (goes to chat URL inspector instead)
    assert media_svc.detect_social_media_link(f"{url} این ویدیو درباره چیه؟") is None


def test_instagram_sidecar_json_walker_and_carousel_download(monkeypatch, tmp_path):
    assert media_svc._extract_instagram_shortcode("https://www.instagram.com/p/C9AbCdEf123/?igsh=xyz") == "C9AbCdEf123"
    assert media_svc._extract_instagram_shortcode("https://www.instagram.com/reel/C9ReelXYZ99/") == "C9ReelXYZ99"

    sample_payload = {
        "gql_data": {
            "shortcode_media": {
                "edge_media_to_caption": {"edges": [{"node": {"text": "کپشن اسلایدی زیبا"}}]},
                "edge_sidecar_to_children": {
                    "edges": [
                        {"node": {"is_video": False, "display_url": "https://cdn.example.com/slide1.jpg"}},
                        {"node": {"is_video": True, "video_url": "https://cdn.example.com/slide2.mp4"}},
                        {"node": {"is_video": False, "display_url": "https://cdn.example.com/slide3.jpg"}},
                    ]
                },
            }
        }
    }
    slides = []
    cap_holder = []
    media_svc._walk_json_for_sidecar(sample_payload, slides, cap_holder)
    assert len(slides) == 3
    assert [s[1] for s in slides] == [False, True, False]
    assert cap_holder and cap_holder[0] == "کپشن اسلایدی زیبا"

    # End-to-end mocked embed HTML fetch -> downloads all 3 slides into request_dir
    escaped_gql = json.dumps(json.dumps(sample_payload["gql_data"]))
    embed_html = f'<script>{{"gql_data":{escaped_gql}}}</script>'

    class _FakeResp:
        def __init__(self, status_code=200, text="", content=b"", headers=None):
            self.status_code = status_code
            self.text = text
            self.content = content
            self.headers = headers or {}

        def iter_content(self, chunk_size=65536):
            yield self.content

    def _fake_get(url, **kw):
        if "/embed/captioned/" in url:
            return _FakeResp(200, text=embed_html)
        if url.endswith(".mp4"):
            return _FakeResp(200, content=b"FAKE_MP4_DATA" * 300, headers={"content-type": "video/mp4"})
        return _FakeResp(200, content=b"\xff\xd8\xff\xe0" + b"JPEG" * 300, headers={"content-type": "image/jpeg"})

    monkeypatch.setattr(media_svc.HTTP, "get", _fake_get)
    res = media_svc._fetch_instagram_carousel_slides("https://www.instagram.com/p/C9AbCdEf123/")
    assert res is not None
    items = res["items"]
    assert len(items) == 3
    assert [it[1] for it in items] == [False, True, False]
    assert res["caption"] == "کپشن اسلایدی زیبا"


def test_youtube_fadehost_gate_error_and_client_ladder():
    # FadeHost errors (missing deno JS runtime, n-challenge, 403) MUST trigger client fallback
    assert media_svc._youtube_gate_error("Sign in to confirm you're not a bot") is True
    assert media_svc._youtube_gate_error("No supported JavaScript runtime could be found (deno)") is True
    assert media_svc._youtube_gate_error("HTTP Error 403: Forbidden") is True
    assert media_svc._youtube_gate_error("Requested format is not available") is True
    # Truly unavailable video must NOT waste retries across all clients
    assert media_svc._youtube_gate_error("Video unavailable") is False


def test_tiktok_twitter_and_spotify_downloaders_mocked(monkeypatch, tmp_path):
    class _FakeResp:
        def __init__(self, status_code=200, json_data=None, content=b"", text="", headers=None, url=""):
            self.status_code = status_code
            self._json = json_data
            self.content = content
            self.text = text
            self.headers = headers or {}
            self.url = url

        def json(self):
            return self._json

        def iter_content(self, chunk_size=65536):
            yield self.content

    def _fake_get(url, **kw):
        if "tikwm.com" in url:
            return _FakeResp(200, json_data={"code": 0, "data": {"play": "https://cdn.tt/v.mp4", "title": "تست تیک‌تاک"}})
        if "api.fxtwitter.com" in url:
            return _FakeResp(
                200,
                json_data={
                    "tweet": {
                        "text": "توییت تست",
                        "author": {"name": "Alice", "screen_name": "alice"},
                        "media": {"all": [{"type": "photo", "url": "https://pbs.twimg.com/media/abc.jpg"}]},
                    }
                },
            )
        if "open.spotify.com/oembed" in url:
            return _FakeResp(200, json_data={"title": "Blinding Lights", "author_name": "The Weeknd"})
        return _FakeResp(200, content=b"MEDIA_BYTES" * 400, headers={"content-type": "video/mp4"})

    monkeypatch.setattr(media_svc.HTTP, "get", _fake_get)

    tt = media_svc.download_tiktok_media("https://www.tiktok.com/@u/video/123456")
    assert tt and len(tt["files"]) == 1 and tt["files"][0]["is_video"] is True
    assert "تست تیک‌تاک" in tt["caption"]
    shutil.rmtree(tt["outdir"], ignore_errors=True)

    tw = media_svc.download_twitter_media("https://x.com/alice/status/123456789")
    assert tw and len(tw["files"]) == 1 and tw["files"][0]["is_video"] is False
    assert "توییت تست" in tw["caption"]
    shutil.rmtree(tw["outdir"], ignore_errors=True)

    # Spotify delegates to services.music.search_and_download_song
    fake_mp3 = tmp_path / "track.mp3"
    fake_mp3.write_bytes(b"ID3" + b"\x00" * 2048)
    monkeypatch.setattr(
        music_svc,
        "search_and_download_song",
        lambda q, title_override=None, performer_override=None: {
            "path": str(fake_mp3),
            "title": title_override or "Blinding Lights",
            "performer": performer_override or "The Weeknd",
            "duration": 200,
            "thumb_bytes": None,
            "outdir": str(tmp_path / "sp_out"),
        },
    )
    sp = media_svc.download_spotify_track("https://open.spotify.com/track/4cOdK2wGLETKBW3PvgPWqT")
    assert sp and sp["path"] == str(fake_mp3)
    assert sp["title"] == "Blinding Lights"


# ============================================================
# 5 & 6. Natural Intent Router + Persian RTL PDF + Code/ZIP + Auto /pic
# ============================================================
def test_detect_generation_intent_fast_paths(monkeypatch):
    # Make decision LLM confirm structured intents cleanly
    class _FakeDecision:
        def generate(self, messages, max_tokens=180):
            u = messages[-1]["content"]
            if "گربه" in u:
                return json.dumps({"intent": "image", "prompt": "a cute astronaut cat on the moon, photorealistic"})
            if "پی دی اف" in u or "pdf" in u.lower():
                return json.dumps({"intent": "pdf", "title": "راهنمای پایتون", "prompt": u})
            if "فایل کد" in u or "زیپ" in u:
                return json.dumps({"intent": "code", "title": "calculator", "prompt": u})
            return json.dumps({"intent": "none"})

    from services import llm_profiles as llm_prof

    monkeypatch.setattr(llm_prof, "resolve_decision_client", lambda fallback=None: _FakeDecision())

    # Normal chat bypasses LLM completely (zero calls)
    assert fg.detect_generation_intent("سلام امروز حالت چطوره؟")["intent"] == "none"
    # Image intent -> routes to /pic
    img = fg.detect_generation_intent("یه عکس از گربه فضانورد روی ماه بساز")
    assert img["intent"] == "image" and "cat" in img["prompt"]
    # PDF intent
    pdf_i = fg.detect_generation_intent("یه فایل پی دی اف از راهنمای پایتون بساز")
    assert pdf_i["intent"] == "pdf"
    # Code/ZIP intent
    code_i = fg.detect_generation_intent("فایل کد پایتون ماشین حساب بساز و زیپ کن")
    assert code_i["intent"] == "code"


def test_persian_rtl_pdf_html_and_fpdf_rendering(tmp_path):
    md = (
        "## مقدمه\n"
        "این یک **گزارش آزمایشی فارسی** برای بررسی رندر RTL در فایل PDF است.\n\n"
        "- نکته اول با متن فارسی\n"
        "- نکته دوم با `Python 3`\n\n"
        "```python\nprint('Hello World')\n```\n"
    )
    html_doc = fg.build_pdf_html("گزارش جامع فارسی", md, subtitle="تولیدشده توسط L-Bot")
    assert 'dir="rtl"' in html_doc
    assert "گزارش جامع فارسی" in html_doc

    out_pdf = str(tmp_path / "rtl_test.pdf")
    ok = fg._render_pdf_via_fpdf("گزارش جامع فارسی", md, out_pdf, subtitle="نسخه تست")
    assert ok is True
    assert os.path.isfile(out_pdf)
    raw = open(out_pdf, "rb").read()
    assert raw.startswith(b"%PDF-")
    assert len(raw) > 1000


def test_code_artifact_single_file_and_multi_file_zip_with_traversal_guard(monkeypatch, tmp_path):
    monkeypatch.setattr(fg, "_GEN_DIR", str(tmp_path))

    class _SingleClient:
        def generate(self, _msgs):
            return json.dumps({
                "project_name": "calc",
                "summary": "ماشین حساب ساده پایتون",
                "files": [{"path": "calc.py", "content": "print(2 + 2)\n"}],
            })

    res1 = fg.generate_code_artifact("یه ماشین حساب پایتون", client=_SingleClient())
    assert res1 is not None
    assert res1["is_zip"] is False
    assert res1["filename"] == "calc.py"
    assert os.path.isfile(res1["path"])
    assert "print(2 + 2)" in open(res1["path"], encoding="utf-8").read()
    shutil.rmtree(res1["outdir"], ignore_errors=True)

    class _MultiClient:
        def generate(self, _msgs):
            return json.dumps({
                "project_name": "landing_page",
                "summary": "صفحه فرود HTML+CSS+JS",
                "files": [
                    {"path": "index.html", "content": "<h1>Hello</h1>"},
                    {"path": "style.css", "content": "body { color: #fff; }"},
                    {"path": "../evil.sh", "content": "rm -rf /"},  # path traversal MUST be rejected!
                ],
            })

    res2 = fg.generate_code_artifact("سایت با HTML و CSS بساز", client=_MultiClient())
    assert res2 is not None
    assert res2["is_zip"] is True
    assert res2["filename"].endswith(".zip")
    with zipfile.ZipFile(res2["path"], "r") as zf:
        names = set(zf.namelist())
    assert names == {"index.html", "style.css"}
    shutil.rmtree(res2["outdir"], ignore_errors=True)


def test_auto_pic_run_image_generation(monkeypatch):
    sent_photos = []
    deleted = []

    class _FakeBot:
        def send_chat_action(self, cid, act):
            pass

        def reply_to(self, msg, text, **kw):
            return _ns(message_id=555)

        def delete_message(self, cid, mid):
            deleted.append((cid, mid))

        def send_photo(self, **kw):
            sent_photos.append(kw)
            return _ns(message_id=556)

    class _FakeAgnes:
        def generate_image(self, prompt):
            r = _ns(status_code=200, text="", encoding="utf-8")
            r.json = lambda: {"data": [{"url": "https://img.example.com/pic.png"}]}
            return r

    class _FakeHttp:
        def get(self, url, timeout=30):
            return _ns(status_code=200, content=b"\x89PNG\r\n\x1a\n" + b"0" * 500)

    monkeypatch.setattr("services.streaming.rate_limited_reply", lambda m, cat: True)
    monkeypatch.setattr("services.panel_settings.feature_gate_message", lambda *a, **kw: True)

    msg = _ns(chat=_ns(id=777, type="private"), from_user=_ns(id=777), message_id=10)
    ok = fg.run_image_generation(_FakeBot(), msg, "cute astronaut cat", agnes_client=_FakeAgnes(), http_client=_FakeHttp())
    assert ok is True
    assert len(sent_photos) == 1
    assert deleted == [(777, 555)]
    assert "cute astronaut cat" in sent_photos[0]["caption"]


# ============================================================
# 7. Weather Forecast & Islamic Prayer Times
# ============================================================
@pytest.mark.parametrize(
    "text, expected_city",
    [
        ("هوای لندن", "لندن"),
        ("هوای تهران", "تهران"),
        ("آب و هوای شیراز", "شیراز"),
        ("اب و هوای مشهد", "مشهد"),
        ("weather London", "London"),
    ],
)
def test_parse_weather_query(text, expected_city):
    assert wp_svc.parse_weather_query(text) == expected_city


@pytest.mark.parametrize(
    "text, expected_city",
    [
        ("اوقات تهران", "تهران"),
        ("اوقات شرعی مشهد", "مشهد"),
        ("اذان اصفهان", "اصفهان"),
        ("وقت اذان شیراز", "شیراز"),
    ],
)
def test_parse_prayer_query(text, expected_city):
    assert wp_svc.parse_prayer_query(text) == expected_city


def test_fetch_weather_and_prayer_cards_mocked(monkeypatch):
    class _FakeResp:
        def __init__(self, data):
            self.status_code = 200
            self._data = data

        def json(self):
            return self._data

    def _fake_get(url, params=None, timeout=12):
        if "api.open-meteo.com" in url:
            return _FakeResp({
                "current": {
                    "temperature_2m": 18.4,
                    "apparent_temperature": 17.0,
                    "relative_humidity_2m": 62,
                    "wind_speed_10m": 14.5,
                    "weather_code": 2,
                    "is_day": 1,
                    "surface_pressure": 1014,
                },
                "daily": {
                    "time": ["2026-12-16", "2026-12-17", "2026-12-18"],
                    "weather_code": [2, 61, 0],
                    "temperature_2m_max": [20.1, 16.5, 22.0],
                    "temperature_2m_min": [11.2, 9.8, 12.1],
                    "precipitation_probability_max": [15, 80, 5],
                    "sunrise": ["2026-12-16T07:05", "2026-12-17T07:06", "2026-12-18T07:06"],
                    "sunset": ["2026-12-16T16:52", "2026-12-17T16:52", "2026-12-18T16:53"],
                },
            })
        if "api.aladhan.com" in url:
            return _FakeResp({
                "code": 200,
                "data": {
                    "timings": {
                        "Fajr": "05:31",
                        "Sunrise": "07:02",
                        "Dhuhr": "12:04",
                        "Asr": "14:46",
                        "Sunset": "17:06",
                        "Maghrib": "17:25",
                        "Isha": "18:16",
                        "Midnight": "23:18",
                    },
                    "date": {
                        "hijri": {"day": "26", "month": {"en": "Jumada II"}, "year": "1448"}
                    },
                },
            })
        return _FakeResp({})

    monkeypatch.setattr(wp_svc.HTTP, "get", _fake_get)

    w_card = wp_svc.fetch_weather_card("لندن")
    assert "لندن" in w_card and "۱۸" in w_card and "پیش‌بینی" in w_card

    p_card = wp_svc.fetch_prayer_card("مشهد")
    assert "مشهد" in p_card and "اذان صبح" in p_card and "اذان مغرب" in p_card and "۰۵:۳۱" in p_card


# ============================================================
# 8. Admin-Only Custom System Prompt (Personal vs Global)
# ============================================================
def test_admin_custom_system_prompt_personal_vs_global(monkeypatch):
    # Clean slate
    for p in list(persona_svc.list_custom_prompts()):
        persona_svc.delete_custom_prompt(p["id"])
    persona_svc.set_global_custom_prompt(None)

    admin_uid = 1001
    normal_uid = 2002
    monkeypatch.setattr("handlers.shared.is_admin", lambda uid: int(uid) == admin_uid)

    cp1 = persona_svc.add_custom_prompt("شاعر کلاسیک", "تو یک شاعر کلاسیک فارسی هستی و با لحن ادبی پاسخ می‌دهی.", created_by=admin_uid)
    cp2 = persona_svc.add_custom_prompt("منتقد سخت‌گیر", "تو یک منتقد فنی سخت‌گیر و دقیق هستی.", created_by=admin_uid)

    # 1. Personal mode (admin only): applies ONLY to admin, normal user stays on default 'l'
    persona_svc.set_admin_custom_prompt(admin_uid, cp1["id"])
    assert persona_svc.resolve_effective_persona(chat_id=admin_uid, user_id=admin_uid, is_private=True) == f"custom:{cp1['id']}"
    assert persona_svc.resolve_effective_persona(chat_id=-10055, user_id=admin_uid, is_private=False) == f"custom:{cp1['id']}"
    assert persona_svc.resolve_effective_persona(chat_id=normal_uid, user_id=normal_uid, is_private=True) == "l"
    assert persona_svc.resolve_effective_persona(chat_id=-10055, user_id=normal_uid, is_private=False) == "l"

    # 2. Global mode: applies to ALL users & groups, while admin's personal override still wins for admin
    persona_svc.set_global_custom_prompt(cp2["id"])
    assert persona_svc.resolve_effective_persona(chat_id=normal_uid, user_id=normal_uid, is_private=True) == f"custom:{cp2['id']}"
    assert persona_svc.resolve_effective_persona(chat_id=-10055, user_id=normal_uid, is_private=False) == f"custom:{cp2['id']}"
    assert persona_svc.resolve_effective_persona(chat_id=admin_uid, user_id=admin_uid, is_private=True) == f"custom:{cp1['id']}"

    # 3. build_persona_prompt renders the custom system prompt
    rendered = persona_svc.build_persona_prompt(f"custom:{cp1['id']}", "gpt-4o", "DEFAULT_L")
    assert "شاعر کلاسیک فارسی" in rendered
    assert "gpt-4o" in rendered

    # 4. Update & delete cleanup
    persona_svc.update_custom_prompt(cp2["id"], "تو یک مربی برنامه‌نویسی بسیار دقیق و مهربان هستی.")
    assert "مربی برنامه‌نویسی" in persona_svc.get_custom_prompt(cp2["id"])["prompt"]

    persona_svc.delete_custom_prompt(cp1["id"])
    persona_svc.delete_custom_prompt(cp2["id"])
    assert persona_svc.get_global_custom_prompt_id() == ""
    assert persona_svc.get_admin_custom_prompt_id(admin_uid) == ""
    assert persona_svc.resolve_effective_persona(chat_id=normal_uid, user_id=normal_uid, is_private=True) == "l"


# ==========================================================
# FadeHost Production Fixes: TGJU 100-unit JPY, X text-only,
# Pinterest multi-slide carousel, YouTube/Music fallbacks,
# and Vazirmatn Persian+Latin+Table PDF engine.
# ==========================================================


def test_jpy_tgju_100_unit_divisor(monkeypatch):
    """TGJU quotes `price_jpy` per 100 JPY; `get_asset_price('JPY')` MUST divide
    price, 24h high, and 24h low by 100 so 1 JPY is accurate."""
    from services import rates

    rates.clear_rates_cache()
    fake_tgju = {
        "price_dollar_rl": {"p": "2,850,000", "h": "2,860,000", "l": "2,840,000", "dp": "0.2", "dt": "high"},
        "price_jpy": {"p": "1,780,000", "h": "1,790,000", "l": "1,770,000", "dp": "0.5", "dt": "high"},
        # Hypothetical currency with undocumented 100x quote on TGJU
        "price_iqd": {"p": "188,000", "h": "190,000", "l": "186,000", "dp": "0.1", "dt": "high"},
    }
    fake_fx = {"JPY": 160.0, "IQD": 1520.0}
    monkeypatch.setattr(rates, "_fetch_tgju_current", lambda: fake_tgju)
    monkeypatch.setattr(rates, "_fetch_fx_usd_rates", lambda: fake_fx)

    jpy = rates.get_asset_price("JPY")
    assert jpy is not None
    assert abs(jpy["toman"] - 1780.0) < 0.01
    assert abs(jpy["high_toman"] - 1790.0) < 0.01
    assert abs(jpy["low_toman"] - 1770.0) < 0.01

    # Auto-guard catches undocumented 100x quote on IQD (~187.5 Toman expected vs 18,800 raw)
    iqd = rates.get_asset_price("IQD")
    assert iqd is not None
    assert abs(iqd["toman"] - 188.0) < 0.01


def test_twitter_text_only_tweet_skips_ytdlp(monkeypatch):
    """A text-only X/Twitter post (even quoting a video tweet) MUST return
    `text_only: True` with its caption and NEVER invoke yt-dlp."""
    from services import media

    class FakeResp:
        status_code = 200

        def json(self):
            return {
                "code": 200,
                "tweet": {
                    "text": "این یک پست متنی تست است",
                    "author": {"name": "Matin", "screen_name": "MatinSenPai"},
                    "quote": {
                        "text": "Quoted text here",
                        "author": {"screen_name": "petergostev"},
                    },
                },
            }

    def boom_ydl(*a, **kw):
        raise AssertionError("yt-dlp must not be called for text-only tweets")

    monkeypatch.setattr(media.HTTP, "get", lambda *a, **kw: FakeResp())
    monkeypatch.setattr(media.yt_dlp, "YoutubeDL", boom_ydl)

    res = media.download_twitter_media("https://x.com/MatinSenPai/status/2131838817917190431?s=19")
    assert res is not None
    assert res.get("text_only") is True
    assert res["files"] == []
    assert res["outdir"] is None
    assert "این یک پست متنی تست است" in res["caption"]
    assert "@petergostev" in res["caption"]


def test_pinterest_carousel_and_story_extraction_ignores_unrelated_pins():
    """Pinterest Relay JSON extractor must pull ALL slides of the target pin in
    exact order and ignore unrelated `i.pinimg.com/originals/` URLs in the HTML."""
    import json
    from services import media

    payload = {
        "data": {
            "v3GetPinQueryv2": {
                "data": {
                    "entityId": "999888777",
                    "title": "Carousel Test",
                    "description": "Three slides",
                    "carouselData": {
                        "carouselSlots": [
                            {"images_orig": {"url": "https://i.pinimg.com/originals/slide1.jpg"}},
                            {"images": {"orig": {"url": "https://i.pinimg.com/originals/slide2.jpg"}}},
                            {"images_736x": {"url": "https://i.pinimg.com/736x/slide3.jpg"}},
                        ]
                    },
                }
            }
        }
    }
    html_doc = (
        '<img src="https://i.pinimg.com/originals/WRONG_RELATED_PIN.jpg"/>'
        f'<script data-relay-completed-request="true">window.__r("q", {json.dumps(payload)});</script>'
    )
    items, cap = media._extract_pinterest_pin_media(html_doc, target_pin_id="999888777")
    assert [u for u, _ in items] == [
        "https://i.pinimg.com/originals/slide1.jpg",
        "https://i.pinimg.com/originals/slide2.jpg",
        "https://i.pinimg.com/736x/slide3.jpg",
    ]
    assert all(not is_v for _, is_v in items)
    assert "Carousel Test" in cap


def test_youtube_invidious_fallback_when_ytdlp_gated(monkeypatch):
    """When every yt-dlp client hits YouTube's datacenter bot gate, extraction
    falls back to Invidious API and populates direct stream URLs."""
    import yt_dlp
    from services import media

    saved = dict(media._yt_last_good_mode)
    monkeypatch.setitem(media._yt_last_good_mode, "use_cookies", None)
    monkeypatch.setitem(media._yt_last_good_mode, "player_client", "default")

    class AlwaysGateDL:
        def __init__(self, opts):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def extract_info(self, url, download=False):
            raise yt_dlp.utils.DownloadError("ERROR: [youtube] zhgQi9_89MU: Sign in to confirm you're not a bot.")

    monkeypatch.setattr(yt_dlp, "YoutubeDL", AlwaysGateDL)
    monkeypatch.setattr(
        media,
        "_fetch_invidious_video_info",
        lambda vid: {
            "title": "Invidious Fallback Video",
            "_invidious_base": "https://inv.example",
            "formats": [
                {"url": "https://inv.example/v720", "vcodec": "avc1", "acodec": "mp4a", "height": 720, "tbr": 1500, "filesize": 5_000_000},
                {"url": "https://inv.example/aud", "vcodec": "none", "acodec": "mp4a", "abr": 128, "filesize": 1_000_000},
            ],
        } if vid == "zhgQi9_89MU" else None,
    )
    try:
        title, options, reason = media._extract_youtube_qualities("https://youtu.be/zhgQi9_89MU")
        assert reason is None
        assert title == "Invidious Fallback Video"
        assert "v720" in options and options["v720"]["direct_url"] == "https://inv.example/v720"
        assert "audio" in options and options["audio"]["direct_url"] == "https://inv.example/aud"
    finally:
        media._yt_last_good_mode.update(saved)


def test_music_soundcloud_skips_30s_preview_and_succeeds(monkeypatch, tmp_path):
    """Tier 1 SoundCloud search skips <45s Go+ previews and downloads full track cleanly."""
    import os
    import shutil
    from services import music

    def fake_sc(clean_q, req_dir, ffmpeg_path):
        fp = os.path.join(req_dir, "track.mp3")
        with open(fp, "wb") as fh:
            fh.write(b"ID3" + b"\x00" * 4096)
        return {
            "path": fp,
            "title": "Taghdir",
            "performer": "Shadmehr",
            "duration": 278,
            "thumb_url": "",
            "source_url": "https://soundcloud.com/test/taghdir",
        }

    # Verify candidate scoring rejects 30s Go+ previews
    assert music._score_candidate({"title": "Preview", "duration": 30}, "taghdir") < -500
    assert music._score_candidate({"title": "Shadmehr Taghdir", "duration": 278}, "taghdir") > 30

    monkeypatch.setattr(music, "_search_and_download_soundcloud", fake_sc)
    monkeypatch.setattr(music, "_search_and_download_youtube", lambda *a, **kw: (_ for _ in ()).throw(AssertionError("YT should not run when SC succeeds")))
    res = music.search_and_download_song("شادمهر تقدیر")
    assert res is not None
    assert res["title"] == "Taghdir"
    assert res["performer"] == "Shadmehr"
    shutil.rmtree(res["outdir"], ignore_errors=True)


def test_pdf_fpdf_persian_latin_and_markdown_table(tmp_path):
    """Pure-Python Vazirmatn fpdf2 renderer must reshape mixed Persian+Latin lines
    even when Latin chars outnumber Persian, parse Markdown tables, and output a valid PDF."""
    from services import filegen

    # Line where Latin chars outnumber Persian ("گونه" = 4 chars vs "Helianthus annuus" = 17 chars)
    shaped = filegen._reshape_rtl("گونه (Species): Helianthus annuus", base_rtl=True)
    assert "Helianthus annuus" in shaped
    assert "(Species)" in shaped
    assert "گونه" not in shaped  # must be reshaped into presentation forms, never raw unshaped logical text

    md = (
        "> زیرعنوان: گزارش آزمایشی\n\n"
        "> خلاصه اجرایی درباره گل آفتابگردان (Helianthus annuus).\n\n"
        "## ۱. رده‌بندی علمی\n\n"
        "| رده | نام علمی | توضیح |\n"
        "| --- | --- | --- |\n"
        "| سرده | Helianthus | بیش از ۷۰ گونه |\n"
        "| گونه | Helianthus annuus | کروموزوم 2n = 34 |\n\n"
        "- **نکته اول:** تست بولت فارسی و English.\n"
        "1. گام اول آزمایش.\n\n"
        "```python\nx = 2 * 17\n```\n"
    )
    blocks = filegen._parse_markdown_blocks(md)
    btypes = [b["type"] for b in blocks]
    assert "table" in btypes
    assert "callout" in btypes
    assert "code" in btypes
    assert "ul" in btypes
    assert "ol" in btypes

    out_pdf = str(tmp_path / "persian_latin_table.pdf")
    ok = filegen._render_pdf_via_fpdf("تست رده‌بندی (Helianthus)", md, out_pdf)
    assert ok is True
    with open(out_pdf, "rb") as fh:
        raw = fh.read()
    assert raw.startswith(b"%PDF-")
    assert len(raw) > 5000


# ==========================================================
# 5-Feature Upgrade Pack: Web Image Search (count + vs /pic),
# Pinterest mixed video slides, cookies/ auto-detect,
# Games Arena group invite toggle, Admin Image Models + Cloudflare.
# ==========================================================


def test_image_search_parser_count_and_generation_distinction():
    from services import image_search as isvc

    # Web search with Persian digits & word numbers
    q1 = isvc.parse_image_search_query("2 تا عکس از هلو کیتی بفرست")
    assert q1 is not None and q1["count"] == 2 and "هلو کیتی" in q1["query"]

    q2 = isvc.parse_image_search_query("سه تا عکس برج میلاد پیدا کن")
    assert q2 is not None and q2["count"] == 3 and "برج میلاد" in q2["query"]

    q3 = isvc.parse_image_search_query("find 4 photos of Tokyo at night")
    assert q3 is not None and q3["count"] == 4 and "Tokyo at night" in q3["query"]

    q4 = isvc.parse_image_search_query("عکس گربه پرشین بفرست")
    assert q4 is not None and q4["count"] == 1

    # AI image generation requests MUST return None (not hijacked by web search!)
    assert isvc.parse_image_search_query("عکس یک گربه فضانورد روی مریخ بساز") is None
    assert isvc.parse_image_search_query("generate an image of a cybernetic cat") is None
    assert isvc.parse_image_search_query("لوگو طراحی کن") is None


def test_detect_generation_intent_distinguishes_image_search_and_count(monkeypatch):
    from services import filegen

    class FakeClient:
        def generate(self, messages):
            return '{"intent": "image_search", "prompt": "Hello Kitty", "title": "", "count": 2}'

    monkeypatch.setattr("services.llm_profiles.resolve_decision_client", lambda fallback=None: FakeClient())
    res = filegen.detect_generation_intent("2 تا عکس از هلو کیتی بفرست")
    assert res["intent"] == "image_search"
    assert res["count"] == 2
    assert res["prompt"] == "Hello Kitty"


def test_pinterest_mixed_carousel_and_story_video_slides():
    """Pinterest slides with `videoDataV2` (direct MP4 or HLS `.m3u8`) MUST be
    classified as `is_video=True`, NOT downgraded to cover photos."""
    import json
    from services import media

    payload = {
        "data": {
            "v3GetPinQueryv2": {
                "data": {
                    "entityId": "555444333",
                    "title": "Mixed Pin",
                    "storyPinData": {
                        "pages": [
                            {
                                "blocks": [
                                    {"image": {"images_orig": {"url": "https://i.pinimg.com/originals/cover_thumb.jpg"}}},
                                    {
                                        "videoDataV2": {
                                            "videoList720P": {
                                                "v720P": {"url": "https://v1.pinimg.com/videos/mc/720p/slide1.mp4", "width": 720, "height": 1280}
                                            }
                                        }
                                    },
                                ]
                            },
                            {
                                "blocks": [
                                    {"image": {"images_orig": {"url": "https://i.pinimg.com/originals/photo_slide2.jpg"}}}
                                ]
                            },
                            {
                                "blocks": [
                                    {
                                        "video": {
                                            "videoList": {
                                                "V_HLSV4": {"url": "https://v1.pinimg.com/videos/iht/hls/slide3.m3u8", "width": 720, "height": 1280}
                                            }
                                        }
                                    }
                                ]
                            },
                        ]
                    },
                }
            }
        }
    }
    html_doc = f'<script data-relay-completed-request="true">x("q", {json.dumps(payload)});</script>'
    items, _cap = media._extract_pinterest_pin_media(html_doc, target_pin_id="555444333")
    assert items == [
        ("https://v1.pinimg.com/videos/mc/720p/slide1.mp4", True),
        ("https://i.pinimg.com/originals/photo_slide2.jpg", False),
        ("https://v1.pinimg.com/videos/iht/hls/slide3.m3u8", True),
    ]


def test_cookies_folder_auto_detection(tmp_path, monkeypatch):
    import sys
    import config

    cdir = tmp_path / "cookies"
    cdir.mkdir()
    yt_file = cdir / "youtube.txt"
    yt_file.write_text("# Netscape HTTP Cookie File\n.youtube.com\tTRUE\t/\tTRUE\t0\tSID\tabc\n", encoding="utf-8")

    monkeypatch.setattr(config, "COOKIES_DIR", str(cdir))
    monkeypatch.delenv("YOUTUBE_COOKIES_FILE", raising=False)
    # Temporarily bypass pytest guard inside _resolve_cookies_file to test runtime behavior
    orig = sys.modules.pop("pytest", None)
    try:
        found = config._resolve_cookies_file("YOUTUBE_COOKIES_FILE", "youtube.txt")
        assert found == str(yt_file)

        # Even if env var points to a stale/missing path like `/data/youtube_cookies.txt`,
        # auto-detect must fall back to the existing `cookies/youtube.txt`!
        monkeypatch.setenv("YOUTUBE_COOKIES_FILE", "/nonexistent/youtube_cookies.txt")
        found2 = config._resolve_cookies_file("YOUTUBE_COOKIES_FILE", "youtube.txt")
        assert found2 == str(yt_file)
    finally:
        if orig is not None:
            sys.modules["pytest"] = orig


def test_arena_group_invite_toggle_and_manual_send(monkeypatch):
    import asyncio
    from games.hub import ArenaHub, Client

    async def _run():
        hub = ArenaHub()
        sent_events = []
        announced = []

        async def _send(payload):
            sent_events.append(payload)

        c = Client(user_id=12345, name="Tester", scope="g-100999888", send=_send)
        monkeypatch.setattr(
            "services.arena_announce.announce_group_room_invite",
            lambda room, force_private=False: announced.append((room.code, room.public, force_private)) or True,
        )

        # 1. Public room with announce_group=False -> must NOT announce
        r1 = await hub.create_room(c, game="xo", options={}, vs_bot=False, public=True, announce_group=False)
        assert announced == []
        assert r1.invite_sent is False

        # 2. Host clicks manual "Send group invite" from Waiting Room -> announces!
        await hub.send_group_invite(c)
        assert len(announced) == 1
        assert announced[0] == (r1.code, True, True)
        assert r1.invite_sent is True

        # 3. Private room with explicit announce_group=True -> announces with force_private=True!
        r2 = await hub.create_room(c, game="chess", options={}, vs_bot=False, public=False, announce_group=True)
        assert len(announced) == 2
        assert announced[1] == (r2.code, False, True)
        assert r2.invite_sent is True

    asyncio.run(_run())


def test_cloudflare_image_profile_reuse_and_generation(monkeypatch):
    import base64
    from ai import AgnesClient, agnes
    from services import llm_profiles as lp

    # Clean slate for test
    saved_profiles = lp.list_profiles()
    saved_active = lp.get_active_ids()
    try:
        cf_ep = "https://api.cloudflare.com/client/v4/accounts/acc123456/ai/v1"
        p_chat = lp.add_profile(cf_ep, "cf-secret-token-9999", "@cf/meta/llama-3.3-70b-instruct-fp8-fast", kind="chat")
        saved_eps = lp.list_saved_endpoints()
        assert any(e["endpoint"] == cf_ep and e["is_cloudflare"] is True for e in saved_eps)

        # Discover Cloudflare Text-to-Image models even when live models/search returns 403
        class Fake403:
            status_code = 403
            text = "forbidden"

        monkeypatch.setattr(lp.HTTP, "get", lambda *a, **kw: Fake403())
        disc = lp.discover_image_models(cf_ep, "cf-secret-token-9999")
        assert disc["ok"] is True
        assert "@cf/black-forest-labs/flux-1-schnell" in disc["models"]

        # Add image profile reusing exact same endpoint + key and activate as active image model
        p_img = lp.add_profile(cf_ep, "cf-secret-token-9999", "@cf/black-forest-labs/flux-1-schnell", kind="image")
        lp.switch_profile("image", p_img["id"])
        assert lp.get_active_ids()["image"] == p_img["id"]
        assert agnes.get_active_image_config()["image_model"] == "@cf/black-forest-labs/flux-1-schnell"
        # Image profiles should NOT appear in user `/model` chat picker
        assert all(x["id"] != p_img["id"] for x in lp.list_selectable_profiles(include_admin=True))

        # Verify Cloudflare Workers AI POST URL + JSON base64 extraction
        posted = {}
        png_bytes = b"\x89PNG\r\n\x1a\n" + b"\x00" * 256

        class FakeSession:
            def post(self, url, json=None, files=None, headers=None, timeout=None):
                posted["url"] = url
                posted["json"] = json
                posted["files"] = files
                posted["headers"] = headers

                class Resp:
                    status_code = 200
                    headers = {"Content-Type": "application/json"}
                    content = b""
                    encoding = "utf-8"

                    def json(self):
                        return {"success": True, "result": {"image": base64.b64encode(png_bytes).decode()}}

                return Resp()

        cli = AgnesClient(FakeSession(), cf_ep, cf_ep, lambda: {}, lambda: {})
        cli.configure_image(cf_ep, "@cf/black-forest-labs/flux-1-schnell", "cf-secret-token-9999")
        resp = cli.generate_image("cyberpunk cat")
        assert posted["url"] == "https://api.cloudflare.com/client/v4/accounts/acc123456/ai/run/@cf/black-forest-labs/flux-1-schnell"
        assert posted["json"]["prompt"] == "cyberpunk cat"
        assert posted["headers"]["Authorization"] == "Bearer cf-secret-token-9999"
        extracted = cli.extract_image_bytes(resp)
        assert extracted == png_bytes

        # Also verify raw binary `image/png` response (e.g. Cloudflare SDXL-Lightning)
        class RawPngResp:
            status_code = 200
            headers = {"Content-Type": "image/png"}
            content = png_bytes

        assert cli.extract_image_bytes(RawPngResp()) == png_bytes

        lp.delete_profile(p_img["id"])
        lp.delete_profile(p_chat["id"])
    finally:
        # Restore active image default
        lp.switch_profile("image", saved_active.get("image") or None)


# ==========================================================
# Guest Mode Full Feature Parity Tests
# ==========================================================


def test_guest_mode_rates_song_images_weather_pdf_pic_and_social(monkeypatch, tmp_path):
    from types import SimpleNamespace
    from telebot import types as tb_types
    from handlers import surfaces

    class FakeGuestBot:
        def __init__(self):
            self.answered = []
            self.deleted = []
            self._mid = 100

        def send_photo(self, chat_id, payload, **kw):
            self._mid += 1
            return SimpleNamespace(
                message_id=self._mid,
                photo=[SimpleNamespace(file_id=f"PH_{self._mid}", file_unique_id=f"UPH_{self._mid}")],
            )

        def send_audio(self, chat_id, payload, **kw):
            self._mid += 1
            return SimpleNamespace(
                message_id=self._mid,
                audio=SimpleNamespace(file_id=f"AUD_{self._mid}", file_unique_id=f"UAUD_{self._mid}"),
            )

        def send_document(self, chat_id, payload, **kw):
            self._mid += 1
            return SimpleNamespace(
                message_id=self._mid,
                document=SimpleNamespace(file_id=f"DOC_{self._mid}", file_unique_id=f"UDOC_{self._mid}"),
            )

        def delete_message(self, chat_id, msg_id):
            self.deleted.append((chat_id, msg_id))

        def answer_guest_query(self, qid, result):
            self.answered.append((qid, result))

    fb = FakeGuestBot()
    monkeypatch.setattr(surfaces, "OWNER_ID", 999)
    monkeypatch.setattr(surfaces, "get_bot_identity", lambda: {"id": 777, "username": "TheLLawlietBot"})
    monkeypatch.setattr(surfaces, "_feature_allows_surface", lambda *a, **kw: True)
    monkeypatch.setattr(surfaces, "is_admin", lambda uid: True)
    monkeypatch.setattr(
        surfaces.agnes, "generate",
        lambda msgs: (_ for _ in ()).throw(AssertionError("LLM must NOT be called for direct Guest utilities")),
    )

    def _mk_msg(text, qid):
        return SimpleNamespace(
            guest_query_id=qid,
            text=text,
            caption=None,
            from_user=SimpleNamespace(id=555),
            chat=SimpleNamespace(type="supergroup", id=-100123),
            reply_to_message=None,
        )

    # 1. Guest Rate Card (`@TheLLawlietBot دلار`) -> CachedPhoto with PNG card!
    monkeypatch.setattr(
        "services.rates.build_rate_response_with_image",
        lambda q: ("🇺🇸 **دلار آمریکا**: `۲۸۵,۰۰۰ تومان`", b"\x89PNG\r\n\x1a\n" + b"\x00" * 64),
    )
    surfaces._handle_guest_message_generic(fb, _mk_msg("@TheLLawlietBot دلار", "q_rate"), is_light=False)
    assert len(fb.answered) == 1
    assert isinstance(fb.answered[-1][1], tb_types.InlineQueryResultCachedPhoto)
    assert fb.deleted, "storage message must be cleaned up"

    # 2. Guest Song Download (`@TheLLawlietBot آهنگ تقدیر از شادمهر`) -> CachedAudio!
    song_dir = tmp_path / "gsong"
    song_dir.mkdir()
    mp3 = song_dir / "t.mp3"
    mp3.write_bytes(b"ID3" + b"\x00" * 2048)
    monkeypatch.setattr(
        "services.music.search_and_download_song",
        lambda q: {
            "path": str(mp3), "title": "تقدیر", "performer": "شادمهر",
            "duration": 240, "thumb_bytes": None, "outdir": str(song_dir),
        },
    )
    surfaces._handle_guest_message_generic(fb, _mk_msg("@TheLLawlietBot آهنگ تقدیر از شادمهر", "q_song"), is_light=False)
    assert isinstance(fb.answered[-1][1], tb_types.InlineQueryResultCachedAudio)

    # 3. Guest Multi-Image Web Search (`@TheLLawlietBot 2 تا عکس از هلو کیتی بفرست`) -> Rich Collage!
    monkeypatch.setattr(
        "services.image_search.fetch_web_images",
        lambda q, count=1: [
            {"bytes": b"\xff\xd8\xff\xe0" + b"\x00" * 64, "url": "http://1", "source": "bing"},
            {"bytes": b"\xff\xd8\xff\xe0" + b"\x00" * 64, "url": "http://2", "source": "bing"},
        ][:count],
    )
    surfaces._handle_guest_message_generic(fb, _mk_msg("@TheLLawlietBot 2 تا عکس از هلو کیتی بفرست", "q_img2"), is_light=False)
    res_img = fb.answered[-1][1]
    assert isinstance(res_img, tb_types.InlineQueryResultArticle)
    assert "collage" in res_img.to_json()

    # 4. Guest Weather (`@TheLLawlietBot هوای لندن`) -> Rich text card!
    monkeypatch.setattr("services.weather_prayer.fetch_weather_card", lambda city: f"🌤 هوای {city}: آفتابی")
    surfaces._handle_guest_message_generic(fb, _mk_msg("@TheLLawlietBot هوای لندن", "q_wx"), is_light=False)
    assert isinstance(fb.answered[-1][1], tb_types.InlineQueryResultArticle)

    # 5. Guest `/pic` -> CachedPhoto!
    class FakeImgResp:
        status_code = 200
        headers = {"Content-Type": "image/png"}
        content = b"\x89PNG\r\n\x1a\n" + b"\x00" * 64

    monkeypatch.setattr(surfaces.agnes, "generate_image", lambda p: FakeImgResp())
    surfaces._handle_guest_message_generic(fb, _mk_msg("@TheLLawlietBot /pic cyberpunk cat", "q_pic"), is_light=False)
    assert isinstance(fb.answered[-1][1], tb_types.InlineQueryResultCachedPhoto)

    # 6. Guest PDF Generation -> CachedDocument!
    pdf_dir = tmp_path / "gpdf"
    pdf_dir.mkdir()
    pdf_fp = pdf_dir / "guide.pdf"
    pdf_fp.write_bytes(b"%PDF-1.4\n" + b"0" * 1024)
    monkeypatch.setattr(
        "services.filegen.detect_generation_intent",
        lambda txt: {"intent": "pdf", "prompt": txt, "title": "راهنمای پایتون", "count": 1},
    )
    monkeypatch.setattr(
        "services.filegen.generate_pdf_artifact",
        lambda prompt, title_hint="", client=None: {
            "path": str(pdf_fp), "filename": "guide.pdf", "title": "راهنمای پایتون",
            "engine": "fpdf2", "outdir": str(pdf_dir),
        },
    )
    surfaces._handle_guest_message_generic(fb, _mk_msg("@TheLLawlietBot یه پی دی اف درباره پایتون بساز", "q_pdf"), is_light=False)
    assert isinstance(fb.answered[-1][1], tb_types.InlineQueryResultCachedDocument)

    # 7. Guest Text-Only X/Twitter link -> clean tweet text!
    monkeypatch.setattr(
        "services.media.download_twitter_media",
        lambda u: {"files": [], "caption": "توییت تست", "text_only": True, "outdir": None},
    )
    surfaces._handle_guest_message_generic(fb, _mk_msg("@TheLLawlietBot https://x.com/user/status/1234567890", "q_tw"), is_light=False)
    assert isinstance(fb.answered[-1][1], tb_types.InlineQueryResultArticle)
    assert "توییت تست" in fb.answered[-1][1].input_message_content.message_text


def test_cloudflare_deprecated_models_filtered_and_image_error_formatting(monkeypatch):
    from types import SimpleNamespace
    from ai import AgnesClient
    from services import llm_profiles as lp

    # Deprecated Cloudflare models must not be in curated defaults
    assert "@cf/bytedance/stable-diffusion-xl-lightning" not in lp.CLOUDFLARE_IMAGE_MODELS
    assert "@cf/stabilityai/stable-diffusion-xl-base-1.0" not in lp.CLOUDFLARE_IMAGE_MODELS
    assert "@cf/black-forest-labs/flux-1-schnell" in lp.CLOUDFLARE_IMAGE_MODELS
    assert "@cf/black-forest-labs/flux-2-klein-9b" in lp.CLOUDFLARE_IMAGE_MODELS

    # Cloudflare /models/search with deprecated property is filtered out
    class FakeSearchResp:
        status_code = 200

        def json(self):
            return {
                "result": [
                    {"name": "@cf/bytedance/stable-diffusion-xl-lightning", "properties": [{"property_id": "deprecated", "value": "true"}]},
                    {"name": "@cf/vendor/custom-new-img-model", "properties": []},
                ]
            }

    monkeypatch.setattr(lp.HTTP, "get", lambda *a, **kw: FakeSearchResp())
    disc = lp.discover_image_models("https://api.cloudflare.com/client/v4/accounts/acc1/ai/v1", "tok")
    assert disc["ok"] is True
    assert "@cf/bytedance/stable-diffusion-xl-lightning" not in disc["models"]
    assert "@cf/vendor/custom-new-img-model" in disc["models"]

    # Low-cost probe uses steps=1 & 256x256
    posted = {}

    class FakeSession:
        def post(self, url, json=None, files=None, headers=None, timeout=None):
            posted["url"] = url
            posted["json"] = json
            posted["files"] = files
            return SimpleNamespace(status_code=200, headers={}, content=b"", text="")

    cli = AgnesClient(FakeSession(), "https://x", "https://x", lambda: {}, lambda: {})
    cli.configure_image("https://api.cloudflare.com/client/v4/accounts/acc1/ai/v1", "@cf/leonardo/lucid-origin", "tok")
    cli.generate_image("blue dot", probe=True)
    assert posted["json"]["steps"] == 1
    assert posted["json"]["width"] == 256

    # Friendly error formatting: 429 neurons & 410 deprecated are operational (not system bugs)
    r429 = SimpleNamespace(status_code=429, text='{"errors":[{"message":"AiError: you have used up your daily free allocation of 10,000 neurons"}]}')
    msg429, is_bug429 = AgnesClient.format_image_api_error(r429)
    assert is_bug429 is False
    assert "۱۰,۰۰۰" in msg429 and "flux-1-schnell" in msg429

    r410 = SimpleNamespace(status_code=410, text='{"errors":[{"message":"AiError: Model has been deprecated"}]}')
    msg410, is_bug410 = AgnesClient.format_image_api_error(r410)
    assert is_bug410 is False
    assert "410" in msg410

    r500 = SimpleNamespace(status_code=500, text="internal server error")
    _msg500, is_bug500 = AgnesClient.format_image_api_error(r500)
    assert is_bug500 is True


def test_music_engine_rejects_remixes_beats_and_picks_original_track():
    from services import music

    # Derivative rejection when user asks for original song
    assert music._has_unwanted_derivative("Blinding Lights - The Weeknd (SPARKZ Remix)", "SPARKZ", "blinding lights the weeknd") is True
    assert music._has_unwanted_derivative("Blinding Lights (Instrumental)", "The Weeknd", "blinding lights the weeknd") is True
    assert music._has_unwanted_derivative("BLINDING LIGHTS x FLASHING LIGHTS", "DJ", "blinding lights the weeknd") is True
    assert music._has_unwanted_derivative("شادمهر عقیلی - تقدیر - بی کلام", "Alireza", "شادمهر عقیلی تقدیر") is True
    assert music._has_unwanted_derivative("Blinding Lights", "The Weeknd", "blinding lights the weeknd") is False
    # Allowed when user explicitly asks for remix or instrumental
    assert music._has_unwanted_derivative("Blinding Lights (SPARKZ Remix)", "SPARKZ", "blinding lights remix") is False
    assert music._has_unwanted_derivative("شادمهر عقیلی - تقدیر - بی کلام", "Alireza", "شادمهر عقیلی تقدیر بی کلام") is False

    # Scoring ranks official studio original way above remix, instrumental, loop, and wrong song
    canon = {"artist": "The Weeknd", "title": "Blinding Lights", "duration": 200, "cover_url": ""}
    s_orig = music._score_candidate(
        {"title": "Blinding Lights", "uploader": "The Weeknd - Topic", "duration": 200, "view_count": 50_000_000},
        "blinding lights the weeknd", canonical=canon,
    )
    s_inst = music._score_candidate(
        {"title": "Blinding Lights (Instrumental)", "uploader": "The Weeknd", "duration": 202},
        "blinding lights the weeknd", canonical=canon,
    )
    s_rmx = music._score_candidate(
        {"title": "Blinding Lights - The Weeknd (SPARKZ Remix)", "uploader": "SPARKZ", "duration": 204},
        "blinding lights the weeknd", canonical=canon,
    )
    s_loop = music._score_candidate(
        {"title": "The Weeknd - Blinding Lights full", "uploader": "Minh Prime", "duration": 762},
        "blinding lights the weeknd", canonical=canon,
    )
    assert s_orig > 100
    assert s_inst < 0
    assert s_rmx < 0
    assert s_loop <= -1000

    # Persian normalization (tatweel + missing title token penalty)
    s_fa_right = music._score_candidate(
        {"title": "شادمهر عقیلی - تقدیر", "uploader": "NavaMusic", "duration": 278},
        "شادمهر عقیلی تقدیر",
    )
    s_fa_wrong_song = music._score_candidate(
        {"title": "شادمهر عقیلـی - ستـاره", "uploader": "Ala1", "duration": 296},
        "شادمهر عقیلی تقدیر",
    )
    s_fa_inst = music._score_candidate(
        {"title": "شادمهر عقیلی - تقدیر - بی کلام", "uploader": "Alireza", "duration": 273},
        "شادمهر عقیلی تقدیر",
    )
    assert s_fa_right > s_fa_wrong_song
    assert s_fa_right > 40 and s_fa_inst < 0


def test_pdf_table_pipe_escaping_refusal_strip_ganjoor_and_harakat():
    from services import filegen

    # 1. Backtick-wrapped pipe and escaped pipe in Markdown table must not spawn phantom columns
    md = (
        "| نشانه | معنا | نمونه |\n"
        "|---|---|---|\n"
        "| — | هجای بلند | سا |\n"
        "| `|` | مرز پای عروضی | ساقی \\| حدیث |\n"
    )
    blocks = filegen._parse_markdown_blocks(md)
    tbl = [b for b in blocks if b["type"] == "table"][0]
    assert len(tbl["headers"]) == 3
    assert all(len(r) == 3 for r in tbl["rows"])
    assert tbl["rows"][1][0] == "`|`"

    # 2. PDF refusal lines stripped cleanly
    bad_md = (
        "# تقطیع غزل‌های ۱۱ تا ۲۰ حافظ\n"
        "> یادداشت: امکان ساخت فایل PDF واقعی برای من وجود ندارد. این متن را در هر ویرایشگر Markdown باز کنید.\n"
        "## ۱. غزل شماره ۱۱\n"
        "ساقی به نور باده برافروز جام ما\n"
    )
    cleaned = filegen._strip_pdf_refusal_lines(bad_md)
    assert "امکان ساخت فایل PDF" not in cleaned
    assert "ساقی به نور باده برافروز جام ما" in cleaned

    # 3. Ganjoor poem range extraction
    greq = filegen._extract_ganjoor_request("ال از غزل ۱۱ تا ۲۰ حافظ رو تقطیع کن کلمات و هجایی به صورت پی دی اف بفرست")
    assert greq is not None
    assert greq[0] == "/hafez/ghazal/sh"
    assert greq[2] == list(range(11, 21))

    # 4. Combining harakat stay right after their base consonant in visual string (never after '-')
    vis = filegen._reshape_rtl("حَ-دی-ثِ", base_rtl=True)
    assert "-َ" not in vis and "-ِ" not in vis
