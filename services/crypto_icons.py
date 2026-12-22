"""Embedded official-style SVG vector icons for cryptocurrencies + pure-Python
4x-supersampled SVG-to-Pillow rasterizer (zero external C/Cairo dependencies —
works identically on FadeHost, Docker, and local Linux).

Supports:
- `<circle>`, `<ellipse>`, `<rect>`, `<polygon>`, `<polyline>`, `<line>`, `<path>`
- SVG path commands: `M/m`, `L/l`, `H/h`, `V/v`, `C/c`, `S/s`, `Q/q`, `T/t`, `Z/z`
- Even-odd compound path cutouts (e.g. inner holes in Bitcoin ₿ & Dogecoin Ð)
- `fill`, `fill-opacity`, `stroke`, `stroke-width`, `stroke-linecap`, `stroke-linejoin`
- `transform="rotate(...) translate(...) scale(...)"`
- `url(#grad)` `<linearGradient>` fills
"""
from __future__ import annotations

import functools
import math
import re
import xml.etree.ElementTree as ET

from PIL import Image, ImageChops, ImageDraw

# =============================================================================
# Embedded SVG Vector Icons (viewBox="0 0 128 128")
# =============================================================================
CRYPTO_SVGS: dict[str, str] = {
    # Bitcoin (₿) — iconic tilted official Bitcoin monogram on #F7931A
    "BTC": """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 128 128">
  <circle cx="64" cy="64" r="64" fill="#F7931A"/>
  <path fill="#FFFFFF" fill-rule="evenodd" d="M92.3 55.6c1.3-8.6-5.3-13.2-14.2-16.3l2.9-11.6-7.1-1.8-2.8 11.3c-1.9-.5-3.8-.9-5.7-1.3l2.8-11.4-7.1-1.8-2.9 11.6c-1.5-.4-3-.7-4.5-1.1l0 0-9.8-2.4-1.9 7.6s5.3 1.2 5.2 1.3c2.9.7 3.4 2.6 3.3 4.1l-3.3 13.3c.2.1.5.1.7.2-.2-.1-.5-.1-.8-.2l-4.6 18.6c-.4.9-1.2 2.2-3.2 1.7.1.1-5.2-1.3-5.2-1.3l-3.5 8.1 9.2 2.3c1.7.4 3.4.9 5.1 1.3l-2.9 11.8 7.1 1.8 2.9-11.7c1.9.5 3.8 1 5.7 1.5l-2.9 11.6 7.1 1.8 2.9-11.8c12.1 2.3 21.2 1.4 25-9.6 3.1-8.8-.2-13.9-6.5-17.2 4.6-1.1 8.1-4.1 9.1-10.4zM76.1 78.4c-2.2 8.8-17 4.1-21.8 2.9l3.9-15.6c4.8 1.2 20.2 3.6 17.9 12.7zm2.2-22.4c-2 8-14.3 3.9-18.3 2.9l3.5-14.1c4 1 16.9 2.9 14.8 11.2z"/>
</svg>""",

    # Ethereum (Ξ) — official multi-faceted crystal octahedron on #627EEA
    "ETH": """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 128 128">
  <circle cx="64" cy="64" r="64" fill="#627EEA"/>
  <polygon fill="#FFFFFF" fill-opacity="0.62" points="64,19 64,53.2 92,65.7"/>
  <polygon fill="#FFFFFF" points="64,19 36,65.7 64,53.2"/>
  <polygon fill="#FFFFFF" fill-opacity="0.62" points="64,86.7 64,109 92.1,70.9"/>
  <polygon fill="#FFFFFF" points="64,109 64,86.7 36,70.9"/>
  <polygon fill="#FFFFFF" fill-opacity="0.22" points="64,81.5 92,65.7 64,53.2"/>
  <polygon fill="#FFFFFF" fill-opacity="0.62" points="36,65.7 64,81.5 64,53.2"/>
</svg>""",

    # Tether (USDT / ₮) — official T-bar + 3D elliptical collar ring on #26A17B
    "USDT": """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 128 128">
  <circle cx="64" cy="64" r="64" fill="#26A17B"/>
  <path fill="#FFFFFF" fill-rule="evenodd" d="M71.7 69.2c-.4 0-2.7.2-7.6.2-3.9 0-6.7-.1-7.7-.2-15.2-.7-26.6-3.3-26.6-6.5 0-3.2 11.4-5.8 26.6-6.5v10.4c1 .1 3.9.2 7.8.2 4.7 0 7-.2 7.5-.2V56.2c15.2.7 26.5 3.3 26.5 6.5 0 3.2-11.3 5.8-26.5 6.5zm0-14.1V45.8h21.2V31.6H35.1v14.2h21.3v9.3C39.1 55.9 26 59.3 26 63.4c0 4.1 13.1 7.5 30.4 8.3V101h15.3V71.7c17.3-.8 30.3-4.2 30.3-8.3 0-4.1-13-7.5-30.3-8.3z"/>
</svg>""",

    # Toncoin (TON) — official rounded crystal diamond with center split on #0098EA
    "TON": """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 128 128">
  <circle cx="64" cy="64" r="64" fill="#0098EA"/>
  <path fill="none" stroke="#FFFFFF" stroke-width="8.5" stroke-linejoin="round" stroke-linecap="round" d="M37 38 L91 38 C98 38 102 45 98 51 L68 99 C66 102 62 102 60 99 L30 51 C26 45 30 38 37 38 Z"/>
  <line x1="64" y1="38" x2="64" y2="99" stroke="#FFFFFF" stroke-width="7.5" stroke-linecap="round"/>
</svg>""",

    # Solana (SOL) — official 3 slanted aurora-gradient bars on dark obsidian
    "SOL": """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 128 128">
  <defs>
    <linearGradient id="solg" x1="0" y1="1" x2="1" y2="0">
      <stop offset="0%" stop-color="#9945FF"/>
      <stop offset="50%" stop-color="#43B4CA"/>
      <stop offset="100%" stop-color="#14F195"/>
    </linearGradient>
  </defs>
  <circle cx="64" cy="64" r="64" fill="#0E111B"/>
  <polygon fill="url(#solg)" points="35,44 96,44 85,32 24,32"/>
  <polygon fill="url(#solg)" points="24,69 85,69 96,57 35,57"/>
  <polygon fill="url(#solg)" points="35,96 96,96 85,84 24,84"/>
</svg>""",

    # BNB — official Binance interlocking diamonds on #F3BA2F
    "BNB": """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 128 128">
  <circle cx="64" cy="64" r="64" fill="#F3BA2F"/>
  <polygon fill="#FFFFFF" points="64,25 46,43 54,51 64,41 74,51 82,43"/>
  <polygon fill="#FFFFFF" points="64,103 46,85 54,77 64,87 74,77 82,85"/>
  <polygon fill="#FFFFFF" points="64,54 74,64 64,74 54,64"/>
  <polygon fill="#FFFFFF" points="35,54 45,64 35,74 25,64"/>
  <polygon fill="#FFFFFF" points="93,54 103,64 93,74 83,64"/>
</svg>""",

    # XRP — official dual sweeping ribbons on obsidian
    "XRP": """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 128 128">
  <circle cx="64" cy="64" r="64" fill="#18202C"/>
  <path fill="#FFFFFF" d="M30,33 L42,33 L64,54 L86,33 L98,33 L70,60 C66.7,63.2 61.3,63.2 58,60 Z"/>
  <path fill="#FFFFFF" d="M30,95 L42,95 L64,74 L86,95 L98,95 L70,68 C66.7,64.8 61.3,64.8 58,68 Z"/>
</svg>""",

    # Dogecoin (Ð) — bold official D + horizontal crossbar on #C2A633
    "DOGE": """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 128 128">
  <circle cx="64" cy="64" r="64" fill="#C2A633"/>
  <path fill="#FFFFFF" fill-rule="evenodd" d="M44,31 L66,31 C86,31 98,44 98,64 C98,84 86,97 66,97 L44,97 Z M57,43 L57,85 L66,85 C79,85 85,77 85,64 C85,51 79,43 66,43 Z"/>
  <rect x="33" y="58" width="44" height="12" rx="3" fill="#FFFFFF"/>
</svg>""",

    # TRON (TRX) — official geometric crimson diamond prism on #EB0029
    "TRX": """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 128 128">
  <circle cx="64" cy="64" r="64" fill="#EB0029"/>
  <polygon fill="none" stroke="#FFFFFF" stroke-width="5.5" stroke-linejoin="round" points="30,31 99,45 57,100"/>
  <polygon fill="none" stroke="#FFFFFF" stroke-width="5.5" stroke-linejoin="round" points="86,33 99,45 64,58 30,31"/>
  <line x1="64" y1="58" x2="57" y2="100" stroke="#FFFFFF" stroke-width="5.5" stroke-linecap="round"/>
  <line x1="64" y1="58" x2="86" y2="33" stroke="#FFFFFF" stroke-width="5.5" stroke-linecap="round"/>
</svg>""",

    # Litecoin (Ł) — official tilted L + slash bar on #345D9D
    "LTC": """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 128 128">
  <circle cx="64" cy="64" r="64" fill="#345D9D"/>
  <polygon fill="#FFFFFF" points="54,28 70,28 58,76 92,76 88,91 38,91"/>
  <polygon fill="#FFFFFF" points="34,63 78,49 81,59 37,73"/>
</svg>""",

    # Cardano (ADA) — official concentric starburst dots on #0033AD
    "ADA": """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 128 128">
  <circle cx="64" cy="64" r="64" fill="#0033AD"/>
  <circle cx="64" cy="46" r="6.2" fill="#FFFFFF"/>
  <circle cx="79.6" cy="55" r="6.2" fill="#FFFFFF"/>
  <circle cx="79.6" cy="73" r="6.2" fill="#FFFFFF"/>
  <circle cx="64" cy="82" r="6.2" fill="#FFFFFF"/>
  <circle cx="48.4" cy="73" r="6.2" fill="#FFFFFF"/>
  <circle cx="48.4" cy="55" r="6.2" fill="#FFFFFF"/>
  <circle cx="64" cy="29" r="4.2" fill="#FFFFFF"/>
  <circle cx="94.3" cy="46.5" r="4.2" fill="#FFFFFF"/>
  <circle cx="94.3" cy="81.5" r="4.2" fill="#FFFFFF"/>
  <circle cx="64" cy="99" r="4.2" fill="#FFFFFF"/>
  <circle cx="33.7" cy="81.5" r="4.2" fill="#FFFFFF"/>
  <circle cx="33.7" cy="46.5" r="4.2" fill="#FFFFFF"/>
  <circle cx="80" cy="36" r="3.1" fill="#FFFFFF"/>
  <circle cx="96" cy="64" r="3.1" fill="#FFFFFF"/>
  <circle cx="80" cy="92" r="3.1" fill="#FFFFFF"/>
  <circle cx="48" cy="92" r="3.1" fill="#FFFFFF"/>
  <circle cx="32" cy="64" r="3.1" fill="#FFFFFF"/>
  <circle cx="48" cy="36" r="3.1" fill="#FFFFFF"/>
</svg>""",

    # Avalanche (AVAX) — official stylized A peak + right delta on #E84142
    "AVAX": """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 128 128">
  <circle cx="64" cy="64" r="64" fill="#E84142"/>
  <path fill="#FFFFFF" d="M64,26 C66,26 67.8,27.2 68.8,29 L76,42 L53,84 C51.6,86.5 49,88 46.2,88 L33,88 C29.2,88 26.8,83.8 28.8,80.5 L59.2,29 C60.2,27.2 62,26 64,26 Z"/>
  <path fill="#FFFFFF" d="M84,61 C85.8,58 90.2,58 92,61 L101,78 C103,81.5 100.5,88 96.5,88 L75.5,88 C71.5,88 69,81.5 71,78 Z"/>
</svg>""",

    # Notcoin (NOT) — official minimal inverted hollow triangle on matte black
    "NOT": """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 128 128">
  <circle cx="64" cy="64" r="64" fill="#111114"/>
  <path fill="none" stroke="#FFFFFF" stroke-width="8.5" stroke-linejoin="round" stroke-linecap="round" d="M34,42 L94,42 L64,95 Z"/>
</svg>""",

    # Shiba Inu (SHIB) — clean geometric Shiba crest on #E44816
    "SHIB": """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 128 128">
  <circle cx="64" cy="64" r="64" fill="#E44816"/>
  <circle cx="64" cy="64" r="50" fill="none" stroke="#FBBF24" stroke-width="4.5"/>
  <polygon fill="#FFFFFF" points="35,34 52,48 40,63"/>
  <polygon fill="#FFFFFF" points="93,34 76,48 88,63"/>
  <polygon fill="#FFFFFF" points="40,56 64,44 88,56 84,84 64,98 44,84"/>
  <polygon fill="#E44816" points="51,62 58,66 51,69"/>
  <polygon fill="#E44816" points="77,62 70,66 77,69"/>
  <polygon fill="#1E293B" points="59,75 69,75 64,82"/>
</svg>""",

    # Polkadot (DOT) — official 6-dot rosette on #E6007A
    "DOT": """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 128 128">
  <circle cx="64" cy="64" r="64" fill="#E6007A"/>
  <ellipse cx="64" cy="30" rx="13" ry="8.5" fill="#FFFFFF"/>
  <ellipse cx="64" cy="98" rx="13" ry="8.5" fill="#FFFFFF"/>
  <ellipse cx="34.5" cy="47" rx="13" ry="8.5" transform="rotate(-60 34.5 47)" fill="#FFFFFF"/>
  <ellipse cx="93.5" cy="81" rx="13" ry="8.5" transform="rotate(-60 93.5 81)" fill="#FFFFFF"/>
  <ellipse cx="93.5" cy="47" rx="13" ry="8.5" transform="rotate(60 93.5 47)" fill="#FFFFFF"/>
  <ellipse cx="34.5" cy="81" rx="13" ry="8.5" transform="rotate(60 34.5 81)" fill="#FFFFFF"/>
</svg>""",
}

# =============================================================================
# Embedded Precious Metal & Coin SVG Icons (3D Bullion Ingots & Gold Coin)
# =============================================================================
METAL_SVGS: dict[str, str] = {
    # 3D Stacked 24K Gold Bullion Bars with sparkle glint
    "GOLD_INGOT": """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 128 128">
  <defs>
    <linearGradient id="gbg" x1="0" y1="0" x2="1" y2="1">
      <stop offset="0%" stop-color="#3B2608"/>
      <stop offset="100%" stop-color="#784E10"/>
    </linearGradient>
    <linearGradient id="gtop" x1="0" y1="0" x2="1" y2="1">
      <stop offset="0%" stop-color="#FFF5B8"/>
      <stop offset="55%" stop-color="#F7C948"/>
      <stop offset="100%" stop-color="#D49415"/>
    </linearGradient>
    <linearGradient id="gfront" x1="0" y1="0" x2="0" y2="1">
      <stop offset="0%" stop-color="#E5A823"/>
      <stop offset="100%" stop-color="#9A6408"/>
    </linearGradient>
  </defs>
  <circle cx="64" cy="64" r="64" fill="url(#gbg)"/>
  <!-- Bottom-left gold bar -->
  <polygon fill="url(#gtop)" points="23,77 31,64 56,64 62,77"/>
  <polygon fill="url(#gfront)" points="20,90 23,77 62,77 64,90"/>
  <polygon fill="#FFF8D2" fill-opacity="0.72" points="31,66 40,66 34,76 26,76"/>
  <!-- Bottom-right gold bar -->
  <polygon fill="url(#gtop)" points="66,77 72,64 97,64 105,77"/>
  <polygon fill="url(#gfront)" points="64,90 66,77 105,77 108,90"/>
  <polygon fill="#FFF8D2" fill-opacity="0.72" points="72,66 81,66 76,76 68,76"/>
  <!-- Top centered gold bar -->
  <polygon fill="url(#gtop)" points="42,57 50,43 78,43 86,57"/>
  <polygon fill="url(#gfront)" points="39,71 42,57 86,57 89,71"/>
  <polygon fill="#FFFBE0" fill-opacity="0.80" points="51,45 61,45 55,55 46,55"/>
  <!-- Subtle crisp sparkle glint -->
  <polygon fill="#FFFBEB" points="94,25 97,32 104,35 97,38 94,45 91,38 84,35 91,32"/>
</svg>""",

    # 3D Stacked 999.9 Fine Silver Bullion Bars with platinum glint
    "SILVER_INGOT": """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 128 128">
  <defs>
    <linearGradient id="sbg" x1="0" y1="0" x2="1" y2="1">
      <stop offset="0%" stop-color="#1E293B"/>
      <stop offset="100%" stop-color="#475569"/>
    </linearGradient>
    <linearGradient id="stop" x1="0" y1="0" x2="1" y2="1">
      <stop offset="0%" stop-color="#FFFFFF"/>
      <stop offset="55%" stop-color="#CBD5E1"/>
      <stop offset="100%" stop-color="#94A3B8"/>
    </linearGradient>
    <linearGradient id="sfront" x1="0" y1="0" x2="0" y2="1">
      <stop offset="0%" stop-color="#94A3B8"/>
      <stop offset="100%" stop-color="#475569"/>
    </linearGradient>
  </defs>
  <circle cx="64" cy="64" r="64" fill="url(#sbg)"/>
  <!-- Bottom-left silver bar -->
  <polygon fill="url(#stop)" points="23,77 31,64 56,64 62,77"/>
  <polygon fill="url(#sfront)" points="20,90 23,77 62,77 64,90"/>
  <polygon fill="#FFFFFF" fill-opacity="0.82" points="31,66 40,66 34,76 26,76"/>
  <!-- Bottom-right silver bar -->
  <polygon fill="url(#stop)" points="66,77 72,64 97,64 105,77"/>
  <polygon fill="url(#sfront)" points="64,90 66,77 105,77 108,90"/>
  <polygon fill="#FFFFFF" fill-opacity="0.82" points="72,66 81,66 76,76 68,76"/>
  <!-- Top centered silver bar -->
  <polygon fill="url(#stop)" points="42,57 50,43 78,43 86,57"/>
  <polygon fill="url(#sfront)" points="39,71 42,57 86,57 89,71"/>
  <polygon fill="#FFFFFF" fill-opacity="0.88" points="51,45 61,45 55,55 46,55"/>
  <!-- Platinum sparkle glint -->
  <polygon fill="#F8FAFC" points="94,25 97,32 104,35 97,38 94,45 91,38 84,35 91,32"/>
</svg>""",

    # Embossed Golden Coin Medallion with relief rings & starburst crest
    "GOLD_COIN": """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 128 128">
  <defs>
    <linearGradient id="cbg" x1="0" y1="0" x2="1" y2="1">
      <stop offset="0%" stop-color="#3B2506"/>
      <stop offset="100%" stop-color="#7C5111"/>
    </linearGradient>
    <linearGradient id="ccoin" x1="0" y1="0" x2="1" y2="1">
      <stop offset="0%" stop-color="#FFF3B0"/>
      <stop offset="50%" stop-color="#F5B82E"/>
      <stop offset="100%" stop-color="#B87A0B"/>
    </linearGradient>
  </defs>
  <circle cx="64" cy="64" r="64" fill="url(#cbg)"/>
  <circle cx="66" cy="68" r="41" fill="#6E4406"/>
  <circle cx="64" cy="64" r="41" fill="url(#ccoin)"/>
  <circle cx="64" cy="64" r="33" fill="none" stroke="#FFF7CC" stroke-width="2.6"/>
  <circle cx="64" cy="64" r="26" fill="none" stroke="#8F5C07" stroke-width="2.2"/>
  <polygon fill="#7C4E06" points="64,43 69,57 83,64 69,71 64,85 59,71 45,64 59,57"/>
  <polygon fill="#FFF9DB" fill-opacity="0.72" points="64,48 67,58 76,64 67,70 64,79 61,70 52,64 61,58"/>
  <polygon fill="#FFFBEB" points="98,24 100,30 106,32 100,34 98,40 96,34 90,32 96,30"/>
</svg>""",
}


# =============================================================================
# Pure-Python SVG Path Parser & 4x Supersampled Rasterizer
# =============================================================================
_PATH_TOKEN_RE = re.compile(r"[MmLlHhVvCcSsQqTtZz]|[-+]?(?:\d*\.\d+|\d+)(?:[eE][-+]?\d+)?")


def _parse_hex_color(val: str, opacity: float = 1.0) -> tuple[int, int, int, int] | None:
    s = str(val or "").strip()
    if not s or s.lower() == "none":
        return None
    if s.startswith("#"):
        h = s[1:]
        if len(h) == 3:
            h = "".join(c * 2 for c in h)
        if len(h) == 6:
            return (int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16), int(max(0, min(255, round(opacity * 255)))))
    return None


def _sample_cubic(p0, p1, p2, p3, steps: int = 16) -> list[tuple[float, float]]:
    pts = []
    for i in range(1, steps + 1):
        t = i / steps
        mt = 1.0 - t
        x = (mt**3) * p0[0] + 3 * (mt**2) * t * p1[0] + 3 * mt * (t**2) * p2[0] + (t**3) * p3[0]
        y = (mt**3) * p0[1] + 3 * (mt**2) * t * p1[1] + 3 * mt * (t**2) * p2[1] + (t**3) * p3[1]
        pts.append((x, y))
    return pts


def _sample_quad(p0, p1, p2, steps: int = 12) -> list[tuple[float, float]]:
    pts = []
    for i in range(1, steps + 1):
        t = i / steps
        mt = 1.0 - t
        x = (mt**2) * p0[0] + 2 * mt * t * p1[0] + (t**2) * p2[0]
        y = (mt**2) * p0[1] + 2 * mt * t * p1[1] + (t**2) * p2[1]
        pts.append((x, y))
    return pts


def _parse_svg_path_subpaths(d_attr: str) -> list[tuple[list[tuple[float, float]], bool]]:
    """Parse SVG `<path d='...'>` into `[(points, is_closed), ...]`."""
    tokens = _PATH_TOKEN_RE.findall(d_attr or "")
    subpaths: list[tuple[list[tuple[float, float]], bool]] = []
    cur_pts: list[tuple[float, float]] = []
    cx, cy = 0.0, 0.0
    sx, sy = 0.0, 0.0
    last_ctrl = None
    last_cmd = ""
    i = 0
    cmd = ""

    def _num() -> float:
        nonlocal i
        v = float(tokens[i])
        i += 1
        return v

    while i < len(tokens):
        if tokens[i].isalpha():
            cmd = tokens[i]
            i += 1
        elif not cmd:
            break

        if cmd in ("M", "m"):
            if cur_pts:
                subpaths.append((cur_pts, False))
                cur_pts = []
            x, y = _num(), _num()
            if cmd == "m":
                x += cx
                y += cy
            cx, cy = x, y
            sx, sy = x, y
            cur_pts.append((cx, cy))
            last_ctrl = None
            last_cmd = cmd
            cmd = "L" if cmd == "M" else "l"
        elif cmd in ("L", "l"):
            x, y = _num(), _num()
            if cmd == "l":
                x += cx
                y += cy
            cx, cy = x, y
            cur_pts.append((cx, cy))
            last_ctrl = None
            last_cmd = cmd
        elif cmd in ("H", "h"):
            x = _num()
            cx = (cx + x) if cmd == "h" else x
            cur_pts.append((cx, cy))
            last_ctrl = None
            last_cmd = cmd
        elif cmd in ("V", "v"):
            y = _num()
            cy = (cy + y) if cmd == "v" else y
            cur_pts.append((cx, cy))
            last_ctrl = None
            last_cmd = cmd
        elif cmd in ("C", "c"):
            x1, y1, x2, y2, x, y = _num(), _num(), _num(), _num(), _num(), _num()
            if cmd == "c":
                x1 += cx; y1 += cy
                x2 += cx; y2 += cy
                x += cx; y += cy
            cur_pts.extend(_sample_cubic((cx, cy), (x1, y1), (x2, y2), (x, y)))
            last_ctrl = (x2, y2)
            cx, cy = x, y
            last_cmd = cmd
        elif cmd in ("S", "s"):
            if last_cmd in ("C", "c", "S", "s") and last_ctrl is not None:
                x1, y1 = 2 * cx - last_ctrl[0], 2 * cy - last_ctrl[1]
            else:
                x1, y1 = cx, cy
            x2, y2, x, y = _num(), _num(), _num(), _num()
            if cmd == "s":
                x2 += cx; y2 += cy
                x += cx; y += cy
            cur_pts.extend(_sample_cubic((cx, cy), (x1, y1), (x2, y2), (x, y)))
            last_ctrl = (x2, y2)
            cx, cy = x, y
            last_cmd = cmd
        elif cmd in ("Q", "q"):
            x1, y1, x, y = _num(), _num(), _num(), _num()
            if cmd == "q":
                x1 += cx; y1 += cy
                x += cx; y += cy
            cur_pts.extend(_sample_quad((cx, cy), (x1, y1), (x, y)))
            last_ctrl = (x1, y1)
            cx, cy = x, y
            last_cmd = cmd
        elif cmd in ("T", "t"):
            if last_cmd in ("Q", "q", "T", "t") and last_ctrl is not None:
                x1, y1 = 2 * cx - last_ctrl[0], 2 * cy - last_ctrl[1]
            else:
                x1, y1 = cx, cy
            x, y = _num(), _num()
            if cmd == "t":
                x += cx; y += cy
            cur_pts.extend(_sample_quad((cx, cy), (x1, y1), (x, y)))
            last_ctrl = (x1, y1)
            cx, cy = x, y
            last_cmd = cmd
        elif cmd in ("Z", "z"):
            if cur_pts:
                subpaths.append((cur_pts, True))
                cur_pts = []
            cx, cy = sx, sy
            last_ctrl = None
            last_cmd = cmd
            cmd = ""
        else:
            break

    if cur_pts:
        subpaths.append((cur_pts, False))
    return subpaths


def _rotate_points(pts: list[tuple[float, float]], deg: float, rcx: float, rcy: float) -> list[tuple[float, float]]:
    rad = math.radians(deg)
    ca, sa = math.cos(rad), math.sin(rad)
    out = []
    for x, y in pts:
        dx, dy = x - rcx, y - rcy
        out.append((rcx + dx * ca - dy * sa, rcy + dx * sa + dy * ca))
    return out


def _apply_transform(pts: list[tuple[float, float]], transform: str) -> list[tuple[float, float]]:
    if not transform:
        return pts
    m = re.search(r"rotate\(\s*([-+]?\d*\.?\d+)(?:[\s,]+([-+]?\d*\.?\d+)[\s,]+([-+]?\d*\.?\d+))?\s*\)", transform)
    if m:
        deg = float(m.group(1))
        rcx = float(m.group(2)) if m.group(2) is not None else 0.0
        rcy = float(m.group(3)) if m.group(3) is not None else 0.0
        pts = _rotate_points(pts, deg, rcx, rcy)
    return pts


def _build_gradient_image(size: int, stops: list[tuple[float, tuple[int, int, int, int]]], x1: float, y1: float, x2: float, y2: float) -> Image.Image:
    gw = 64
    small = Image.new("RGBA", (gw, gw))
    px = small.load()
    dx, dy = x2 - x1, y2 - y1
    denom = max(1e-6, dx * dx + dy * dy)
    for y in range(gw):
        ny = y / (gw - 1)
        for x in range(gw):
            nx = x / (gw - 1)
            t = max(0.0, min(1.0, ((nx - x1) * dx + (ny - y1) * dy) / denom))
            c = stops[-1][1]
            for j in range(len(stops) - 1):
                t0, c0 = stops[j]
                t1, c1 = stops[j + 1]
                if t0 <= t <= t1:
                    f = (t - t0) / max(1e-6, t1 - t0)
                    c = tuple(int(c0[k] + (c1[k] - c0[k]) * f) for k in range(4))
                    break
            px[x, y] = c
    return small.resize((size, size), Image.Resampling.BICUBIC)


def render_svg_to_rgba(svg_xml: str, size: int = 160) -> Image.Image:
    """Rasterize an SVG string into a crisp 4x-supersampled RGBA Pillow Image."""
    root = ET.fromstring(svg_xml.strip())
    vb = (root.attrib.get("viewBox") or "0 0 128 128").split()
    vb_w = float(vb[2]) if len(vb) >= 4 else 128.0
    vb_h = float(vb[3]) if len(vb) >= 4 else 128.0

    ss = 4
    S = size * ss
    sx = S / max(1.0, vb_w)
    sy = S / max(1.0, vb_h)

    # Parse any <linearGradient> definitions
    gradients: dict[str, Image.Image] = {}
    for elem in root.iter():
        tag = elem.tag.split("}")[-1]
        if tag == "linearGradient" and elem.attrib.get("id"):
            gid = elem.attrib["id"]
            gx1 = float(elem.attrib.get("x1", "0").rstrip("%"))
            gy1 = float(elem.attrib.get("y1", "0").rstrip("%"))
            gx2 = float(elem.attrib.get("x2", "1").rstrip("%"))
            gy2 = float(elem.attrib.get("y2", "0").rstrip("%"))
            if gx1 > 1 or gy1 > 1 or gx2 > 1 or gy2 > 1:
                gx1 /= 100.0; gy1 /= 100.0; gx2 /= 100.0; gy2 /= 100.0
            stops = []
            for st in elem:
                if st.tag.split("}")[-1] == "stop":
                    off_s = st.attrib.get("offset", "0").strip()
                    off = float(off_s[:-1]) / 100.0 if off_s.endswith("%") else float(off_s)
                    col = _parse_hex_color(st.attrib.get("stop-color", "#FFFFFF")) or (255, 255, 255, 255)
                    stops.append((off, col))
            if stops:
                stops.sort(key=lambda item: item[0])
                gradients[gid] = _build_gradient_image(S, stops, gx1, gy1, gx2, gy2)

    canvas = Image.new("RGBA", (S, S), (0, 0, 0, 0))

    def _paint_mask(mask: Image.Image, fill_attr: str, fill_op: float):
        if not fill_attr or fill_attr.lower() == "none":
            return
        gm = re.match(r"url\(#([^)]+)\)", fill_attr.strip())
        if gm and gm.group(1) in gradients:
            grad_im = gradients[gm.group(1)].copy()
            if fill_op < 1.0:
                a = grad_im.getchannel("A").point(lambda v: int(v * fill_op))
                grad_im.putalpha(a)
            layer = Image.new("RGBA", (S, S), (0, 0, 0, 0))
            layer.paste(grad_im, (0, 0), mask)
            canvas.alpha_composite(layer)
            return
        col = _parse_hex_color(fill_attr, fill_op)
        if col is not None:
            layer = Image.new("RGBA", (S, S), (0, 0, 0, 0))
            layer.paste(Image.new("RGBA", (S, S), col), (0, 0), mask)
            canvas.alpha_composite(layer)

    def _scale(pts: list[tuple[float, float]]) -> list[tuple[float, float]]:
        return [(x * sx, y * sy) for x, y in pts]

    for elem in root.iter():
        tag = elem.tag.split("}")[-1]
        if tag in ("svg", "defs", "linearGradient", "stop", "g"):
            continue

        fill_attr = elem.attrib.get("fill", "#000000")
        fill_op = float(elem.attrib.get("fill-opacity", "1"))
        stroke_attr = elem.attrib.get("stroke", "none")
        stroke_op = float(elem.attrib.get("stroke-opacity", "1"))
        stroke_w = max(1, int(round(float(elem.attrib.get("stroke-width", "1")) * sx)))
        stroke_col = _parse_hex_color(stroke_attr, stroke_op)
        transform = elem.attrib.get("transform", "")

        if tag == "circle":
            cx_v = float(elem.attrib.get("cx", 0)) * sx
            cy_v = float(elem.attrib.get("cy", 0)) * sy
            r_v = float(elem.attrib.get("r", 0)) * sx
            box = [cx_v - r_v, cy_v - r_v, cx_v + r_v, cy_v + r_v]
            if fill_attr.lower() != "none":
                m = Image.new("L", (S, S), 0)
                ImageDraw.Draw(m).ellipse(box, fill=255)
                _paint_mask(m, fill_attr, fill_op)
            if stroke_col:
                layer = Image.new("RGBA", (S, S), (0, 0, 0, 0))
                ImageDraw.Draw(layer).ellipse(box, outline=stroke_col, width=stroke_w)
                canvas.alpha_composite(layer)

        elif tag == "ellipse":
            ecx = float(elem.attrib.get("cx", 0))
            ecy = float(elem.attrib.get("cy", 0))
            rx = float(elem.attrib.get("rx", 0))
            ry = float(elem.attrib.get("ry", 0))
            pts = [
                (ecx + rx * math.cos(2 * math.pi * k / 36), ecy + ry * math.sin(2 * math.pi * k / 36))
                for k in range(36)
            ]
            pts = _scale(_apply_transform(pts, transform))
            if fill_attr.lower() != "none":
                m = Image.new("L", (S, S), 0)
                ImageDraw.Draw(m).polygon(pts, fill=255)
                _paint_mask(m, fill_attr, fill_op)

        elif tag == "rect":
            rx0 = float(elem.attrib.get("x", 0)) * sx
            ry0 = float(elem.attrib.get("y", 0)) * sy
            rw = float(elem.attrib.get("width", 0)) * sx
            rh = float(elem.attrib.get("height", 0)) * sy
            rad = float(elem.attrib.get("rx", 0)) * sx
            if fill_attr.lower() != "none":
                m = Image.new("L", (S, S), 0)
                ImageDraw.Draw(m).rounded_rectangle([rx0, ry0, rx0 + rw, ry0 + rh], radius=rad, fill=255)
                _paint_mask(m, fill_attr, fill_op)

        elif tag == "line":
            if stroke_col:
                x1_v = float(elem.attrib.get("x1", 0)) * sx
                y1_v = float(elem.attrib.get("y1", 0)) * sy
                x2_v = float(elem.attrib.get("x2", 0)) * sx
                y2_v = float(elem.attrib.get("y2", 0)) * sy
                layer = Image.new("RGBA", (S, S), (0, 0, 0, 0))
                ld = ImageDraw.Draw(layer)
                ld.line([(x1_v, y1_v), (x2_v, y2_v)], fill=stroke_col, width=stroke_w)
                if elem.attrib.get("stroke-linecap") == "round":
                    hr = stroke_w / 2.0
                    ld.ellipse([x1_v - hr, y1_v - hr, x1_v + hr, y1_v + hr], fill=stroke_col)
                    ld.ellipse([x2_v - hr, y2_v - hr, x2_v + hr, y2_v + hr], fill=stroke_col)
                canvas.alpha_composite(layer)

        elif tag == "polygon":
            nums = [float(n) for n in re.findall(r"[-+]?(?:\d*\.\d+|\d+)", elem.attrib.get("points", ""))]
            pts = [(nums[j], nums[j + 1]) for j in range(0, len(nums) - 1, 2)]
            pts = _scale(_apply_transform(pts, transform))
            if len(pts) >= 3:
                if fill_attr.lower() != "none":
                    m = Image.new("L", (S, S), 0)
                    ImageDraw.Draw(m).polygon(pts, fill=255)
                    _paint_mask(m, fill_attr, fill_op)
                if stroke_col:
                    layer = Image.new("RGBA", (S, S), (0, 0, 0, 0))
                    ImageDraw.Draw(layer).line(pts + [pts[0]], fill=stroke_col, width=stroke_w, joint="curve")
                    canvas.alpha_composite(layer)

        elif tag == "path":
            subpaths = _parse_svg_path_subpaths(elem.attrib.get("d", ""))
            if fill_attr.lower() != "none" and subpaths:
                use_evenodd = elem.attrib.get("fill-rule", "nonzero").lower() == "evenodd"
                combined_mask = Image.new("L", (S, S), 0)
                for sp_pts, _closed in subpaths:
                    s_pts = _scale(_apply_transform(sp_pts, transform))
                    if len(s_pts) < 3:
                        continue
                    sub_m = Image.new("L", (S, S), 0)
                    ImageDraw.Draw(sub_m).polygon(s_pts, fill=255)
                    if use_evenodd:
                        combined_mask = ImageChops.difference(combined_mask, sub_m)
                    else:
                        combined_mask = ImageChops.lighter(combined_mask, sub_m)
                _paint_mask(combined_mask, fill_attr, fill_op)
            if stroke_col and subpaths:
                layer = Image.new("RGBA", (S, S), (0, 0, 0, 0))
                ld = ImageDraw.Draw(layer)
                for sp_pts, is_closed in subpaths:
                    s_pts = _scale(_apply_transform(sp_pts, transform))
                    if len(s_pts) < 2:
                        continue
                    draw_pts = (s_pts + [s_pts[0]]) if is_closed else s_pts
                    ld.line(draw_pts, fill=stroke_col, width=stroke_w, joint="curve")
                canvas.alpha_composite(layer)

    return canvas.resize((size, size), Image.Resampling.LANCZOS)


@functools.lru_cache(maxsize=64)
def get_crypto_icon_rgba(code: str, size: int = 160) -> Image.Image | None:
    """Return cached RGBA Pillow image of the official SVG vector icon for `code`."""
    svg = CRYPTO_SVGS.get(str(code or "").upper())
    if not svg:
        return None
    return render_svg_to_rgba(svg, size=size)


@functools.lru_cache(maxsize=16)
def get_metal_icon_rgba(code: str, size: int = 160) -> Image.Image | None:
    """Return cached RGBA Pillow image of the 3D SVG ingot/coin badge for a metal asset."""
    c = str(code or "").upper()
    if c == "SILVER":
        key = "SILVER_INGOT"
    elif c.startswith("COIN_"):
        key = "GOLD_COIN"
    else:
        key = "GOLD_INGOT"
    svg = METAL_SVGS.get(key)
    if not svg:
        return None
    return render_svg_to_rgba(svg, size=size)
