import { useCallback, useEffect, useState } from 'preact/hooks';
import type { GameKey, ProfileData, UserHubData, UserInfo } from '../types';
import type { ArenaClient } from '../lib/client';
import { GAME_TITLES, timeAgoFa, toFa } from '../lib/format';
import { isReducedMotion, setReducedMotion } from '../lib/feel';
import { GameArt } from '../components/Icons';
import { UiIcon, type UiIconName } from '../components/GothicUiIcons';

const BADGE_ICON_MAP: Record<string, UiIconName> = {
  first_game: 'gamepad',
  streak3: 'flame',
  streak5: 'bolt',
  veteran: 'shield',
  hokm_master: 'crown',
  chess_master: 'kingWhite',
  billiards_master: 'sparkle',
  ludo_master: 'dice',
  snakes_master: 'trophy',
  all_rounder: 'award',
};

const PERSONA_ICON_MAP: Record<string, UiIconName> = {
  l: 'eye',
  assistant: 'sparkle',
  coder: 'bolt',
  tutor: 'scroll',
  concise: 'feather',
};

export function ProfileView({
  client,
  user,
  onToast,
}: {
  client: ArenaClient;
  user: UserInfo;
  onToast: (msg: string, tone?: 'info' | 'ok' | 'error') => void;
}) {
  const [subTab, setSubTab] = useState<'arena' | 'hub'>('arena');
  const [profile, setProfile] = useState<ProfileData | null>(null);
  const [hub, setHub] = useState<UserHubData | null>(null);
  const [loading, setLoading] = useState(true);
  const [hubLoading, setHubLoading] = useState(false);
  const [redeemInput, setRedeemInput] = useState('');
  const [busy, setBusy] = useState(false);
  const [reduceMotion, setReduceMotionState] = useState(() => isReducedMotion());

  useEffect(() => {
    let alive = true;
    client.fetchProfile().then((p) => {
      if (!alive) return;
      setProfile(p);
      setLoading(false);
    });
    return () => {
      alive = false;
    };
  }, [client]);

  const loadHub = useCallback(async () => {
    if (user.guest) return;
    setHubLoading(true);
    const data = await client.fetchMyHub();
    setHub(data);
    setHubLoading(false);
  }, [client, user.guest]);

  useEffect(() => {
    if (subTab === 'hub' && !hub && !user.guest) {
      loadHub();
    }
  }, [subTab, hub, user.guest, loadHub]);

  const copyRefLink = () => {
    if (!hub?.referrals.link) return;
    navigator.clipboard?.writeText(hub.referrals.link).then(
      () => onToast('لینک دعوت کپی شد!', 'ok'),
      () => onToast('لینک دعوت را دستی کپی کنید', 'info'),
    );
  };

  const handlePersona = async (key: string) => {
    if (busy) return;
    setBusy(true);
    const ok = await client.setMyPersona(key);
    setBusy(false);
    if (ok) {
      setHub((prev) => (prev ? { ...prev, persona: { ...prev.persona, active: key } } : prev));
      onToast('شخصیت ربات تغییر کرد', 'ok');
    } else {
      onToast('خطا در تغییر شخصیت', 'error');
    }
  };

  const handleModel = async (pid: string, locked: boolean) => {
    if (locked) {
      onToast('این مدل مخصوص کاربران VIP است!', 'info');
      return;
    }
    if (busy) return;
    setBusy(true);
    const res = await client.setMyModel(pid);
    setBusy(false);
    if (res.ok) {
      setHub((prev) =>
        prev
          ? { ...prev, models: { ...prev.models, active_id: pid === 'default' ? '' : pid } }
          : prev,
      );
      onToast('مدل فعال شما ذخیره شد', 'ok');
    } else {
      onToast(res.error === 'vip_required' ? 'نیازمند اشتراک VIP' : 'خطا در تغییر مدل', 'error');
    }
  };

  const handleRedeem = async () => {
    const code = redeemInput.trim();
    if (!code || busy) return;
    setBusy(true);
    const res = await client.redeemMyCode(code);
    setBusy(false);
    if (res.ok) {
      setRedeemInput('');
      onToast('کد هدیه با موفقیت فعال شد!', 'ok');
      loadHub();
    } else {
      onToast((res.message || 'کد نامعتبر است').replace(/[*`]/g, ''), 'error');
    }
  };

  const handleTodoDone = async (tid: number) => {
    const ok = await client.completeMyTodo(tid);
    if (ok) {
      setHub((prev) => (prev ? { ...prev, todos: prev.todos.filter((t) => t.id !== tid) } : prev));
      onToast('تسک انجام شد', 'ok');
    }
  };

  const handleDeleteFact = async (idx: number) => {
    const ok = await client.deleteMyFact(idx);
    if (ok) {
      setHub((prev) =>
        prev ? { ...prev, facts: prev.facts.filter((_, i) => i !== idx) } : prev,
      );
      onToast('فکت حذف شد', 'ok');
    }
  };

  const winRate =
    profile && profile.totals.played > 0
      ? Math.round((profile.totals.wins / profile.totals.played) * 100)
      : 0;

  return (
    <div>
      <div class="section-head" style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 10 }}>
        <h2>پروفایل {profile?.name || user.name}</h2>
        <div style={{ display: 'flex', gap: 6 }}>
          <button
            class={`btn btn-sm ${subTab === 'arena' ? 'btn-primary' : 'btn-ghost'}`}
            onClick={() => setSubTab('arena')}
          >
            <UiIcon name="gamepad" size={15} /> بازی‌ها
          </button>
          <button
            class={`btn btn-sm ${subTab === 'hub' ? 'btn-primary' : 'btn-ghost'}`}
            onClick={() => setSubTab('hub')}
          >
            <UiIcon name="gem" size={15} /> حساب من
          </button>
        </div>
      </div>

      {subTab === 'arena' && (
        <>
          {loading ? (
            <div class="empty-state">
              <div class="spinner" style={{ margin: '0 auto 10px' }} />
              در حال بارگذاری پروفایل...
            </div>
          ) : !profile ? (
            <div class="empty-state">اطلاعات پروفایل در دسترس نیست.</div>
          ) : (
            <>
              <div class="stat-grid">
                <div class="stat-tile">
                  <b class="num">{toFa(profile.totals.played)}</b>
                  <span>کل بازی‌ها</span>
                </div>
                <div class="stat-tile">
                  <b class="num" style={{ color: 'var(--emerald)' }}>
                    {toFa(winRate)}٪
                  </b>
                  <span>نرخ برد</span>
                </div>
                <div class="stat-tile">
                  <b class="num" style={{ color: 'var(--amber)' }}>
                    {toFa(profile.totals.best_streak)}
                  </b>
                  <span>بهترین نوار برد</span>
                </div>
              </div>

              {profile.badges && profile.badges.length > 0 && (
                <div class="card-box" style={{ padding: 14, marginBottom: 16 }}>
                  <div style={{ fontWeight: 800, fontSize: 13.5, marginBottom: 8, display: 'flex', alignItems: 'center', gap: 6 }}>
                    <UiIcon name="award" size={16} /> نشان‌های کسب‌شده
                  </div>
                  <div style={{ display: 'flex', flexWrap: 'wrap', gap: 6 }}>
                    {profile.badges.map((b) => (
                      <span
                        key={b.id}
                        class="badge-pill"
                        style={{
                          background: 'var(--amber-soft, rgba(245,158,11,0.14))',
                          color: 'var(--amber)',
                          padding: '4px 10px',
                          fontSize: 12,
                          display: 'inline-flex',
                          alignItems: 'center',
                          gap: 5,
                        }}
                      >
                        <UiIcon name={BADGE_ICON_MAP[b.id] || 'award'} size={14} /> {b.label}
                      </span>
                    ))}
                  </div>
                </div>
              )}

              <div class="card-box" style={{ marginBottom: 16 }}>
                <div class="list-row">
                  <div>
                    <div style={{ fontWeight: 800, fontSize: 13.5 }}>کاهش حرکت و لرزش صفحه</div>
                    <div style={{ fontSize: 11.5, color: 'var(--text-dim)' }}>
                      غیرفعال‌سازی لرزش تخته و پرهای متحرک پس‌زمینه (دسترسی‌پذیری)
                    </div>
                  </div>
                  <button
                    class={`btn btn-sm ${reduceMotion ? 'btn-primary' : 'btn-ghost'}`}
                    onClick={() => {
                      const next = !reduceMotion;
                      setReducedMotion(next);
                      setReduceMotionState(next);
                      onToast(next ? 'حالت کاهش حرکت فعال شد' : 'انیمیشن‌های کامل فعال شد', 'info');
                    }}
                  >
                    {reduceMotion ? (
                      <>
                        روشن <UiIcon name="check" size={13} />
                      </>
                    ) : (
                      'خاموش'
                    )}
                  </button>
                </div>
              </div>

              <div class="section-head">
                <h2>امتیاز در بازی‌ها</h2>
              </div>
              <div class="card-box" style={{ marginBottom: 18 }}>
                {(['billiards', 'ludo', 'snakes', 'chess', 'hokm', 'connect4', 'xo'] as GameKey[]).map((gk) => {
                  const g = profile.games[gk];
                  return (
                    <div key={gk} class="list-row">
                      <div style={{ display: 'flex', alignItems: 'center', gap: 11 }}>
                        <div class="game-art" style={{ width: 38, height: 38 }}>
                          <GameArt game={gk} size={38} />
                        </div>
                        <div>
                          <div style={{ fontWeight: 800, fontSize: 14 }}>{GAME_TITLES[gk]}</div>
                          <div style={{ fontSize: 11.5, color: 'var(--text-dim)' }}>
                            {g
                              ? `${g.tier_label} · ${toFa(g.wins)} برد / ${toFa(g.losses)} باخت`
                              : 'هنوز بازی نشده'}
                          </div>
                        </div>
                      </div>
                      <div class="num" style={{ fontWeight: 800, fontSize: 16 }}>
                        {toFa(g ? g.rating : 1200)}
                      </div>
                    </div>
                  );
                })}
              </div>

              <div class="section-head">
                <h2>بازی‌های اخیر</h2>
              </div>
              <div class="card-box">
                {profile.recent.length === 0 ? (
                  <div class="empty-state">هنوز هیچ بازی تمام‌شده‌ای ثبت نشده است.</div>
                ) : (
                  profile.recent.map((m) => (
                    <div key={m.id} class="list-row">
                      <div>
                        <div style={{ fontWeight: 700, fontSize: 13.5 }}>
                          {GAME_TITLES[m.game]} · {m.summary}
                        </div>
                        <div style={{ fontSize: 11.5, color: 'var(--text-dim)' }}>
                          {timeAgoFa(m.finished_at)}
                        </div>
                      </div>
                      <span
                        class="badge-pill"
                        style={{
                          background:
                            m.outcome === 'win'
                              ? 'var(--emerald-soft)'
                              : m.outcome === 'loss'
                                ? 'var(--rose-soft)'
                                : undefined,
                          color:
                            m.outcome === 'win'
                              ? 'var(--emerald)'
                              : m.outcome === 'loss'
                                ? 'var(--rose)'
                                : 'var(--text-dim)',
                        }}
                      >
                        {m.outcome === 'win' ? 'برد' : m.outcome === 'loss' ? 'باخت' : 'تساوی'}
                      </span>
                    </div>
                  ))
                )}
              </div>
            </>
          )}
        </>
      )}

      {subTab === 'hub' && (
        <>
          {user.guest ? (
            <div class="card-box" style={{ padding: 18, textAlign: 'center', color: 'var(--text-dim)' }}>
              برای مشاهده اشتراک VIP، لینک دعوت، تسک‌ها و حافظه، مینی‌اپ را از داخل تلگرام باز کنید.
            </div>
          ) : hubLoading || !hub ? (
            <div class="empty-state">
              <div class="spinner" style={{ margin: '0 auto 10px' }} />
              در حال بارگذاری حساب کاربری...
            </div>
          ) : (
            <div style={{ display: 'flex', flexDirection: 'column', gap: 16 }}>
              {/* VIP & Quota Card */}
              <div class="card-box" style={{ padding: 16 }}>
                <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 8 }}>
                  <div style={{ fontWeight: 800, fontSize: 15, display: 'inline-flex', alignItems: 'center', gap: 6 }}>
                    <UiIcon name="gem" size={16} /> وضعیت اشتراک
                  </div>
                  <span
                    class="badge-pill"
                    style={{
                      background: hub.vip.active ? 'var(--amber-soft, rgba(245,158,11,.18))' : undefined,
                      color: hub.vip.active ? 'var(--amber)' : 'var(--text-dim)',
                    }}
                  >
                    {hub.vip.active ? 'VIP فعال' : 'رایگان'}
                  </span>
                </div>
                <div style={{ fontSize: 13, marginBottom: 10 }}>{hub.vip.status_label}</div>
                <div style={{ fontSize: 12, color: 'var(--text-dim)' }}>
                  سهمیه چت امروز:{' '}
                  <b class="num">
                    {toFa(hub.quota.chat_used)} / {hub.quota.chat_limit > 0 ? toFa(hub.quota.chat_limit) : '∞'}
                  </b>
                  {hub.quota.chat_bonus > 0 ? ` (+${toFa(hub.quota.chat_bonus)} هدیه دعوت)` : ''}
                </div>
                {/* Redeem Code */}
                <div style={{ display: 'flex', gap: 8, marginTop: 12 }}>
                  <input
                    type="text"
                    value={redeemInput}
                    onInput={(e) => setRedeemInput((e.target as HTMLInputElement).value)}
                    placeholder="کد اشتراک (مثلاً LBOT-XXXX-XXXX)"
                    style={{
                      flex: 1,
                      padding: '8px 12px',
                      borderRadius: 10,
                      border: '1px solid var(--border)',
                      background: 'var(--bg-soft, rgba(255,255,255,0.04))',
                      color: 'inherit',
                      fontSize: 13,
                    }}
                  />
                  <button class="btn btn-primary btn-sm" disabled={busy} onClick={handleRedeem}>
                    فعال‌سازی
                  </button>
                </div>
              </div>

              {/* Referral Card */}
              <div class="card-box" style={{ padding: 16 }}>
                <div style={{ fontWeight: 800, fontSize: 14.5, marginBottom: 6, display: 'inline-flex', alignItems: 'center', gap: 6 }}>
                  <UiIcon name="gift" size={16} /> دعوت از دوستان (VIP رایگان)
                </div>
                <div style={{ fontSize: 12.5, color: 'var(--text-dim)', marginBottom: 10 }}>
                  دعوت‌های موفق: <b class="num">{toFa(hub.referrals.total)}</b> نفر · تا{' '}
                  {toFa(hub.referrals.vip_days)} روز VIP رایگان:{' '}
                  <b class="num">
                    {toFa(hub.referrals.into_cycle)} از {toFa(hub.referrals.every_n)}
                  </b>
                </div>
                {hub.referrals.link && (
                  <div style={{ display: 'flex', gap: 8, alignItems: 'center' }}>
                    <code
                      style={{
                        flex: 1,
                        fontSize: 11.5,
                        padding: '7px 10px',
                        borderRadius: 8,
                        background: 'rgba(255,255,255,0.05)',
                        overflow: 'hidden',
                        textOverflow: 'ellipsis',
                        whiteSpace: 'nowrap',
                        direction: 'ltr',
                      }}
                    >
                      {hub.referrals.link}
                    </code>
                    <button class="btn btn-ghost btn-sm" onClick={copyRefLink}>
                      کپی لینک
                    </button>
                  </div>
                )}
              </div>

              {/* Persona Picker */}
              <div class="card-box" style={{ padding: 16 }}>
                <div style={{ fontWeight: 800, fontSize: 14.5, marginBottom: 10, display: 'inline-flex', alignItems: 'center', gap: 6 }}>
                  <UiIcon name="masks" size={16} /> شخصیت و سبک پاسخ‌گویی
                </div>
                <div style={{ display: 'flex', flexWrap: 'wrap', gap: 8 }}>
                  {hub.persona.options.map((opt) => (
                    <button
                      key={opt.key}
                      class={`btn btn-sm ${hub.persona.active === opt.key ? 'btn-primary' : 'btn-ghost'}`}
                      onClick={() => handlePersona(opt.key)}
                    >
                      <UiIcon name={PERSONA_ICON_MAP[opt.key] || 'masks'} size={14} /> {opt.title}
                    </button>
                  ))}
                </div>
              </div>

              {/* Model Picker */}
              <div class="card-box" style={{ padding: 16 }}>
                <div style={{ fontWeight: 800, fontSize: 14.5, marginBottom: 6, display: 'inline-flex', alignItems: 'center', gap: 6 }}>
                  <UiIcon name="brain" size={16} /> انتخاب مدل هوش مصنوعی
                </div>
                <div style={{ fontSize: 12, color: 'var(--text-dim)', marginBottom: 10 }}>
                  مدل پیش‌فرض سرور: <code>{hub.models.global_model}</code>
                </div>
                <div style={{ display: 'flex', flexWrap: 'wrap', gap: 8 }}>
                  <button
                    class={`btn btn-sm ${!hub.models.active_id ? 'btn-primary' : 'btn-ghost'}`}
                    onClick={() => handleModel('default', false)}
                  >
                    <UiIcon name="undo" size={14} /> پیش‌فرض ربات
                  </button>
                  {hub.models.items.map((m) => (
                    <button
                      key={m.id}
                      class={`btn btn-sm ${hub.models.active_id === m.id && !m.locked ? 'btn-primary' : 'btn-ghost'}`}
                      onClick={() => handleModel(m.id, m.locked)}
                    >
                      {m.locked ? <UiIcon name="lock" size={13} /> : null}
                      {m.name}
                    </button>
                  ))}
                </div>
              </div>

              {/* Todos & Reminders */}
              <div class="card-box" style={{ padding: 16 }}>
                <div style={{ fontWeight: 800, fontSize: 14.5, marginBottom: 8, display: 'inline-flex', alignItems: 'center', gap: 6 }}>
                  <UiIcon name="checkCircle" size={16} /> تسک‌ها ({toFa(hub.todos.length)}) و یادآورها ({toFa(hub.reminders.length)})
                </div>
                {hub.todos.length === 0 ? (
                  <div style={{ fontSize: 12.5, color: 'var(--text-dim)' }}>
                    تسک فعالی ندارید (در ربات `/todo` بفرستید).
                  </div>
                ) : (
                  hub.todos.map((t) => (
                    <div key={t.id} class="list-row" style={{ padding: '8px 0' }}>
                      <div>
                        <div style={{ fontSize: 13, fontWeight: 600 }}>{t.text}</div>
                        <div style={{ fontSize: 11, color: 'var(--text-dim)', display: 'inline-flex', alignItems: 'center', gap: 4 }}>
                          {t.priority} · {t.category}
                          {t.deadline ? (
                            <>
                              {' · '}
                              <UiIcon name="clock" size={12} /> {t.deadline}
                            </>
                          ) : null}
                        </div>
                      </div>
                      <button class="btn btn-ghost btn-sm" onClick={() => handleTodoDone(t.id)}>
                        انجام شد
                      </button>
                    </div>
                  ))
                )}
                {hub.reminders.length > 0 && (
                  <div style={{ marginTop: 10, borderTop: '1px solid var(--border)', paddingTop: 8 }}>
                    {hub.reminders.map((r) => (
                      <div key={r.id} style={{ fontSize: 12.5, padding: '4px 0', color: 'var(--text-dim)', display: 'flex', alignItems: 'center', gap: 5 }}>
                        <UiIcon name="bell" size={13} /> {r.text} — <span class="num">{r.trigger}</span>
                      </div>
                    ))}
                  </div>
                )}
              </div>

              {/* Learned Facts */}
              <div class="card-box" style={{ padding: 16 }}>
                <div style={{ fontWeight: 800, fontSize: 14.5, marginBottom: 8, display: 'inline-flex', alignItems: 'center', gap: 6 }}>
                  <UiIcon name="brain" size={16} /> حافظه بلندمدت ال درباره شما ({toFa(hub.facts.length)})
                </div>
                {hub.facts.length === 0 ? (
                  <div style={{ fontSize: 12.5, color: 'var(--text-dim)' }}>
                    هنوز نکته‌ای ثبت نشده است.
                  </div>
                ) : (
                  hub.facts.map((f, idx) => (
                    <div key={`${idx}-${f.slice(0, 12)}`} class="list-row" style={{ padding: '6px 0' }}>
                      <div style={{ fontSize: 12.5 }}>{f}</div>
                      <button class="btn btn-ghost btn-sm" onClick={() => handleDeleteFact(idx)} aria-label="حذف">
                        <UiIcon name="trash" size={14} />
                      </button>
                    </div>
                  ))
                )}
              </div>
            </div>
          )}
        </>
      )}
    </div>
  );
}
