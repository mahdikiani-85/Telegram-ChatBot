/**
 * Death Note Gothic Chess Pieces — Single-Atlas WebP Sprite Renderer.
 *
 * Architecture:
 * - One 6x2 transparent WebP sprite atlas (`src/assets/chess/pieces.webp`, ~64 KB total)
 *   containing all 12 custom Death Note Gothic pieces (White ivory/silver top row,
 *   Black obsidian/crimson/skull/scythe/bat-wing bottom row) at 160x160 per cell (3x mobile DPR).
 * - Single HTTP request, single GPU texture decode, 1 DOM <span> per piece (zero SVG node bloat,
 *   zero gradient ID collisions, zero native <img> drag-ghost conflicts).
 */
import chessAtlasUrl from '../assets/chess/pieces.webp';

const PIECE_COL: Record<string, number> = {
  k: 0,
  q: 1,
  r: 2,
  b: 3,
  n: 4,
  p: 5,
};

let atlasPreloaded = false;

/** Warm the browser image cache once when the chess view mounts so pieces render instantaneously. */
export function preloadChessAtlas(): void {
  if (atlasPreloaded || typeof window === 'undefined') return;
  atlasPreloaded = true;
  const img = new Image();
  img.decoding = 'async';
  img.src = chessAtlasUrl;
}

export function ChessPieceSVG({
  piece,
  className = 'chess-piece',
}: {
  piece: string;
  className?: string;
}) {
  const isWhite = piece === piece.toUpperCase();
  const k = piece.toLowerCase();
  const col = PIECE_COL[k];
  if (col === undefined) return null;

  // CSS background-position percentage formula for N cells with background-size (N*100)%:
  // pos = col / (N - 1) * 100%  ->  0%, 20%, 40%, 60%, 80%, 100% across 6 columns; 0% / 100% across 2 rows.
  const posX = `${col * 20}%`;
  const posY = isWhite ? '0%' : '100%';

  return (
    <span
      class={`${className} chess-sprite ${isWhite ? 'piece-white' : 'piece-black'}`}
      style={{
        backgroundImage: `url(${chessAtlasUrl})`,
        backgroundPosition: `${posX} ${posY}`,
      }}
      aria-hidden="true"
    />
  );
}
