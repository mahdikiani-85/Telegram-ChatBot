import { useEffect, useState } from 'preact/hooks';
import type { GameKey, OpenRoomItem } from '../types';
import { GAME_TITLES, formatOptionsLabel, toFa } from '../lib/format';
import { GameArt } from '../components/Icons';

interface RoomsViewProps {
  rooms: OpenRoomItem[];
  onRefresh: (game?: GameKey) => void;
  onJoin: (code: string) => void;
}

const FILTERS: { key: GameKey | 'all'; label: string }[] = [
  { key: 'all', label: 'همه' },
  { key: 'billiards', label: 'بیلیارد' },
  { key: 'ludo', label: 'منچ' },
  { key: 'snakes', label: 'مار و پله' },
  { key: 'hokm', label: 'حکم' },
  { key: 'chess', label: 'شطرنج' },
  { key: 'connect4', label: '۴ در ردیف' },
  { key: 'xo', label: 'دوز' },
];

export function RoomsView({ rooms, onRefresh, onJoin }: RoomsViewProps) {
  const [filter, setFilter] = useState<GameKey | 'all'>('all');

  useEffect(() => {
    onRefresh(filter === 'all' ? undefined : filter);
    const id = window.setInterval(() => {
      onRefresh(filter === 'all' ? undefined : filter);
    }, 6000);
    return () => clearInterval(id);
  }, [filter]);

  return (
    <div>
      <div class="section-head">
        <h2>اتاق‌های باز</h2>
        <button
          class="btn btn-ghost btn-sm"
          onClick={() => onRefresh(filter === 'all' ? undefined : filter)}
        >
          ↻ بروزرسانی
        </button>
      </div>

      <div class="chip-group">
        {FILTERS.map((f) => (
          <button
            key={f.key}
            class={`chip${filter === f.key ? ' active' : ''}`}
            onClick={() => setFilter(f.key)}
          >
            {f.label}
          </button>
        ))}
      </div>

      <div class="card-box">
        {rooms.length === 0 ? (
          <div class="empty-state">
            در حال حاضر اتاق عمومی منتظر بازیکن وجود ندارد.
            <br />
            از بخش سالن یک اتاق جدید بساز یا جستجوی آنلاین بزن!
          </div>
        ) : (
          rooms.map((r) => (
            <div key={r.id} class="list-row">
              <div style={{ display: 'flex', alignItems: 'center', gap: 11, minWidth: 0 }}>
                <div class="game-art" style={{ width: 42, height: 42 }}>
                  <GameArt game={r.game} size={42} />
                </div>
                <div style={{ minWidth: 0 }}>
                  <div style={{ fontWeight: 800, fontSize: 14 }}>
                    {GAME_TITLES[r.game]} · میزبان: {r.host}
                  </div>
                  <div style={{ fontSize: 12, color: 'var(--text-dim)' }}>
                    {formatOptionsLabel(r.game, r.options)} ·{' '}
                    <span class="num">
                      {toFa(r.have)}/{toFa(r.need)} بازیکن
                    </span>
                  </div>
                </div>
              </div>
              <button class="btn btn-primary btn-sm" onClick={() => onJoin(r.code)}>
                ورود
              </button>
            </div>
          ))
        )}
      </div>
    </div>
  );
}
