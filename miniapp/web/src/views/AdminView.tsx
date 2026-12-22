import { useCallback, useEffect, useState } from 'preact/hooks';
import type { AdminOverviewData } from '../types';
import type { ArenaClient } from '../lib/client';
import { toFa } from '../lib/format';
import { UiIcon, type UiIconName } from '../components/GothicUiIcons';

function fmtTokens(n: number): string {
  if (n >= 1_000_000) return `${(n / 1_000_000).toFixed(2)}M`;
  if (n >= 1_000) return `${(n / 1_000).toFixed(1)}K`;
  return toFa(n);
}

export function AdminView({
  client,
  onToast,
}: {
  client: ArenaClient;
  onToast: (msg: string, tone?: 'info' | 'ok' | 'error') => void;
}) {
  const [data, setData] = useState<AdminOverviewData | null>(null);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [fsubInput, setFsubInput] = useState('');
  const [bcTarget, setBcTarget] = useState<'users' | 'groups' | 'both'>('users');
  const [bcText, setBcText] = useState('');

  const load = useCallback(async () => {
    setLoading(true);
    const res = await client.fetchAdminOverview();
    setData(res);
    setLoading(false);
  }, [client]);

  useEffect(() => {
    load();
  }, [load]);

  const act = async (path: string, body: Record<string, unknown>, okMsg: string) => {
    if (busy) return;
    setBusy(true);
    const res = await client.adminPost(path, body);
    setBusy(false);
    if (res.ok) {
      onToast(res.code ? `${okMsg}: ${res.code}` : okMsg, 'ok');
      load();
    } else {
      onToast(res.error || 'عملیات ناموفق بود', 'error');
    }
  };

  if (loading && !data) {
    return (
      <div class="empty-state">
        <div class="spinner" style={{ margin: '0 auto 10px' }} />
        در حال بارگذاری داشبورد مدیریت...
      </div>
    );
  }

  if (!data) {
    return (
      <div class="empty-state" style={{ display: 'flex', alignItems: 'center', justifyContent: 'center', gap: 8 }}>
        <UiIcon name="ban" size={18} /> دسترسی مدیریت مجاز نیست یا خطا رخ داد.
      </div>
    );
  }

  const todayToks = data.usage.today.prompt_tokens + data.usage.today.completion_tokens;
  const maxDay = Math.max(1, ...data.daily_msgs.map((d) => d.count));

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 16 }}>
      <div class="section-head" style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
        <h2 style={{ display: 'inline-flex', alignItems: 'center', gap: 7 }}>
          <UiIcon name="shield" size={19} /> داشبورد وب مدیریت (Owner)
        </h2>
        <button class="btn btn-ghost btn-sm" disabled={loading} onClick={load}>
          <UiIcon name="refresh" size={14} /> بروزرسانی
        </button>
      </div>

      {/* KPI Grid */}
      <div class="stat-grid">
        <div class="stat-tile">
          <b class="num" style={{ color: 'var(--emerald)' }}>
            {toFa(data.activity.d7?.users || 0)}
          </b>
          <span>کاربر فعال ۷ روز</span>
        </div>
        <div class="stat-tile">
          <b class="num" style={{ color: 'var(--amber)' }}>
            {toFa(data.kpis.vip_count)}
          </b>
          <span>VIP فعال</span>
        </div>
        <div class="stat-tile">
          <b class="num" style={{ display: 'inline-flex', alignItems: 'center', gap: 4, justifyContent: 'center' }}>
            {toFa(data.kpis.stars_total)} <UiIcon name="star" size={16} />
          </b>
          <span>درآمد استارز ({toFa(data.kpis.stars_orders)})</span>
        </div>
        <div class="stat-tile">
          <b class="num">{fmtTokens(todayToks)}</b>
          <span>
            توکن امروز (~${(data.usage.est_usd_today ?? 0).toFixed(3)})
          </span>
        </div>
        <div class="stat-tile">
          <b class="num">{toFa(data.kpis.referrals_total)}</b>
          <span>کل دعوت‌ها</span>
        </div>
        <div class="stat-tile">
          <b class="num" style={{ color: data.kpis.llm_failovers > 0 ? 'var(--amber)' : undefined }}>
            {toFa(data.kpis.llm_failovers)}
          </b>
          <span>Auto-Failover</span>
        </div>
      </div>

      {/* 7-Day Message Chart */}
      <div class="card-box" style={{ padding: 16 }}>
        <div style={{ fontWeight: 800, fontSize: 14.5, marginBottom: 12, display: 'inline-flex', alignItems: 'center', gap: 6 }}>
          <UiIcon name="chartUp" size={16} /> پیام‌های کاربران در ۷ روز اخیر
        </div>
        {data.daily_msgs.length === 0 ? (
          <div style={{ fontSize: 12.5, color: 'var(--text-dim)' }}>هنوز پیامی ثبت نشده است.</div>
        ) : (
          <div style={{ display: 'flex', alignItems: 'flex-end', gap: 8, height: 110, paddingTop: 8 }}>
            {data.daily_msgs.map((d) => {
              const pct = Math.max(8, Math.round((d.count / maxDay) * 100));
              return (
                <div
                  key={d.day}
                  style={{ flex: 1, display: 'flex', flexDirection: 'column', alignItems: 'center', gap: 4, height: '100%', justifyContent: 'flex-end' }}
                >
                  <span class="num" style={{ fontSize: 10.5, color: 'var(--text-dim)' }}>
                    {toFa(d.count)}
                  </span>
                  <div
                    style={{
                      width: '100%',
                      maxWidth: 34,
                      height: `${pct}%`,
                      borderRadius: 6,
                      background: 'linear-gradient(180deg, var(--emerald), rgba(16,185,129,0.35))',
                    }}
                  />
                  <span class="num" style={{ fontSize: 10, color: 'var(--text-dim)' }}>
                    {d.day.slice(5)}
                  </span>
                </div>
              );
            })}
          </div>
        )}
      </div>

      {/* Maintenance & Feature Toggles */}
      <div class="card-box" style={{ padding: 16 }}>
        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 12 }}>
          <div style={{ fontWeight: 800, fontSize: 14.5, display: 'inline-flex', alignItems: 'center', gap: 6 }}>
            <UiIcon name="sliders" size={16} /> کنترل سریع سیستم
          </div>
          <button
            class={`btn btn-sm ${data.maintenance ? 'btn-danger' : 'btn-ghost'}`}
            disabled={busy}
            onClick={() => act('/api/admin/maintenance', {}, 'حالت تعمیرات تغییر کرد')}
          >
            {data.maintenance ? (
              <>
                <UiIcon name="wrench" size={14} /> تعمیرات: روشن
              </>
            ) : (
              <>
                <UiIcon name="dotGreen" size={13} /> تعمیرات: خاموش
              </>
            )}
          </button>
        </div>
        <div style={{ display: 'flex', flexWrap: 'wrap', gap: 6 }}>
          {data.features.map((f) => (
            <button
              key={f.key}
              class={`btn btn-sm ${f.enabled ? 'btn-primary' : 'btn-ghost'}`}
              disabled={busy}
              onClick={() => act('/api/admin/feature', { feature: f.key }, `وضعیت ${f.label} تغییر کرد`)}
            >
              {f.enabled ? '● ' : '○ '}
              {f.label}
            </button>
          ))}
        </div>
      </div>

      {/* Live LLM Model & Auto-Failover Switcher */}
      <div class="card-box" style={{ padding: 16 }}>
        <div style={{ fontWeight: 800, fontSize: 14.5, marginBottom: 6, display: 'inline-flex', alignItems: 'center', gap: 6 }}>
          <UiIcon name="bot" size={16} /> مدیریت زنده مدل و Failover
        </div>
        <div style={{ fontSize: 12.5, color: 'var(--text-dim)', marginBottom: 10 }}>
          چت فعال: <code>{data.llm.chat_model}</code> · پشتیبان:{' '}
          <code>{data.llm.fallback ? data.llm.fallback.chat_model : 'ندارد'}</code>
        </div>
        {data.llm.profiles.length === 0 ? (
          <div style={{ fontSize: 12.5, color: 'var(--text-dim)' }}>
            برای افزودن پروفایل جدید از `/admin → مدل AI` در تلگرام استفاده کنید.
          </div>
        ) : (
          data.llm.profiles.map((p) => (
            <div key={p.id} class="list-row" style={{ padding: '8px 0', gap: 8 }}>
              <div>
                <div style={{ fontWeight: 700, fontSize: 13 }}>{p.name}</div>
                <div style={{ fontSize: 11, color: 'var(--text-dim)' }}>
                  <code>{p.model}</code> @ {p.host} ({p.access})
                </div>
              </div>
              <div style={{ display: 'flex', gap: 6 }}>
                <button
                  class={`btn btn-sm ${data.llm.active_ids.chat === p.id ? 'btn-primary' : 'btn-ghost'}`}
                  disabled={busy}
                  onClick={() => act('/api/admin/llm/switch', { target: 'chat', profile_id: p.id }, 'مدل چت تغییر کرد')}
                >
                  چت
                </button>
                <button
                  class={`btn btn-sm ${data.llm.active_ids.fallback === p.id ? 'btn-primary' : 'btn-ghost'}`}
                  disabled={busy}
                  onClick={() => act('/api/admin/llm/fallback', { profile_id: p.id }, 'مدل پشتیبان تنظیم شد')}
                  aria-label="مدل پشتیبان"
                >
                  <UiIcon name="shield" size={14} />
                </button>
              </div>
            </div>
          ))
        )}
        <div style={{ display: 'flex', gap: 8, marginTop: 10 }}>
          <button
            class="btn btn-ghost btn-sm"
            disabled={busy}
            onClick={() => act('/api/admin/llm/switch', { target: 'chat', profile_id: '' }, 'بازگشت به .env')}
          >
            <UiIcon name="undo" size={14} /> چت به .env
          </button>
          {data.llm.fallback && (
            <button
              class="btn btn-ghost btn-sm"
              disabled={busy}
              onClick={() => act('/api/admin/llm/fallback', { profile_id: '' }, 'پشتیبان حذف شد')}
            >
              <UiIcon name="undo" size={14} /> حذف پشتیبان
            </button>
          )}
        </div>
      </div>

      {/* Redeem Code Generator */}
      <div class="card-box" style={{ padding: 16 }}>
        <div style={{ fontWeight: 800, fontSize: 14.5, marginBottom: 10, display: 'inline-flex', alignItems: 'center', gap: 6 }}>
          <UiIcon name="ticket" size={16} /> ساخت سریع کد اشتراک VIP
        </div>
        <div style={{ display: 'flex', flexWrap: 'wrap', gap: 8, marginBottom: 12 }}>
          {[
            { days: 7, label: '+ کد ۷ روزه', crown: false },
            { days: 30, label: '+ کد ۳۰ روزه', crown: false },
            { days: 90, label: '+ کد ۹۰ روزه', crown: false },
            { days: 0, label: '+ کد دائمی', crown: true },
          ].map((opt) => (
            <button
              key={opt.days}
              class="btn btn-primary btn-sm"
              disabled={busy}
              onClick={() => act('/api/admin/shop/code', { days: opt.days, max_uses: 1 }, 'کد ساخته شد')}
            >
              {opt.label} {opt.crown ? <UiIcon name="crown" size={14} /> : null}
            </button>
          ))}
        </div>
        {data.codes.slice(0, 8).map((c) => (
          <div key={c.code} class="list-row" style={{ padding: '6px 0' }}>
            <div>
              <code style={{ fontSize: 12.5 }}>{c.code}</code>
              <span style={{ fontSize: 11.5, color: 'var(--text-dim)', marginRight: 8 }}>
                {c.vip_days <= 0 ? 'دائمی' : `${toFa(c.vip_days)} روز`} · {toFa(c.used_count)}/{toFa(c.max_uses)}
              </span>
            </div>
            <button
              class="btn btn-ghost btn-sm"
              onClick={() => {
                navigator.clipboard?.writeText(`/redeem ${c.code}`);
                onToast('کپی شد!', 'ok');
              }}
            >
              کپی
            </button>
          </div>
        ))}
      </div>

      {/* Force-Join Manager */}
      {data.fsub && (
        <div class="card-box" style={{ padding: 16 }}>
          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 10 }}>
            <div style={{ fontWeight: 800, fontSize: 14.5, display: 'inline-flex', alignItems: 'center', gap: 6 }}>
              <UiIcon name="lock" size={16} /> عضویت اجباری (Force-Join)
            </div>
            <div style={{ display: 'flex', gap: 6 }}>
              <button
                class={`btn btn-sm ${data.fsub.enabled ? 'btn-primary' : 'btn-ghost'}`}
                disabled={busy}
                onClick={() => act('/api/admin/fsub/toggle', {}, 'وضعیت عضویت اجباری تغییر کرد')}
              >
                {data.fsub.enabled ? (
                  <>
                    <UiIcon name="checkCircle" size={14} /> روشن
                  </>
                ) : (
                  <>
                    <UiIcon name="ban" size={14} /> خاموش
                  </>
                )}
              </button>
              <button
                class="btn btn-sm btn-ghost"
                disabled={busy}
                onClick={() => act('/api/admin/fsub/scope', {}, 'محدوده عضویت اجباری تغییر کرد')}
              >
                {data.fsub.scope === 'all' ? (
                  <>
                    <UiIcon name="globe" size={14} /> همه چت‌ها
                  </>
                ) : (
                  <>
                    <UiIcon name="user" size={14} /> فقط پیوی
                  </>
                )}
              </button>
            </div>
          </div>
          {data.fsub.channels.length === 0 ? (
            <div style={{ fontSize: 12, color: 'var(--text-dim)', marginBottom: 10 }}>
              هیچ کانالی تنظیم نشده است.
            </div>
          ) : (
            <div style={{ marginBottom: 10 }}>
              {data.fsub.channels.map((ch, idx) => (
                <div key={`${ch.chat_id}-${idx}`} class="list-row" style={{ padding: '6px 0' }}>
                  <div>
                    <div style={{ fontWeight: 700, fontSize: 13 }}>{ch.title}</div>
                    <div style={{ fontSize: 11, color: 'var(--text-dim)' }}>
                      <code>{ch.chat_id}</code>
                    </div>
                  </div>
                  <button
                    class="btn btn-ghost btn-sm"
                    disabled={busy}
                    onClick={() => act('/api/admin/fsub/remove', { index: idx }, 'کانال حذف شد')}
                    aria-label="حذف"
                  >
                    <UiIcon name="trash" size={14} />
                  </button>
                </div>
              ))}
            </div>
          )}
          <div style={{ display: 'flex', gap: 8 }}>
            <input
              type="text"
              value={fsubInput}
              onInput={(e) => setFsubInput((e.target as HTMLInputElement).value)}
              placeholder="@MyChannel یا -100... | لینک"
              style={{
                flex: 1,
                padding: '8px 10px',
                borderRadius: 10,
                border: '1px solid var(--border)',
                background: 'var(--bg-soft, rgba(255,255,255,0.04))',
                color: 'var(--text)',
                fontSize: 12.5,
              }}
            />
            <button
              class="btn btn-primary btn-sm"
              disabled={busy || !fsubInput.trim()}
              onClick={async () => {
                const raw = fsubInput.trim();
                if (!raw || busy) return;
                setBusy(true);
                const res = await client.adminPost('/api/admin/fsub/add', { channel: raw });
                setBusy(false);
                if (res.ok) {
                  setFsubInput('');
                  onToast('کانال اضافه شد', 'ok');
                  load();
                } else {
                  onToast(res.error || 'افزودن کانال ناموفق بود', 'error');
                }
              }}
            >
              <UiIcon name="plus" size={14} /> افزودن
            </button>
          </div>
        </div>
      )}

      {/* Broadcast Composer */}
      <div class="card-box" style={{ padding: 16 }}>
        <div style={{ fontWeight: 800, fontSize: 14.5, marginBottom: 10, display: 'inline-flex', alignItems: 'center', gap: 6 }}>
          <UiIcon name="megaphone" size={16} /> ارسال همگانی (Broadcast)
        </div>
        <div style={{ display: 'flex', gap: 6, marginBottom: 10 }}>
          {(
            [
              { k: 'users', label: 'کاربران پیوی', icon: 'user' as UiIconName },
              { k: 'groups', label: 'گروه‌ها', icon: 'users' as UiIconName },
              { k: 'both', label: 'همه', icon: 'globe' as UiIconName },
            ] as const
          ).map((t) => (
            <button
              key={t.k}
              class={`btn btn-sm ${bcTarget === t.k ? 'btn-primary' : 'btn-ghost'}`}
              disabled={busy}
              onClick={() => setBcTarget(t.k)}
            >
              <UiIcon name={t.icon} size={14} /> {t.label}
            </button>
          ))}
        </div>
        <textarea
          rows={3}
          value={bcText}
          onInput={(e) => setBcText((e.target as HTMLTextAreaElement).value)}
          placeholder="متن پیام همگانی را بنویسید..."
          style={{
            width: '100%',
            padding: '10px 12px',
            borderRadius: 10,
            border: '1px solid var(--border)',
            background: 'var(--bg-soft, rgba(255,255,255,0.04))',
            color: 'var(--text)',
            fontSize: 13,
            marginBottom: 10,
            boxSizing: 'border-box',
          }}
        />
        <button
          class="btn btn-primary btn-sm"
          disabled={busy || !bcText.trim()}
          onClick={async () => {
            const text = bcText.trim();
            if (!text || busy) return;
            if (!window.confirm('پیام همگانی برای مخاطبان انتخاب‌شده ارسال شود؟')) return;
            setBusy(true);
            const res = await client.adminPost('/api/admin/broadcast', { target: bcTarget, text });
            setBusy(false);
            if (res.ok) {
              setBcText('');
              onToast(`ارسال همگانی به ${toFa(res.total || 0)} مقصد شروع شد`, 'ok');
              load();
            } else {
              onToast(res.error || 'خطا در ارسال همگانی', 'error');
            }
          }}
        >
          <UiIcon name="rocket" size={14} /> ارسال همگانی
        </button>
      </div>

      {/* Token Breakdown & Recent Audit */}
      {data.usage.by_model.length > 0 && (
        <div class="card-box" style={{ padding: 16 }}>
          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 8 }}>
            <div style={{ fontWeight: 800, fontSize: 14.5, display: 'inline-flex', alignItems: 'center', gap: 6 }}>
              <UiIcon name="chartBar" size={16} /> مصرف توکن ۷ روزه (مدل‌ها)
            </div>
            <span class="num" style={{ fontSize: 12, color: 'var(--amber)' }}>
              ~${(data.usage.est_usd_window ?? 0).toFixed(3)}
            </span>
          </div>
          {data.usage.by_model.map((m) => (
            <div key={m.model} class="list-row" style={{ padding: '5px 0' }}>
              <code style={{ fontSize: 12 }}>{m.model}</code>
              <span class="num" style={{ fontSize: 12, color: 'var(--text-dim)' }}>
                {toFa(m.requests)} req · {fmtTokens(m.tokens)} tok
              </span>
            </div>
          ))}
        </div>
      )}

      {data.audit.length > 0 && (
        <div class="card-box" style={{ padding: 16 }}>
          <div style={{ fontWeight: 800, fontSize: 14.5, marginBottom: 8, display: 'inline-flex', alignItems: 'center', gap: 6 }}>
            <UiIcon name="scroll" size={16} /> آخرین گزارش‌های Audit
          </div>
          {data.audit.slice(0, 8).map((a) => (
            <div key={a.id} style={{ fontSize: 11.5, padding: '4px 0', color: 'var(--text-dim)' }}>
              <code>{a.action}</code> {a.target ? `→ ${a.target}` : ''} ({a.result})
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
