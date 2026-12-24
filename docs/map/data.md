# Data layer + state management

## Database

- **Type:** SQLite file at `DATA_DIR/chat_history.db` (default `data/` next to code; Railway volume at `/data`).
- **Access:** `db.py: ChatRepository` singleton `repo`. Thread-local persistent connection per worker thread (max ~8), single `_write_lock` serializes mutations. `PRAGMA journal_mode=WAL`, `synchronous=NORMAL`, 30s busy timeout. Schema self-migrates on boot (`CREATE TABLE IF NOT EXISTS` + guarded `ALTER TABLE`; missing cols backfilled).
- **Shutdown:** `repo.checkpoint_wal()` runs in `_shutdown_sequence`.
- **Restore:** see `RESTORE.md` + `tools/verify_restore.py`. Purge policy: `messages` older than `DB_RETENTION_DAYS` (default 90) deleted daily pre-backup; summaries/facts/sessions/todos/reminders never purged.

## Tables (writer → readers)

| Table | Key fields | Written by | Read by |
|---|---|---|---|
| `messages` | `id, chat_id TEXT, role, text, timestamp` (`chat_id` = group id, user id, `<uid>#<sid>` session ns, `light_*`, `inline_*`, `guest_*`, `debate_*`, `tldr_*` cooldown markers) | `repo.save_message` ← handlers.chat/surfaces (every turn) | `get_history` (last-N verbatim), `maybe_summarize`, fact extractor |
| `summaries` | `chat_id PK, summary, updated_at` (rolling "case file" per memory ns) | `repo.save_summary` ← `maybe_summarize` | `build_context[_light]` (prepended to system prompt) |
| `todos` | `id, chat_id, creator_id, text, priority, category, status (0 active/1 done/2 expired), deadline REAL, recurrence, assignee_id/username, attempts, claimed_at, claim_token` | handlers.tasks wizard (`add_todo`); scheduler (`mark_todo_done/expired`, claim cols) | `/todos`, done/del callbacks, scheduler claims |
| `reminders` | `id, chat_id, creator_id, text, mention_type (me/all/assignee), recurrence (none/daily/weekly/custom), trigger_time REAL, status, deadline, assignee_id/username, attempts, claimed_at, claim_token` | handlers.tasks wizard (`add_reminder`); scheduler | `/reminders`, scheduler claims, snooze/dismiss/del callbacks |
| `known_chats` | `chat_id PK, type, username, title, last_seen` | middleware (`upsert_known_chat`, every message) | broadcast targets, `/stats` counts, group list |
| `group_members` | `(chat_id, user_id) PK, username, first_name, last_seen` — only users the bot *observed*, never full roster (platform limit) | middleware (`upsert_group_member`, groups only) | `@` delegation resolve, "tag everyone" mention builder, reminders `all` |
| `bot_media_messages` | `(chat_id, message_id) PK, kind, created_at` (GC'd >60d by session-GC loop; also stores `chat_id="guest_uid"` hashed `file_unique_id` rows for Guest Mode IG media and all non-chat bot UI/menu/reminder/wizard/utility/system/digest/media messages) | IG/YT/social senders, ig_relay, Guest Mode IG upload, Daily Digest, Arena cards, `_safe_reply_to` (default non-chat), and `services.reactions.mark_non_chat_message` | chat handlers + Guest Mode skip AI text reply (unless explicit `L`/`ال`/`@bot`) and instead run reaction-only evaluation |
| `sessions` | `(session_id, user_id) PK, title, created_at` (private chats; max 20/user) | `/new`, lazy auto-create on first DM | `/session` list/switch/rename/delete |
| `user_active_sessions` | `user_id PK, active_session_id NULL` (NULL = legacy plain-`uid` memory) | `create_session/set_active_session`, cleared on delete | `_resolve_private_session` per DM |
| `digest_history` | `id, digest_date (Iran YYYY-MM-DD), profile_key ('standard' default), line` (7-day rolling) | `save_digest_lines` after each successful build (per key) | repeat-guard injected into writeup prompt (per key) |
| `digest_group_config` | `chat_id PK, mode standard/off/profile, profile_id NULL, updated_by, updated_at` (no row = standard) | panel group switch | mode lookup per digest run (cached) |
| `digest_profiles` | `id, name` (unique case-insensitively, 1–40 chars), `topic` (sanitized, ≤200), `created_by, created_at, previewed_at NULL` | profile backend | profile builds; assignment requires previewed |
| `digest_deliveries` | `(chat_id, digest_date) PK, profile_key, status, error, sent_at` | every digest send path | only `sent` is final; failed/unreachable/skip rows remain retryable the same day |
| `digest_unreachable` | `chat_id PK, consec_failures, last_failure_at, last_failure_date` (counter increments once per digest date; ≥3 held; cleared on success or newer last_seen) | send-failure classifier | skip logic |
| `user_facts` | `(user_id, fact) PK, source_chat_id, visibility (private/group), created_at` (cap 50/user) | fact extractor + behavior profiler (`add_user_facts`) | `_inject_user_profile` (scoped), `/myfacts`, `/forget` |
| `behavior_stats` | `(chat_id, user_id, stat_date) PK, msg_count, total_chars, reply/link/question/media counts, sample_lines (≤6×80ch), last_hour` (kept ~3d; `stat_date` is the IRAN local date, not UTC) | middleware (`record_behavior`, groups, zero-LLM) | nightly behavior profiler (default query = yesterday-Iran) |
| `chat_log` | `chat_id, user_id, first_name, text (≤1000ch), ts` (purged >48h by session-GC loop; buffer for profiler + `/tldr`) | middleware (`log_group_chat`; bots/commands excluded) | `/tldr`, behavior profiler transcript |
| `maintenance_meta` | `key PK, value` (e.g. `last_vacuum`) | `set_maintenance_value` | `maybe_vacuum` gating |
| `panel_settings` | `key PK, value` (toggles, numeric overrides, maintenance + notice keys; digest reserve/max profiles/preview allowance; per-group custom digests `digest.custom.<chat_id>` JSON; Force-Join/VIP/Mute/Quota keys; LLM profiles `llm.profiles` + `llm.active.chat/decision/vision` + `llm.fallback.chat`; personas `persona.user.<uid>`, `persona.chat.<chat_id>`, admin custom prompts `persona.custom.list`, `persona.custom.global`, `persona.custom.admin.<uid>`) | panel (`set_setting`), Stage 2+ writers, `services/panel_controls.py`, `services/digest.py`, `services/llm_profiles.py`, `services/personas.py` | `get_setting` (10s cached) |
| `panel_admins` | `user_id PK, added_by, added_at` (DB-managed admins; owner/env IDs never stored here) | owner via panel | `is_panel_admin` ← `is_admin()` |
| `panel_bans` | `user_id PK, reason, banned_by, created_at` (app-level bans; admins exempt) | panel Stage 2 | central gate `is_banned()` |
| `panel_audit` | `id, admin_id, action, target, result, created_at` (pruned to newest 2000 on write) | `write_panel_audit` ← panel mutating actions | panel Audit viewer |
| `panel_broadcasts` | `id, admin_id, target, content_type, total/sent/unreachable/failed/skipped_banned, status running\|done\|stopped\|interrupted, started/finished_at` (counters only — never content) | broadcast runner (progress + finish); startup marks leftovers `interrupted` | panel recent-runs list |
| `user_daily_usage` | `(user_id, stat_date, category) PK, count, updated_at` — `stat_date` = Iran local `YYYY-MM-DD`, categories `chat`/`pic`/`vision`/`media` | `repo.increment_daily_usage` ← `services.panel_controls.check_and_consume_daily_quota` | Daily Quota enforcement & `/admin` quota/user detail screens |
| `user_referrals` | `referred_id PK, referrer_id, created_at` (indexed on `referrer_id`; guarantees 1 referral per new user) | `repo.record_referral` ← `services.growth.process_start_referral` | `/vip` referral progress, `/admin` Shop stats |
| `redeem_codes` | `code PK, vip_days, max_uses, used_count, created_by, note, created_at` (`vip_days=0` = permanent VIP) | `repo.create_redeem_code/delete_redeem_code` ← `/admin` Shop (`pnl_x_shop*`) | `repo.claim_redeem_code` (`/redeem`), `/admin` Shop |
| `redeem_claims` | `(code, user_id) PK, claimed_at` (prevents double-claiming same promo code) | `repo.claim_redeem_code` | `repo.claim_redeem_code` |
| `star_payments` | `id PK, user_id, plan_key, stars, vip_days, charge_id UNIQUE, created_at` (idempotent Stars ledger) | `repo.record_star_payment` ← `services.growth.fulfill_star_payment` | `/admin` Shop revenue stats |
| `llm_usage` | `id PK, stat_date (Iran YYYY-MM-DD), user_id, model, feature, prompt_tokens, completion_tokens, created_at` | `repo.record_llm_usage` ← `ai._record_llm_usage` | `/admin → 🤖 مدل AI → 📊 مصرف توکن` (`repo.get_llm_usage_summary`) |
| `miniapp_scores` | `(scope_key, user_id, game) PK, best, plays, last_name, updated_at` — `scope_key` = `global` or `g<chat_id>` (from signed `start_param`); best-only updates | Mini App API (`upsert_miniapp_score` on every finished run) | `/api/leaderboard` + `miniapp_user_rank` (games lobby/boards) |
| `arena_players` | `user_id PK, name, last_scope, updated_at` (real Telegram users `user_id > 0` only; browser guests skipped) | `games.store.ArenaStore` (`touch_player`, `record_match`) | `/api/profile`, `/api/leaderboard` |
| `arena_ratings` | `(user_id, game) PK, rating, peak_rating, played, wins, losses, draws, streak, best_streak, updated_at` (updated only on rated Telegram human PvP matches; guests & bot games excluded) | `games.store.ArenaStore` (`record_match`) | `ArenaHub` seat ratings (`get_player_rating`), `/api/profile`, `/api/leaderboard` |
| `arena_matches` | `id PK AUTOINCREMENT, room_id, game, scope, rated, players_json, winners_json, draw, reason, summary, duration_s, finished_at` | `games.store.ArenaStore` (`record_match`) | `/api/profile` SQL-filtered recent match log |
| `arena_scope_members` | `(scope, user_id) PK, updated_at` | `games.store.ArenaStore` (`touch_player`, `record_match` on non-aborted group matches) | Group-scoped `/api/leaderboard` & fallback `you.rank` |
| `ig_relay_config` | `key PK, value` (`enabled, target_chat, threads` JSON) | `/relay on/off/target/thread` | `InstagramRelay.ready/get_target/get_threads` |
| `ig_relay_seen` | `message_id PK, thread_id, attempts, done_at` (pruned to newest 2000) | relay poll loop (`seed_thread/record_attempt/mark_done`) | dedupe + retry counting |

## State management

- **Wizard/session state:** `sessions.py: TTLSessionStore` (thread-safe dict + per-entry TTL, default 900s; lazy expiry + `_session_gc_loop` sweep every 300s). Stores: `_waiting_text_input` (+ `WAITING_FOR_REMINDER_TIME/REMINDER_RECURRENCE/TODO_DEADLINE/TODO_RECURRENCE` consts), `_todo_sessions/_todo_pending_cat/_todo_pending_dl/_todo_pending_rec`, `_remind_sessions/_remind_pending_mention/_remind_pending_recurrence`, `_panel_input_sessions` (`{state}` incl. `PANEL_BROADCAST_CHAT/CONTENT`, `PANEL_LLM_*`, `PANEL_CUSTOM_PROMPT_*`; panel draft tokens live in a separate 10-min in-memory store in `handlers/panel.py`, never in the DB), `_ai_action_sessions`, `_llm_model_pickers` (paginated `/models` discovery sessions). Keyed `(chat_id_str, user_id)` — except `_panel_input_sessions` (keyed by `user_id`) and token-keyed `_ai_action_sessions`/`_llm_model_pickers`. YT quality picker sessions live in `services/media.py: _youtube_quality_sessions` (token → `{url, title, options, user_id}`), swept by the same GC loop via `_register_late_session_store`.
- **`/stop` registry:** `services/streaming.py: _active_requests` (`(chat_id, user_id)` → entry `{cancel, placeholder_id, draft_id, use_draft, token}`) + `_active_by_token` (inline `stopstream_*`) + `_active_by_draft` (native `stopped_message_generation`) + `_all_inflight_ids`.
- **Debates:** `services/debate.py: _active_debates` (`chat_id` → `{active, topic, round}`) under `_debate_lock`; stopped via `stop_all_debates()`.
- **Bot identity cache:** `bots.py: _bot_identity/_bot_light_identity` (`{username, id}`), lazy `get_me()` + locks; warmed once in `main()`.
- **IG relay runtime:** `ig_relay.py: InstagramRelay.state` (`logged_in/fatal/challenge/last_error/last_poll_at`) + `_challenge_until` pause timestamp; `RelayStore` persists config/ledger in DB.
- **YT extraction memory:** `services/media.py: _yt_last_good_mode` (`{use_cookies, player_client}`) biases next attempt order.
- **Panel runtime:** `services/panel_settings.py` 10s settings cache (invalidated on write; test hook `clear_settings_cache()`); maintenance-notice rate-limit map `(id(bot), uid) → ts`.
- **Search budget:** `services/search.py: tavily_budget` (`DailyBudget`, UTC-midnight reset).
- **Chat reactions cache:** `services/reactions.py: _CHAT_REACTIONS_CACHE` (`(bot_id, chat_id)` → `(expires, emojis)`, 5m TTL, 60s on fallback, max 512 entries; invalidated on `REACTION_INVALID`; test hook `clear_reaction_cache()`).
- **Global counters:** `metrics.py: METRICS` dict (see modules ref).
