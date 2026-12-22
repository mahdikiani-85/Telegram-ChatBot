/**
 * Shared Arena Stage Shell for Billiards, Ludo, and Snakes & Ladders.
 * Provides consistent GameHeader (leave, forfeit, mobile chat, sound toggle),
 * TurnTimerBar, ResultOverlay, and MobileChatDrawer across all new games.
 */
import type { ComponentChildren } from 'preact';
import type { ChatMessage, RoomSnapshot, UserInfo } from '../types';
import { GameHeader, ResultOverlay, TurnTimerBar } from './GameHeader';
import { MobileChatButton, MobileChatDrawer } from './ChatPanel';
import { IconFlag } from './Icons';

export interface SharedGameStageProps {
  room: RoomSnapshot;
  user: UserInfo;
  soundOn: boolean;
  onToggleSound: () => void;
  onForfeit: () => void;
  onRematch: () => void;
  onLeave: () => void;
  chatMessages: ChatMessage[];
  onSendChat: (text: string) => void;
  unreadChat: number;
  chatOpen: boolean;
  onOpenChat: () => void;
  onCloseChat: () => void;
  chatPreview: ChatMessage | null;
  children: ComponentChildren;
}

export function GameStageShell({
  room,
  user,
  soundOn,
  onToggleSound,
  onForfeit,
  onRematch,
  onLeave,
  chatMessages,
  onSendChat,
  unreadChat,
  chatOpen,
  onOpenChat,
  onCloseChat,
  chatPreview,
  children,
}: SharedGameStageProps) {
  return (
    <div class="stage-wrap">
      <GameHeader
        room={room}
        soundOn={soundOn}
        onToggleSound={onToggleSound}
        onLeave={onLeave}
        extraActions={
          <>
            <MobileChatButton unread={unreadChat} onClick={onOpenChat} />
            {!room.spectator && room.status === 'playing' && (
              <button
                class="icon-btn"
                onClick={onForfeit}
                title="تسلیم"
                aria-label="تسلیم"
              >
                <IconFlag />
              </button>
            )}
          </>
        }
      />
      <TurnTimerBar room={room} />

      {chatPreview && !chatOpen && (
        <button type="button" class="chat-preview-pill" onClick={onOpenChat}>
          <strong>{chatPreview.name}:</strong> {chatPreview.text}
        </button>
      )}

      {children}

      <ResultOverlay
        room={room}
        user={user}
        onRematch={onRematch}
        onLeave={onLeave}
      />

      <MobileChatDrawer
        open={chatOpen}
        onOpen={onOpenChat}
        onClose={onCloseChat}
        preview={chatPreview}
        messages={chatMessages}
        myUserId={user.id}
        onSend={onSendChat}
      />
    </div>
  );
}
