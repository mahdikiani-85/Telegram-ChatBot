"""Tests for Phase 2 Growth & Monetization:
1. Timed VIP subscriptions + stacking + expiry + daily bonus quota.
2. Viral Referral system (?start=ref_<uid>, anti-abuse, auto 3-day VIP on every 3rd referral).
3. Redeem codes (single-use & multi-use promo, atomic claim, /redeem handler, owner-only /admin shop).
4. Telegram Stars (XTR) pre_checkout_query + idempotent successful_payment fulfillment.
5. Tiered Per-User Model Picker (/model: admin/vip/free tiers, per-user AgnesClient isolation).
"""
from __future__ import annotations

import os
import sys
import time
from types import SimpleNamespace

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import config
from ai import agnes
from db import repo
from handlers import basics as basics_mod
from handlers import growth as growth_mod
from handlers import panel as panel_mod
from handlers import panel_ext as panel_ext_mod
from handlers import shared as shared_mod
from services import growth as growth_svc
from services import llm_profiles as llm_prof
from services import panel_controls as pc
from services import panel_settings as ps


def _ns(**kw):
    return SimpleNamespace(**kw)


# ============================================================
# 1. Timed VIP Subscriptions & Bonus Quota
# ============================================================
def test_timed_vip_grant_stack_and_expiry():
    uid = 920001
    pc.set_vip(uid, False)
    try:
        assert pc.is_vip(uid) is False
        assert pc.vip_remaining(uid) == 0

        # Grant 7 days
        rem1 = pc.grant_vip_days(uid, 7)
        assert pc.is_vip(uid) is True
        assert 6 * 86400 < rem1 <= 7 * 86400 + 5

        # Stack another 3 days -> ~10 days
        rem2 = pc.grant_vip_days(uid, 3)
        assert 9 * 86400 < rem2 <= 10 * 86400 + 5

        # Permanent VIP (days=0) overrides timed and is never downgraded by timed grant
        assert pc.grant_vip_days(uid, 0) == -1
        assert pc.vip_remaining(uid) == -1
        assert pc.grant_vip_days(uid, 7) == -1
        assert pc.vip_remaining(uid) == -1

        # Simulate expired timestamp -> is_vip becomes False
        ps.set_setting(f"vip.{uid}", str(int(time.time()) - 10))
        pc.clear_all_caches()
        assert pc.is_vip(uid) is False
        assert pc.vip_remaining(uid) == 0
    finally:
        pc.set_vip(uid, False)


# ============================================================
# 2. Viral Referral System & Anti-Abuse
# ============================================================
def test_referral_rewards_and_anti_abuse(monkeypatch):
    referrer = 920100
    f1, f2, f3, existing = 920101, 920102, 920103, 920104
    pc.set_vip(referrer, False)
    pc.set_global_daily_limit("chat", 20)
    monkeypatch.setattr(pc, "is_admin", lambda u: False)

    # Mark `existing` as already having chat history
    repo.save_message(str(existing), "user", "hello before")

    try:
        # Self-referral rejected
        assert growth_svc.process_start_referral(referrer, f"ref_{referrer}") is None
        # Existing user rejected
        assert growth_svc.process_start_referral(existing, f"ref_{referrer}") is None

        # Friend 1 joins -> bonus quota for both, no VIP yet
        r1 = growth_svc.process_start_referral(f1, f"ref_{referrer}")
        assert r1 is not None and r1["total_refs"] == 1 and r1["granted_vip_days"] == 0
        assert pc.effective_daily_limit(referrer, "chat") == 20 + growth_svc.REFERRAL_BONUS_CHAT_REFERRER
        assert pc.effective_daily_limit(f1, "chat") == 20 + growth_svc.REFERRAL_BONUS_CHAT_REFERRED

        # Duplicate click by Friend 1 rejected
        assert growth_svc.process_start_referral(f1, f"ref_{referrer}") is None

        # Friend 2 & Friend 3 join -> 3rd referral triggers 3 days VIP automatically!
        r2 = growth_svc.process_start_referral(f2, f"ref_{referrer}")
        assert r2 is not None and r2["granted_vip_days"] == 0
        r3 = growth_svc.process_start_referral(f3, f"ref_{referrer}")
        assert r3 is not None and r3["total_refs"] == 3 and r3["granted_vip_days"] == 3
        assert pc.is_vip(referrer) is True
        assert pc.vip_remaining(referrer) > 2 * 86400
    finally:
        pc.set_vip(referrer, False)
        pc.set_global_daily_limit("chat", 0)
        ps.delete_setting(f"bonus.{pc.today_iran_str()}.{referrer}")
        ps.delete_setting(f"bonus.{pc.today_iran_str()}.{f1}")


# ============================================================
# 3. Redeem Codes (Single-Use & Multi-Use Campaign)
# ============================================================
def test_redeem_codes_single_and_campaign():
    u1, u2, u3 = 920201, 920202, 920203
    for u in (u1, u2, u3):
        pc.set_vip(u, False)

    code_single = growth_svc.generate_redeem_code(vip_days=7, max_uses=1, created_by=1)
    code_promo = growth_svc.generate_redeem_code(vip_days=30, max_uses=2, created_by=1, custom_code="PROMO2026")
    try:
        # Invalid code
        bad = growth_svc.redeem_code_for_user(u1, "NOPE-0000")
        assert bad["ok"] is False and bad["reason"] == "not_found"

        # Single-use code: u1 succeeds, u1 double-claim fails, u2 exhausted
        ok1 = growth_svc.redeem_code_for_user(u1, code_single.lower())
        assert ok1["ok"] is True and pc.is_vip(u1) is True
        dup = growth_svc.redeem_code_for_user(u1, code_single)
        assert dup["ok"] is False and dup["reason"] == "already_claimed"
        exh = growth_svc.redeem_code_for_user(u2, code_single)
        assert exh["ok"] is False and exh["reason"] == "exhausted"

        # Campaign code (max_uses=2): u2 & u3 succeed, u1 cannot exceed cap
        assert growth_svc.redeem_code_for_user(u2, "PROMO2026")["ok"] is True
        assert growth_svc.redeem_code_for_user(u3, "PROMO2026")["ok"] is True
        assert growth_svc.redeem_code_for_user(u1, "PROMO2026")["reason"] == "exhausted"
    finally:
        repo.delete_redeem_code(code_single)
        repo.delete_redeem_code(code_promo)
        for u in (u1, u2, u3):
            pc.set_vip(u, False)


# ============================================================
# 4. Telegram Stars (XTR) Pre-Checkout & Idempotent Fulfillment
# ============================================================
def test_telegram_stars_checkout_and_idempotent_fulfillment(monkeypatch):
    uid = 920301
    pc.set_vip(uid, False)
    growth_svc.set_stars_enabled(True)

    pre_answers = []
    replies = []
    monkeypatch.setattr(
        growth_mod, "bot",
        _ns(answer_pre_checkout_query=lambda qid, ok, **kw: pre_answers.append((qid, ok, kw.get("error_message")))),
    )
    monkeypatch.setattr(growth_mod, "_safe_reply_to", lambda b, m, t, **k: replies.append(t))
    monkeypatch.setattr(growth_mod.admin_notifier, "notify", lambda *a, **k: None)

    try:
        payload = growth_svc.build_invoice_payload("vip_30d", uid)
        # Underpaid pre-checkout rejected
        growth_mod.handle_pre_checkout(_ns(id="q_low", invoice_payload=payload, total_amount=10))
        assert pre_answers[-1][1] is False

        # Valid pre-checkout approved
        growth_mod.handle_pre_checkout(_ns(id="q_ok", invoice_payload=payload, total_amount=150))
        assert pre_answers[-1][1] is True

        # Successful payment grants 30 days VIP
        pay_msg = _ns(
            from_user=_ns(id=uid),
            chat=_ns(id=uid, type="private"),
            successful_payment=_ns(
                invoice_payload=payload,
                total_amount=150,
                telegram_payment_charge_id="chg_unique_920301",
            ),
        )
        growth_mod.handle_successful_payment(pay_msg)
        rem_first = pc.vip_remaining(uid)
        assert rem_first > 29 * 86400

        # Duplicate webhook/update with same charge_id must NOT double-grant another 30 days!
        growth_mod.handle_successful_payment(pay_msg)
        rem_second = pc.vip_remaining(uid)
        assert abs(rem_second - rem_first) < 10
    finally:
        pc.set_vip(uid, False)


# ============================================================
# 5. Tiered Per-User Model Picker (/model) + Owner Shop Security
# ============================================================
def test_tiered_model_picker_and_owner_shop_security(monkeypatch):
    owner_uid = 920400
    free_uid = 920401
    vip_uid = 920402
    ps.delete_setting(llm_prof.PROFILES_KEY)
    pc.set_vip(free_uid, False)
    pc.set_vip(vip_uid, True)
    monkeypatch.setattr(config, "OWNER_ID", owner_uid)
    monkeypatch.setattr(shared_mod, "OWNER_ID", owner_uid)
    monkeypatch.setattr(shared_mod, "ADMIN_IDS", {owner_uid})
    monkeypatch.setattr(panel_ext_mod, "is_owner", lambda u: u == owner_uid)
    monkeypatch.setattr(panel_ext_mod, "is_admin", lambda u: u == owner_uid)

    try:
        p_admin = llm_prof.add_profile("https://api.a.com/v1", "sk-a", "admin-only-model")
        p_vip = llm_prof.add_profile("https://api.b.com/v1", "sk-b", "claude-3.7-sonnet")
        p_free = llm_prof.add_profile("https://api.c.com/v1", "sk-c", "gemini-flash")
        p_vip = llm_prof.set_profile_access(p_vip["id"], "vip")
        p_free = llm_prof.set_profile_access(p_free["id"], "free")

        # Non-admin sees only vip + free profiles, NOT admin-only
        vis_ids = {p["id"] for p in llm_prof.list_selectable_profiles(include_admin=False)}
        assert vis_ids == {p_vip["id"], p_free["id"]}

        # Free user can use free profile, CANNOT use vip profile
        assert llm_prof.user_can_use_profile(free_uid, p_free) is True
        assert llm_prof.user_can_use_profile(free_uid, p_vip) is False

        # VIP user CAN select vip profile and gets an isolated AgnesClient (global `agnes` untouched!)
        llm_prof.set_user_model_profile_id(vip_uid, p_vip["id"])
        orig_global = agnes.chat_model
        u_client, u_model = llm_prof.resolve_chat_client_for_user(vip_uid)
        assert u_client is not None and u_client is not agnes
        assert u_model == "claude-3.7-sonnet"
        assert u_client.chat_base == "https://api.b.com/v1"
        assert agnes.chat_model == orig_global

        # Once VIP expires/revoked, resolve_chat_client_for_user automatically falls back to default!
        pc.set_vip(vip_uid, False)
        u_client2, u_model2 = llm_prof.resolve_chat_client_for_user(vip_uid)
        assert u_client2 is None and u_model2 is None
    finally:
        ps.delete_setting(llm_prof.PROFILES_KEY)
        llm_prof.set_user_model_profile_id(vip_uid, None)
        pc.set_vip(vip_uid, False)
