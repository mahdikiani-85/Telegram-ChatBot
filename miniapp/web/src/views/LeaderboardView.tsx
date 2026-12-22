import { useEffect, useState } from 'preact/hooks';
import type { LeaderboardRow, UserInfo } from '../types';
import type { ArenaClient } from '../lib/client';
import { toFa } from '../lib/format';
import { UiIcon } from '../components/GothicUiIcons';

interface LeaderboardViewProps {
  client: ArenaClient;
  user: UserInfo;
}

const TABS = [
  { key: 'overall', label: 'کلی' },
  { key: 'billiards', label: 'بیلیارد' },
  { key: 'ludo', label: 'منچ' },
  { key: 'snakes', label: 'مار و پله' },
  { key: 'chess', label: 'شطرنج' },
  { key: 'hokm', label: 'حکم' },
  { key: 'connect4', label: '۴ در ردیف' },
  { key: 'xo', label: 'دوز' },
];

export function LeaderboardView({ client, user }: LeaderboardViewProps) {
  const [game, setGame] = useState('overall');
  const [scope, setScope] = useState<'global' | 'group'>(
    user.scope !== 'global' ? 'group' : 'global',
  );
  const [loading, setLoading] = useState(true);
  const [failed, setFailed] = useState(false);
  const [reloadSeq, setReloadSeq] = useState(0);
  const [title, setTitle] = useState('رتبه‌بندی سراسری');
  const [rows, setRows] = useState<LeaderboardRow[]>([]);
  const [you, setYou] = useState<LeaderboardRow | null>(null);

  useEffect(() => {
    let alive = true;
    setLoading(true);
    setFailed(false);
    client.fetchLeaderboard(game, scope).then((res) => {
      if (!alive) return;
      if (res) {
        setTitle(res.title);
        setRows(res.rows);
        setYou(res.you);
        setFailed(false);
      } else {
        setRows([]);
        setYou(null);
        setFailed(true);
      }
      setLoading(false);
    });
    return () => {
      alive = false;
    };
  }, [game, scope, reloadSeq]);

  return (
    <div>
      <div class="section-head">
        <h2 style={{ display: 'inline-flex', alignItems: 'center', gap: 7 }}>
          <UiIcon name="trophy" size={19} /> {title}
        </h2>
        {user.scope !== 'global' && (
          <div style={{ display: 'flex', gap: 6 }}>
            <button
              class={`chip${scope === 'group' ? ' active' : ''}`}
              style={{ padding: '5px 10px', fontSize: 12 }}
              onClick={() => setScope('group')}
            >
              این گروه
            </button>
            <button
              class={`chip${scope === 'global' ? ' active' : ''}`}
              style={{ padding: '5px 10px', fontSize: 12 }}
              onClick={() => setScope('global')}
            >
              سراسری
            </button>
          </div>
        )}
      </div>

      <div class="chip-group">
        {TABS.map((t) => (
          <button
            key={t.key}
            class={`chip${game === t.key ? ' active' : ''}`}
            onClick={() => setGame(t.key)}
          >
            {t.label}
          </button>
        ))}
      </div>

      {you && (
        <div
          class="card-box"
          style={{ marginBottom: 12, borderColor: 'rgba(201, 162, 82, 0.55)' }}
        >
          <div class="list-row me">
            <div style={{ display: 'flex', alignItems: 'center', gap: 10 }}>
              <span class="rank-badge num">{toFa(you.rank)}</span>
              <div>
                <div style={{ fontWeight: 800, fontSize: 14 }}>جایگاه شما</div>
                <div style={{ fontSize: 12, color: 'var(--text-dim)' }}>
                  {you.tier_label} · {toFa(you.wins)} برد از {toFa(you.played)} بازی
                </div>
              </div>
            </div>
            <div class="num" style={{ fontWeight: 800, fontSize: 16, color: 'var(--gold-hi)' }}>
              {toFa(you.rating)}
            </div>
          </div>
        </div>
      )}

      <div class="card-box">
        {loading ? (
          <div class="empty-state">
            <div class="spinner" style={{ margin: '0 auto 10px' }} />
            در حال دریافت رتبه‌بندی...
          </div>
        ) : failed ? (
          <div class="empty-state">
            خطا در دریافت جدول رتبه‌بندی.
            <div style={{ marginTop: 10 }}>
              <button class="btn btn-ghost btn-sm" onClick={() => setReloadSeq((n) => n + 1)}>
                ↻ تلاش مجدد
              </button>
            </div>
          </div>
        ) : rows.length === 0 ? (
          <div class="empty-state">
            هنوز مسابقه‌ای در این جدول ثبت نشده است. اولین نفر باش!
          </div>
        ) : (
          rows.map((r) => (
            <div key={r.user_id} class={`list-row${r.user_id === user.id ? ' me' : ''}`}>
              <div style={{ display: 'flex', alignItems: 'center', gap: 11, minWidth: 0 }}>
                <span class={`rank-badge num${r.rank <= 3 ? ` r${r.rank}` : ''}`}>
                  {r.rank === 1 ? (
                    <UiIcon name="medal1" size={19} />
                  ) : r.rank === 2 ? (
                    <UiIcon name="medal2" size={19} />
                  ) : r.rank === 3 ? (
                    <UiIcon name="medal3" size={19} />
                  ) : (
                    toFa(r.rank)
                  )}
                </span>
                <div style={{ minWidth: 0 }}>
                  <div
                    style={{
                      fontWeight: 700,
                      fontSize: 14,
                      whiteSpace: 'nowrap',
                      overflow: 'hidden',
                      textOverflow: 'ellipsis',
                    }}
                  >
                    {r.name}
                  </div>
                  <div style={{ fontSize: 11.5, color: 'var(--text-dim)' }}>
                    {r.tier_label} · {toFa(r.wins)} برد / {toFa(r.played)} بازی
                  </div>
                </div>
              </div>
              <div class="num" style={{ fontWeight: 800, fontSize: 15 }}>
                {toFa(r.rating)}
              </div>
            </div>
          ))
        )}
      </div>
    </div>
  );
}
