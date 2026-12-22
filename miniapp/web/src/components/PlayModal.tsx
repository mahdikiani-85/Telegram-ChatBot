import { useEffect, useRef, useState } from 'preact/hooks';
import type { CatalogGame } from '../types';
import { toFa } from '../lib/format';
import { sound } from '../lib/sound';
import { GameArt } from './Icons';
import { GothicCorners } from './GothicAtmosphere';
import { UiIcon } from './GothicUiIcons';
import { GOTHIC_CUES, loadSavedCue, saveCueChoice } from '../games/BilliardsCues';

interface PlayModalProps {
  game: CatalogGame;
  inGroup?: boolean;
  groupTitle?: string;
  onClose: () => void;
  onQuickMatch: (options: Record<string, unknown>) => void;
  onCreateBot: (options: Record<string, unknown>, level: number, side: 'auto' | 'white' | 'black' | 'random') => void;
  onCreateRoom: (options: Record<string, unknown>, isPublic: boolean, announceGroup: boolean) => void;
}

export function PlayModal({
  game,
  inGroup = false,
  groupTitle = '',
  onClose,
  onQuickMatch,
  onCreateBot,
  onCreateRoom,
}: PlayModalProps) {
  const [modeIdx, setModeIdx] = useState(0);
  const [mapIdx, setMapIdx] = useState(0);
  const [cueId, setCueId] = useState(() => loadSavedCue());
  const [hokmTarget, setHokmTarget] = useState(7);
  const [botLevel, setBotLevel] = useState(2);
  const [side, setSide] = useState<'auto' | 'white' | 'black' | 'random'>('random');
  const [isPublic, setIsPublic] = useState(true);
  const [announceGroup, setAnnounceGroup] = useState(true);
  const primaryBtnRef = useRef<HTMLButtonElement>(null);

  useEffect(() => {
    setModeIdx(0);
    setMapIdx(0);
    requestAnimationFrame(() => primaryBtnRef.current?.focus());
  }, [game.key]);

  const selectedMode = game.modes[modeIdx] || game.modes[0];
  const selectedMap = game.maps && game.maps.length > 0 ? game.maps[mapIdx] || game.maps[0] : null;
  const buildOptions = (): Record<string, unknown> => {
    const base = { ...(selectedMode?.options || {}) };
    if (game.key === 'hokm') {
      base.target = hokmTarget;
    }
    if (selectedMap) {
      base.map = selectedMap.id;
    }
    return base;
  };

  return (
    <div class="modal-backdrop" role="dialog" aria-modal="true" onClick={onClose}>
      <div class="modal-card" onClick={(e) => e.stopPropagation()}>
        <GothicCorners variant="iron" size={22} />
        <div class="modal-head">
          <div style={{ display: 'flex', alignItems: 'center', gap: 11 }}>
            <div class="game-art" style={{ width: 46, height: 46 }}>
              <GameArt game={game.key} size={46} />
            </div>
            <div>
              <h3>{game.title}</h3>
              <div style={{ fontSize: 12, color: 'var(--text-dim)' }}>{game.subtitle}</div>
            </div>
          </div>
          <button class="icon-btn" onClick={onClose} aria-label="بستن">
            <UiIcon name="close" size={16} />
          </button>
        </div>

        {game.modes.length > 1 && (
          <>
            <label class="field-label">حالت بازی</label>
            <div class="chip-group">
              {game.modes.map((m, idx) => (
                <button
                  key={m.id}
                  class={`chip${modeIdx === idx ? ' active' : ''}`}
                  onClick={() => {
                    sound.play('ui');
                    setModeIdx(idx);
                  }}
                >
                  {m.label}
                </button>
              ))}
            </div>
          </>
        )}

        {game.maps && game.maps.length > 0 && (
          <>
            <label class="field-label">انتخاب نقشه (مپ)</label>
            <div class="chip-group">
              {game.maps.map((mp, idx) => (
                <button
                  key={mp.id}
                  class={`chip amber${mapIdx === idx ? ' active' : ''}`}
                  onClick={() => {
                    sound.play('ui');
                    setMapIdx(idx);
                  }}
                >
                  {mp.title}
                </button>
              ))}
            </div>
            {selectedMap?.subtitle && (
              <div style={{ fontSize: 11.5, color: 'var(--text-dim)', marginTop: 4, marginBottom: 4 }}>
                {selectedMap.subtitle}
              </div>
            )}
          </>
        )}

        {game.key === 'billiards' && (
          <>
            <label class="field-label">چوب بیلیارد (قابل تغییر در حین بازی)</label>
            <div class="chip-group">
              {GOTHIC_CUES.map((c) => (
                <button
                  key={c.id}
                  class={`chip${cueId === c.id ? ' active' : ''}`}
                  onClick={() => {
                    sound.play('ui');
                    setCueId(c.id);
                    saveCueChoice(c.id);
                  }}
                >
                  {c.title}
                </button>
              ))}
            </div>
          </>
        )}

        {game.key === 'hokm' && (
          <>
            <label class="field-label">امتیاز نهایی برد</label>
            <div class="chip-group">
              {[3, 5, 7].map((t) => (
                <button
                  key={t}
                  class={`chip amber${hokmTarget === t ? ' active' : ''}`}
                  onClick={() => {
                    sound.play('ui');
                    setHokmTarget(t);
                  }}
                >
                  تا {toFa(t)} امتیاز
                </button>
              ))}
            </div>
          </>
        )}

        <label class="field-label">سطح ربات هوشمند</label>
        <div class="chip-group">
          {[
            { v: 1, label: 'آسان' },
            { v: 2, label: 'متوسط' },
            { v: 3, label: 'استاد' },
          ].map((lvl) => (
            <button
              key={lvl.v}
              class={`chip${botLevel === lvl.v ? ' active' : ''}`}
              onClick={() => {
                sound.play('ui');
                setBotLevel(lvl.v);
              }}
            >
              {lvl.label}
            </button>
          ))}
        </div>

        {game.key === 'chess' && (
          <>
            <label class="field-label">رنگ مهره در بازی با ربات</label>
            <div class="chip-group">
              {[
                { v: 'white' as const, icon: 'kingWhite' as const, label: 'سفید' },
                { v: 'random' as const, icon: 'dice' as const, label: 'تصادفی' },
                { v: 'black' as const, icon: 'kingBlack' as const, label: 'سیاه' },
              ].map((opt) => (
                <button
                  key={opt.v}
                  class={`chip${side === opt.v ? ' active' : ''}`}
                  onClick={() => {
                    sound.play('ui');
                    setSide(opt.v);
                  }}
                >
                  <UiIcon name={opt.icon} size={14} /> {opt.label}
                </button>
              ))}
            </div>
          </>
        )}

        <div class="play-actions">
          <button
            ref={primaryBtnRef}
            class="btn btn-primary btn-block"
            onClick={() => {
              sound.play('ui');
              onQuickMatch(buildOptions());
              onClose();
            }}
          >
            <UiIcon name="bolt" size={16} /> جستجوی حریف آنلاین
          </button>

          <button
            class="btn btn-amber btn-block"
            onClick={() => {
              sound.play('ui');
              onCreateBot(buildOptions(), botLevel, side);
              onClose();
            }}
          >
            <UiIcon name="bot" size={16} /> بازی فوری با ربات
          </button>

          {inGroup && (
            <button
              class={`chip${announceGroup ? ' active' : ''}`}
              style={{
                width: '100%',
                justifyContent: 'space-between',
                display: 'flex',
                alignItems: 'center',
                padding: '9px 12px',
                fontSize: 12.5,
              }}
              onClick={() => setAnnounceGroup((v) => !v)}
            >
              <span style={{ display: 'inline-flex', alignItems: 'center', gap: 6 }}>
                <UiIcon name="megaphone" size={15} />
                ارسال دعوت‌نامه به گروه{groupTitle ? ` «${groupTitle.slice(0, 20)}»` : ''}
              </span>
              <strong>{announceGroup ? <><UiIcon name="check" size={13} /> روشن</> : 'خاموش'}</strong>
            </button>
          )}

          <div class="play-actions-row">
            <button
              class="btn btn-ghost"
              onClick={() => {
                sound.play('ui');
                onCreateRoom(buildOptions(), isPublic, inGroup ? announceGroup : false);
                onClose();
              }}
            >
              <UiIcon name="users" size={15} /> ساخت اتاق دوستان
            </button>
            <button
              class="btn btn-ghost"
              style={{ fontSize: 12.5 }}
              onClick={() => setIsPublic((p) => !p)}
            >
              <UiIcon name={isPublic ? 'globe' : 'lock'} size={15} /> {isPublic ? 'اتاق عمومی' : 'اتاق خصوصی'}
            </button>
          </div>
        </div>
      </div>
    </div>
  );
}
