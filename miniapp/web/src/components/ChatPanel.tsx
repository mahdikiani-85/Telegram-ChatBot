import { useEffect, useRef, useState } from 'preact/hooks';
import type { ChatMessage } from '../types';
import { toFa } from '../lib/format';
import { UiIcon } from './GothicUiIcons';

const QUICK_REPLIES = ['سلام!', 'عالی بود!', 'عجب حرکتی!', 'خوب بازی کردی', 'بریم دست بعد'];

interface ChatCoreProps {
  messages: ChatMessage[];
  myUserId: number;
  onSend: (text: string) => void;
  compact?: boolean;
}

function ChatFeedAndForm({ messages, myUserId, onSend, compact }: ChatCoreProps) {
  const [text, setText] = useState('');
  const listRef = useRef<HTMLDivElement>(null);

  const lastMsgId = messages.length > 0 ? messages[messages.length - 1].id : 0;
  useEffect(() => {
    const el = listRef.current;
    if (el) {
      el.scrollTop = el.scrollHeight;
    }
  }, [lastMsgId, messages.length]);

  const submit = (e: Event) => {
    e.preventDefault();
    const clean = text.trim();
    if (!clean) return;
    onSend(clean);
    setText('');
  };

  return (
    <div class={`chat-core${compact ? ' compact' : ''}`}>
      <div ref={listRef} class="chat-messages">
        {messages.length === 0 ? (
          <div class="chat-empty">
            <UiIcon name="chat" size={18} /> هنوز پیامی ارسال نشده...
            <br />
            <span>می‌تونی با حریف یا هم‌تیمی‌ات چت کنی</span>
          </div>
        ) : (
          messages.map((m) => {
            const mine = m.user_id === myUserId;
            return (
              <div key={m.id} class={`chat-row${mine ? ' mine' : ''}`}>
                {!mine && (
                  <div class="chat-sender">
                    {m.name}
                    {m.seat === null && <span class="chat-spec-tag">تماشاگر</span>}
                  </div>
                )}
                <div class="chat-bubble">{m.text}</div>
              </div>
            );
          })
        )}
      </div>

      <div class="chat-quick-row">
        {QUICK_REPLIES.map((q) => (
          <button
            key={q}
            type="button"
            class="chat-quick-chip"
            onClick={() => onSend(q)}
          >
            {q}
          </button>
        ))}
      </div>

      <form class="chat-form" onSubmit={submit}>
        <input
          class="chat-input"
          type="text"
          maxLength={200}
          placeholder="پیام بنویس..."
          value={text}
          onInput={(e) => setText((e.target as HTMLInputElement).value)}
        />
        <button class="chat-send-btn" type="submit" disabled={!text.trim()} aria-label="ارسال">
          <svg viewBox="0 0 24 24" width="17" height="17" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round">
            <path d="M22 2L11 13" />
            <path d="M22 2L15 22L11 13L2 9L22 2Z" />
          </svg>
        </button>
      </form>
    </div>
  );
}

/** Desktop docked chat card (hidden on mobile; shown inline on >= 900px) */
export function DesktopChatBox({
  messages,
  myUserId,
  onSend,
  title = 'چت اتاق',
  alwaysVisible = false,
}: ChatCoreProps & { title?: string; alwaysVisible?: boolean }) {
  return (
    <div class={`desktop-chat-box${alwaysVisible ? ' always' : ''}`}>
      <div class="desktop-chat-head">
        <span style={{ display: 'inline-flex', alignItems: 'center', gap: 6 }}><UiIcon name="chat" size={15} /> {title}</span>
        {messages.length > 0 && <span class="badge-pill num">{toFa(messages.length)}</span>}
      </div>
      <ChatFeedAndForm messages={messages} myUserId={myUserId} onSend={onSend} compact />
    </div>
  );
}

/** Mobile header button with unread counter badge */
export function MobileChatButton({
  unread,
  onClick,
}: {
  unread: number;
  onClick: () => void;
}) {
  return (
    <button class="icon-btn mobile-chat-trigger" onClick={onClick} title="چت اتاق">
      <svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">
        <path d="M21 11.5a8.38 8.38 0 0 1-.9 3.8 8.5 8.5 0 0 1-7.6 4.7 8.38 8.38 0 0 1-3.8-.9L3 21l1.9-5.7a8.38 8.38 0 0 1-.9-3.8 8.5 8.5 0 0 1 4.7-7.6 8.38 8.38 0 0 1 3.8-.9h.5a8.48 8.48 0 0 1 8 8v.5z" />
      </svg>
      {unread > 0 && <span class="chat-badge num">{unread > 9 ? '+۹' : toFa(unread)}</span>}
    </button>
  );
}

/** Mobile bottom-sheet drawer + ephemeral incoming message toast when closed */
export function MobileChatDrawer({
  open,
  onClose,
  onOpen,
  messages,
  myUserId,
  onSend,
  preview,
}: ChatCoreProps & {
  open: boolean;
  onClose: () => void;
  onOpen: () => void;
  preview: ChatMessage | null;
}) {
  const [kbOffset, setKbOffset] = useState(0);
  const [vpHeight, setVpHeight] = useState<number | null>(null);

  // Keep mobile drawer visible above iOS WKWebView virtual keyboard
  useEffect(() => {
    if (!open || typeof window === 'undefined' || !window.visualViewport) {
      setKbOffset(0);
      setVpHeight(null);
      return;
    }
    const vv = window.visualViewport;
    const sync = () => {
      const hiddenBottom = Math.max(0, Math.round(window.innerHeight - vv.height - vv.offsetTop));
      setKbOffset(hiddenBottom);
      setVpHeight(Math.round(vv.height));
    };
    sync();
    vv.addEventListener('resize', sync);
    vv.addEventListener('scroll', sync);
    return () => {
      vv.removeEventListener('resize', sync);
      vv.removeEventListener('scroll', sync);
    };
  }, [open]);

  const drawerStyle =
    kbOffset > 0 && vpHeight
      ? {
          marginBottom: `${kbOffset}px`,
          height: `${Math.min(Math.round(vpHeight * 0.85), 420)}px`,
        }
      : undefined;

  return (
    <>
      {!open && preview && (
        <button class="chat-preview-pill" onClick={onOpen}>
          <span class="chat-preview-dot" />
          <strong style={{ flexShrink: 0 }}>{preview.name}:</strong>
          <span class="chat-preview-text">{preview.text}</span>
        </button>
      )}

      {open && (
        <div class="chat-drawer-backdrop" onClick={onClose}>
          <div class="chat-drawer" style={drawerStyle} onClick={(e) => e.stopPropagation()}>
            <div class="chat-drawer-handle" />
            <div class="chat-drawer-head">
              <strong style={{ display: 'inline-flex', alignItems: 'center', gap: 6 }}><UiIcon name="chat" size={15} /> چت اتاق</strong>
              <button class="icon-btn" style={{ width: 32, height: 32 }} onClick={onClose}>
                <UiIcon name="close" size={15} />
              </button>
            </div>
            <ChatFeedAndForm messages={messages} myUserId={myUserId} onSend={onSend} />
          </div>
        </div>
      )}
    </>
  );
}
