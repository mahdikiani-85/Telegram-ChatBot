"""Comprehensive tests for extended Admin Panel controls:
- Multi-channel Force-Join (caching, exemptions, scope, fail-open, fsub_check, channel verify)
- Global & per-user Daily Quotas (Iran date, overrides, unlimited -1, VIP/admin exemptions)
- Temporary Mute, VIP status, Per-User Feature Blocks (with admin protection)
- Security Center (VIP-only lock, anti-spam tuning, strict admin/owner access guards)
"""
from __future__ import annotations

import types as std_types

import pytest

from db import repo
from handlers import panel, shared
from limits import spam_tracker
from services import panel_controls as pc
from services import panel_settings as ps


def _ns(**kw):
    return std_types.SimpleNamespace(**kw)


def _user(uid, name="تست"):
    return _ns(id=uid, is_bot=False, first_name=name, username=f"u{uid}")


def _msg(uid, chat_id=None, chat_type="private", text="سلام"):
    cid = uid if chat_id is None else chat_id
    return _ns(
        message_id=10,
        from_user=_user(uid),
        chat=_ns(id=cid, type=chat_type),
        text=text,
        content_type="text",
    )


def _update_msg(uid, chat_id=None, chat_type="private", text="سلام"):
    return _ns(
        message=_msg(uid, chat_id=chat_id, chat_type=chat_type, text=text),
        edited_message=None,
        callback_query=None,
        inline_query=None,
        chosen_inline_result=None,
        guest_message=None,
    )


@pytest.fixture(autouse=True)
def clean_panel_state(monkeypatch):
    import config

    monkeypatch.setattr(config, "OWNER_ID", 1, raising=False)
    monkeypatch.setattr(shared, "ADMIN_IDS", (1,), raising=False)
    monkeypatch.setattr(shared, "OWNER_ID", 1, raising=False)
    shared.invalidate_identity_caches()
    ps.clear_settings_cache()
    pc.clear_all_caches()
    # Wipe test-scoped keys cleanly
    with repo._write_lock:
        conn = repo._connect()
        conn.execute(
            "DELETE FROM panel_settings WHERE key LIKE 'fsub.%' "
            "OR key LIKE 'daily.%' OR key LIKE 'vip.%' OR key LIKE 'mute.%' "
            "OR key LIKE 'ublock.%' OR key LIKE 'sec.%'"
        )
        conn.execute("DELETE FROM user_daily_usage")
        conn.commit()
    ps.clear_settings_cache()
    pc.clear_all_caches()
    yield
    ps.clear_settings_cache()
    pc.clear_all_caches()


# ======================================================================
# Force-Join
# ======================================================================
def test_force_join_blocks_non_member_caches_and_exempts_vip_and_admin():
    calls = []

    class FakeBot:
        def __init__(self):
            self.passed = []
            self.sent = []
            self.members = {}

        def get_chat_member(self, cid, uid):
            calls.append((str(cid), uid))
            status = self.members.get((str(cid), uid), "left")
            return _ns(status=status, is_member=(status != "left"))

        def send_message(self, cid, text, **kw):
            self.sent.append((cid, text, kw))

        def process_new_updates(self, updates):
            self.passed.extend(updates)

    fb = FakeBot()
    ps.install_central_gate(fb)

    pc.add_fsub_channel("-100111", "کانال تست", "https://t.me/testchan")
    pc.set_fsub_enabled(True)
    pc.set_fsub_scope("private")

    # 1) Non-member in private -> blocked, cached on second try
    fb.process_new_updates([_update_msg(5001)])
    assert len(fb.passed) == 0
    assert len(calls) == 1

    fb.process_new_updates([_update_msg(5001)])
    assert len(fb.passed) == 0
    assert len(calls) == 1, "60s membership cache must prevent duplicate get_chat_member calls"

    # 2) Group message passes when scope='private'
    fb.process_new_updates([_update_msg(5001, chat_id=-100999, chat_type="supergroup")])
    assert len(fb.passed) == 1

    # 3) Switch scope='all' -> group message is blocked too
    pc.set_fsub_scope("all")
    fb.process_new_updates([_update_msg(5001, chat_id=-100999, chat_type="supergroup")])
    assert len(fb.passed) == 1

    # 4) Admin and VIP always bypass Force-Join
    pc.set_vip(5002, True)
    fb.process_new_updates([_update_msg(1), _update_msg(5002)])
    assert len(fb.passed) == 3

    # 5) Once user joins and cache clears, user passes
    fb.members[("-100111", 5001)] = "member"
    pc.clear_fsub_cache(5001)
    fb.process_new_updates([_update_msg(5001)])
    assert len(fb.passed) == 4


def test_force_join_fail_open_and_channel_verification():
    class BrokenBot:
        def get_chat_member(self, cid, uid):
            raise RuntimeError("telegram network error")

    pc.add_fsub_channel("-100222", "کانال خطا", "https://t.me/err")
    pc.set_fsub_enabled(True)
    assert pc.missing_fsub_channels(BrokenBot(), 6001) == []

    class VerifyBot:
        def __init__(self, bot_status):
            self.bot_status = bot_status

        def get_chat(self, target):
            return _ns(id=-100777, title="کانال اصلی", username="mainchan", invite_link=None)

        def get_me(self):
            return _ns(id=999)

        def get_chat_member(self, cid, uid):
            return _ns(status=self.bot_status)

    with pytest.raises(ValueError):
        pc.verify_channel_for_fsub(VerifyBot("member"), "@mainchan")

    info = pc.verify_channel_for_fsub(VerifyBot("administrator"), "@mainchan")
    assert info["chat_id"] == "-100777"
    assert info["url"] == "https://t.me/mainchan"


# ======================================================================
# Daily Quota (Global & Per-User)
# ======================================================================
def test_daily_quota_global_and_per_user_overrides():
    pc.set_global_daily_limit("chat", 2)

    # Regular user gets 2 messages, 3rd blocked
    assert pc.check_and_consume_daily_quota(7001, "chat") == (True, 1, 2)
    assert pc.check_and_consume_daily_quota(7001, "chat") == (True, 2, 2)
    assert pc.check_and_consume_daily_quota(7001, "chat") == (False, 2, 2)

    # Custom per-user cap (4) overrides global (2)
    pc.set_user_daily_override(7001, "chat", 4)
    assert pc.check_and_consume_daily_quota(7001, "chat") == (True, 3, 4)
    assert pc.check_and_consume_daily_quota(7001, "chat") == (True, 4, 4)
    assert pc.check_and_consume_daily_quota(7001, "chat") == (False, 4, 4)

    # Unlimited (-1) override bypasses global cap
    pc.set_user_daily_override(7001, "chat", -1)
    assert pc.check_and_consume_daily_quota(7001, "chat") == (True, 0, 0)

    # Admin & VIP always bypass
    pc.set_vip(7002, True)
    assert pc.check_and_consume_daily_quota(1, "chat") == (True, 0, 0)
    assert pc.check_and_consume_daily_quota(7002, "chat") == (True, 0, 0)

    # Media category covers both instagram and youtube
    pc.set_global_daily_limit("media", 1)
    assert pc.check_and_consume_daily_quota(7003, "instagram") == (True, 1, 1)
    assert pc.check_and_consume_daily_quota(7003, "youtube") == (False, 1, 1)


# ======================================================================
# Per-User Mute, Feature Block & VIP-Only Security Lock
# ======================================================================
def test_temp_mute_feature_block_and_admin_protection():
    # Admins cannot be muted or feature-blocked
    with pytest.raises(ValueError):
        pc.mute_user(1, 3600)
    with pytest.raises(ValueError):
        pc.set_user_feature_block(1, "pic", True)

    # Mute regular user -> blocked in central gate
    pc.mute_user(8001, 1800)
    assert pc.mute_remaining(8001) > 1700
    dec, payload = ps._gate_decision(_update_msg(8001))
    assert dec == "muted" and payload[0] == 8001

    pc.unmute_user(8001)
    assert ps._gate_decision(_update_msg(8001))[0] == "pass"

    # Per-user feature block isolates one user only
    pc.set_user_feature_block(8001, "pic", True)

    class StubBot:
        def __init__(self):
            self.replies = []

        def reply_to(self, m, txt, **kw):
            self.replies.append(txt)

    sb = StubBot()
    assert ps.feature_gate_message(sb, _msg(8001), "pic", explicit=True) is False
    assert sb.replies
    assert ps.feature_gate_message(sb, _msg(8002), "pic", explicit=True) is True
    assert ps.feature_gate_message(sb, _msg(1), "pic", explicit=True) is True


def test_vip_only_lock_and_spam_sync():
    pc.set_vip_only(True)
    pc.set_vip(8100, True)

    assert ps._gate_decision(_update_msg(8101))[0] == "vip_only"
    assert ps._gate_decision(_update_msg(8100))[0] == "pass"
    assert ps._gate_decision(_update_msg(1))[0] == "pass"

    ps.set_setting("sec.spam_max", "5")
    ps.set_setting("sec.spam_mute_sec", "120")
    pc.sync_spam_settings()
    assert spam_tracker.threshold == 5
    assert spam_tracker.mute_seconds == 120


def test_panel_ext_security_and_fsub_check(monkeypatch):
    answered = []
    edited = []

    class DummyBot:
        def __init__(self):
            self.member_status = "left"

        def answer_callback_query(self, *a, **k):
            answered.append((a, k))

        def edit_message_text(self, *a, **k):
            edited.append((a, k))

        def get_chat_member(self, cid, uid):
            return _ns(status=self.member_status, is_member=(self.member_status != "left"))

    from handlers import panel_ext

    # Grab registered handlers BEFORE monkeypatching `bot`
    ext_handler = next(
        h["function"]
        for h in panel.bot.callback_query_handlers
        if h["function"].__name__ == "handle_panel_ext"
    )
    fsub_handler = next(
        h["function"]
        for h in panel.bot.callback_query_handlers
        if h["function"].__name__ == "handle_fsub_check"
    )

    dummy = DummyBot()
    monkeypatch.setattr(panel_ext, "bot", dummy)
    monkeypatch.setattr(panel, "bot", dummy)

    # 1) Non-admin must receive no panel content and no alert text (silent empty ack only)
    ext_handler(_ns(id="c1", data="pnl_x_sec_viponly", from_user=_user(9999), message=_msg(9999)))
    assert edited == [] and pc.vip_only_active() is False
    assert all(len(a) == 1 and not k for a, k in answered)

    # 2) Admin in group chat (not private) must also be rejected without content or mutation
    answered.clear()
    ext_handler(
        _ns(
            id="c2",
            data="pnl_x_sec_viponly",
            from_user=_user(1),
            message=_msg(1, chat_id=-100123, chat_type="supergroup"),
        )
    )
    assert edited == [] and pc.vip_only_active() is False
    assert all(len(a) == 1 and not k for a, k in answered)

    # 3) Owner in private can toggle VIP-Only security lock
    ext_handler(_ns(id="c3", data="pnl_x_sec_viponly", from_user=_user(1), message=_msg(1)))
    assert pc.vip_only_active() is True
    assert edited

    # 4) End-user fsub_check callback verifies membership live
    pc.add_fsub_channel("-100555", "کانال خبر", "https://t.me/news555")
    pc.set_fsub_enabled(True)
    edited.clear()
    answered.clear()

    # Still not joined
    fsub_handler(_ns(id="f1", data="fsub_check", from_user=_user(5555), message=_msg(5555)))
    assert any("هنوز عضو" in str(a) for a, _ in answered)

    # Joined -> confirmed!
    dummy.member_status = "member"
    edited.clear()
    fsub_handler(_ns(id="f2", data="fsub_check", from_user=_user(5555), message=_msg(5555)))
    assert any("تایید شد" in str(a) for a, _ in edited)
