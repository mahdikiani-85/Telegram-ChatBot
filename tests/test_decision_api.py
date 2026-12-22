"""Tests for Google Gemini Decision 2 (Decisions API) integration,
explicit-search bug fixes, two-tier query routing, fact gating, and /admin UI."""
from __future__ import annotations

from types import SimpleNamespace

import pytest

import config
from services import decision_api as dec
from services import filegen as fg
from services import panel_settings as ps
from services import search as search_mod


class _FakeResp:
    def __init__(self, status_code=200, payload=None, text=""):
        self.status_code = status_code
        self._payload = payload or {}
        self.text = text
        self.encoding = "utf-8"

    def json(self):
        return self._payload


@pytest.fixture(autouse=True)
def _reset_dec_settings(monkeypatch):
    monkeypatch.setattr(config, "GEMINI_DECISION_API_KEY", "", raising=False)
    monkeypatch.setattr(config, "GEMINI_DECISION_MODEL", "gemini-decision-2", raising=False)
    monkeypatch.setattr(config, "GEMINI_DECISION_ENABLED", True, raising=False)
    dec.clear_panel_overrides()
    yield
    dec.clear_panel_overrides()


def test_config_priority_and_masking(monkeypatch):
    monkeypatch.setattr(config, "GEMINI_DECISION_API_KEY", "envkey1234567890", raising=False)
    cfg = dec.get_config()
    assert cfg["active"] is True
    assert cfg["key_source"] == "env"
    assert cfg["masked_key"] == "envk•••7890"
    assert "123456" not in cfg["masked_key"]

    dec.set_api_key("panelkey99998888")
    dec.set_model("gemini-decision-1")
    cfg2 = dec.get_config()
    assert cfg2["key_source"] == "panel"
    assert cfg2["model"] == "gemini-decision-1"
    assert cfg2["model_source"] == "panel"

    dec.set_enabled(False)
    assert dec.is_active() is False

    dec.clear_panel_overrides()
    cfg3 = dec.get_config()
    assert cfg3["key_source"] == "env"
    assert cfg3["model"] == "gemini-decision-2"
    assert cfg3["active"] is True


def test_decide_turn_parses_multimodal_and_sends_x_goog_key(monkeypatch):
    dec.set_api_key("secret-test-key-xyz")
    captured = {}

    def _fake_post(url, json=None, headers=None, timeout=None):
        captured["url"] = url
        captured["json"] = json
        captured["headers"] = headers
        return _FakeResp(
            200,
            {
                "answers": {
                    "route": {"choice": "image_gen", "confidence": 0.92},
                    "explicit_search": {"noul": 0.88, "confidence": 0.95},
                    "needs_live_search": {"noul": 0.91, "confidence": 0.94},
                    "query_needs_rewrite": {"noul": 0.25, "confidence": 0.80},
                    "search_topic": {"choice": "finance", "confidence": 0.89},
                    "search_time_range": {"choice": "day", "confidence": 0.86},
                    "image_count": {"choice": "1", "confidence": 0.99},
                    "worth_remembering": {"noul": 0.12, "confidence": 0.93},
                }
            },
        )

    monkeypatch.setattr(dec.HTTP, "post", _fake_post)

    img_part = {"type": "image_url", "image_url": {"url": "data:image/jpeg;base64,AAA111BBB"}}
    res = dec.decide_turn("این محصول قیمتش چنده؟", image_part=img_part, allow_actions=False)

    assert captured["url"].endswith("/v1beta/decisions")
    assert captured["headers"]["x-goog-api-key"] == "secret-test-key-xyz"
    assert isinstance(captured["json"]["input"], list)
    assert captured["json"]["input"][0] == {"type": "image", "mime_type": "image/jpeg", "data": "AAA111BBB"}
    # Safety guard: photo turn never hijacks to image_gen, but DOES trigger web_search
    assert res is not None
    assert res["route"] == "web_search"
    assert res["should_search"] is True
    assert res["search_topic"] == "finance"
    assert res["search_time_range"] == "day"
    assert res["worth_remembering"] is False


def test_decide_turn_fails_gracefully_without_leaking_key(monkeypatch):
    dec.set_api_key("super-secret-gemini-key")

    def _fake_post(url, json=None, headers=None, timeout=None):
        return _FakeResp(403, text="bad key super-secret-gemini-key")

    monkeypatch.setattr(dec.HTTP, "post", _fake_post)
    assert dec.decide_turn("سلام") is None
    st = dec.get_stats()
    assert "super-secret-gemini-key" not in st["last_error"]


def test_explicit_search_never_drops_on_broken_llm_json(monkeypatch):
    monkeypatch.setattr(search_mod, "TAVILY_API_KEY", "tvly-test")

    class _BrokenClient:
        def generate(self, _msgs):
            return "not json at all!!!"

    monkeypatch.setattr("services.llm_profiles.resolve_decision_client", lambda fallback=None: _BrokenClient())

    should, q = search_mod.decide_web_search("لطفاً سرچ کن قیمت جدید آیفون ۱۷")
    assert should is True
    assert "آیفون" in q
    assert "سرچ" not in q


def test_explicit_search_overrides_pure_datetime_guard():
    assert search_mod.is_pure_datetime_question("امروز چندمه؟") is True
    assert search_mod.is_pure_datetime_question("سرچ کن امروز چه خبره") is False


def test_maybe_web_search_uses_decision_hint_zero_llm_when_no_rewrite(monkeypatch):
    monkeypatch.setattr(search_mod, "TAVILY_API_KEY", "tvly-test")
    monkeypatch.setattr(search_mod.tavily_budget, "try_consume", lambda: True)

    llm_called = {"n": 0}

    def _fail_llm(_txt):
        llm_called["n"] += 1
        raise AssertionError("Rewrite LLM should NOT be called when query_needs_rewrite=False")

    monkeypatch.setattr(search_mod, "_rewrite_search_query_with_llm", _fail_llm)
    captured = {}

    def _fake_tavily(query, *, topic=None, time_range=None, **_k):
        captured["query"] = query
        captured["topic"] = topic
        captured["time_range"] = time_range
        return "- BTC 100k", 1

    monkeypatch.setattr(search_mod, "tavily_web_search_with_count", _fake_tavily)

    hint = {
        "source": "gemini_decision",
        "should_search": True,
        "query_needs_rewrite": False,
        "search_topic": "finance",
        "search_time_range": "day",
    }
    res = search_mod.maybe_web_search("لطفا قیمت بیت کوین رو سرچ کن", decision_hint=hint)
    assert "BTC 100k" in res
    assert llm_called["n"] == 0
    assert captured["topic"] == "finance"
    assert captured["time_range"] == "day"
    assert "بیت کوین" in captured["query"]


def test_maybe_web_search_rewrite_failure_falls_back_to_cleaned_query(monkeypatch):
    monkeypatch.setattr(search_mod, "TAVILY_API_KEY", "tvly-test")
    monkeypatch.setattr(search_mod.tavily_budget, "try_consume", lambda: True)
    monkeypatch.setattr(search_mod, "_rewrite_search_query_with_llm", lambda _t: "")

    captured = {}

    def _fake_tavily(query, **_k):
        captured["query"] = query
        return "- result", 1

    monkeypatch.setattr(search_mod, "tavily_web_search_with_count", _fake_tavily)

    hint = {
        "source": "gemini_decision",
        "should_search": True,
        "query_needs_rewrite": True,
        "search_topic": "news",
        "search_time_range": "week",
    }
    res = search_mod.maybe_web_search("توی گوگل سرچ کن آخرین آپدیت پایتون", decision_hint=hint)
    assert "result" in res
    assert "پایتون" in captured["query"]


def test_filegen_uses_decision_hint_without_regex_blind_spot(monkeypatch):
    monkeypatch.setattr(fg, "refine_image_prompt", lambda txt: "epic cinematic cover art")

    hint_img = {"source": "gemini_decision", "route": "image_gen", "image_count": 1}
    r1 = fg.detect_generation_intent("یه کاور خفن برای کانالم آماده کن", decision_hint=hint_img)
    assert r1["intent"] == "image"
    assert r1["prompt"] == "epic cinematic cover art"

    hint_search = {"source": "gemini_decision", "route": "image_search", "image_count": 3}
    r2 = fg.detect_generation_intent("سه تا منظره برفی از آلپ", decision_hint=hint_search)
    assert r2["intent"] == "image_search"
    assert r2["count"] == 3
    assert "آلپ" in r2["prompt"]

    hint_chat = {"source": "gemini_decision", "route": "chat", "image_count": 1}
    r3 = fg.detect_generation_intent("یه عکس برام بساز", decision_hint=hint_chat)
    assert r3["intent"] == "none"


def test_panel_ext_gdec_controls_work(monkeypatch):
    from handlers import panel_ext as pext
    from sessions import PANEL_LLM_GDEC_KEY, _panel_input_sessions

    owner_id = 999001
    monkeypatch.setattr(pext, "is_owner", lambda uid: uid == owner_id)
    deleted = []
    sent = []
    monkeypatch.setattr(pext.bot, "delete_message", lambda cid, mid: deleted.append((cid, mid)))
    monkeypatch.setattr(pext, "_safe_reply_to", lambda b, m, text, **kw: sent.append(text))

    msg = SimpleNamespace(
        from_user=SimpleNamespace(id=owner_id),
        chat=SimpleNamespace(id=owner_id, type="private"),
        message_id=42,
        text="AIzaSyTestPanelKey1234",
    )
    handled = pext.handle_ext_text_input(msg, {"state": PANEL_LLM_GDEC_KEY})
    assert handled is True
    assert deleted == [(owner_id, 42)]  # Secret message deleted immediately
    assert dec.get_config()["key_source"] == "panel"
    assert "AIzaSyTestPanelKey1234" not in " ".join(sent)

    # Probe helper succeeds with mocked HTTP
    monkeypatch.setattr(
        dec.HTTP,
        "post",
        lambda *a, **k: _FakeResp(200, {"answers": {"ping": {"noul": 0.94, "confidence": 0.97}}}),
    )
    probe = dec.probe_connection()
    assert probe["ok"] is True
    assert probe["prob"] == pytest.approx(0.94)

    # Ensure toggle flips and persists
    dec.set_enabled(False)
    assert ps.get_setting(dec.SETTING_KEY_ENABLED) == "0"
    _panel_input_sessions.discard(owner_id)
