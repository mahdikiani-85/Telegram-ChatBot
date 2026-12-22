import { useState } from 'preact/hooks';
import type { CatalogGame, LiveStats, UserInfo } from '../types';
import { toFa } from '../lib/format';
import { GameArt } from '../components/Icons';
import { GothicCorners } from '../components/GothicAtmosphere';
import { UiIcon } from '../components/GothicUiIcons';

interface HomeViewProps {
  user: UserInfo;
  stats: LiveStats;
  onSelectGame: (game: CatalogGame) => void;
  onJoinCode: (code: string) => void;
}

export function HomeView({ user, stats, onSelectGame, onJoinCode }: HomeViewProps) {
  const [code, setCode] = useState('');

  const submitCode = (e: Event) => {
    e.preventDefault();
    const cleaned = code.trim().toUpperCase();
    if (cleaned.length >= 4) {
      onJoinCode(cleaned);
      setCode('');
    }
  };

  return (
    <div>
      {/* Death Note Gothic Hero + Room Code Banner (Reference #6) */}
      <div class="hero-bar">
        <GothicCorners variant="iron" size={22} />
        <div style={{ position: 'relative', zIndex: 2 }}>
          <div class="hero-greeting" style={{ display: 'flex', alignItems: 'center', gap: 7 }}>
            <UiIcon name="feather" size={18} />
            <span>سلام {user.name}</span>
          </div>
          <div class="hero-sub">
            {user.scope !== 'global' && user.scope_title
              ? `متصل به جدول گروه «${user.scope_title}»`
              : 'یک بازی انتخاب کن یا با کد اتاق وارد شو'}
          </div>
        </div>
        <form class="code-join" style={{ position: 'relative', zIndex: 2 }} onSubmit={submitCode}>
          <input
            class="input code-input"
            placeholder="کد اتاق"
            maxLength={8}
            value={code}
            onInput={(e) => setCode((e.target as HTMLInputElement).value.toUpperCase())}
          />
          <button class="btn btn-primary btn-sm" type="submit" disabled={code.trim().length < 4}>
            ورود
          </button>
        </form>
      </div>

      <div class="section-head">
        <h2>بازی‌های آنلاین</h2>
        <span class="num">{toFa(stats.online)} بازیکن آنلاین</span>
      </div>

      <div class="game-grid">
        {stats.catalog.map((g) => {
          const activeCount = stats.playing_by_game[g.key] || 0;
          return (
            <button
              key={g.key}
              class={`game-card accent-${g.accent}`}
              onClick={() => onSelectGame(g)}
            >
              <GothicCorners variant="iron" size={20} />

              <div class="game-card-top">
                <div class="game-art">
                  <GameArt game={g.key} size={52} />
                </div>
                {activeCount > 0 ? (
                  <span class="badge-pill live num">● {toFa(activeCount)} در حال بازی</span>
                ) : (
                  <span class="badge-pill">{g.players}</span>
                )}
              </div>

              <div class="game-card-body">
                <h3 class="game-card-title">{g.title}</h3>
                <p class="game-card-sub">{g.subtitle}</p>
              </div>

              <div class="game-card-foot">
                <span>{g.modes[0]?.label}</span>
                <span class="cta">شروع ←</span>
              </div>
            </button>
          );
        })}
      </div>
    </div>
  );
}
