"""High-resolution frosted-glass live market rate card image generator.

Renders crisp 1200x800 PNG cards for fiat currencies, gold, coins, silver,
and crypto assets — featuring:
- Full-bleed blurred ambient flag / metallic / crypto backdrop
- Floating frosted-white card with soft drop shadow & inner rim
- Circular asset emblem + top-right silk-lit waving flag / metallic bullion / coin / token card
- Giant tabular price + unit + green/red 24h % pill + 24H HIGH / 24H LOW stats
- 44-bar intraday candlestick chart with dashed gridlines & glowing live pulse dot
- Footer with date, minimal Death-Note `L` monogram + `@TheLLawlietBot`, and IRST clock
"""
from __future__ import annotations

import hashlib
import io
import logging
import math
import os
import random

from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageFont

from config import DATA_DIR
from infra import HTTP
from timeutil import iran_now

log = logging.getLogger("L-bot")

BOT_BRAND_HANDLE = "@TheLLawlietBot"
CARD_W = 1200
CARD_H = 800

_REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_FONT_BOLD = os.path.join(_REPO_ROOT, "assets", "fonts", "Latin-Bold.ttf")
_FONT_REG = os.path.join(_REPO_ROOT, "assets", "fonts", "Latin-Regular.ttf")
_FLAG_CACHE_DIR = os.path.join(DATA_DIR, "flag_cache")
os.makedirs(_FLAG_CACHE_DIR, exist_ok=True)

_EN_MONTHS_SHORT = (
    "", "JAN", "FEB", "MAR", "APR", "MAY", "JUN",
    "JUL", "AUG", "SEP", "OCT", "NOV", "DEC",
)

# Currency ISO -> ISO 3166-1 alpha-2 country code for crisp flags
CURRENCY_TO_CC: dict[str, str] = {
    "USD": "us", "EUR": "eu", "GBP": "gb", "CNY": "cn", "AED": "ae",
    "TRY": "tr", "JPY": "jp", "CAD": "ca", "AUD": "au", "CHF": "ch",
    "SAR": "sa", "KWD": "kw", "QAR": "qa", "OMR": "om", "BHD": "bh",
    "IQD": "iq", "AFN": "af", "RUB": "ru", "INR": "in", "KRW": "kr",
    "SEK": "se", "NOK": "no", "DKK": "dk", "PLN": "pl", "AZN": "az",
    "AMD": "am", "GEL": "ge", "PKR": "pk", "THB": "th", "MYR": "my",
    "SGD": "sg", "HKD": "hk", "TWD": "tw", "NZD": "nz", "EGP": "eg",
    "BRL": "br", "MXN": "mx", "ZAR": "za", "UAH": "ua", "TJS": "tj",
    "UZS": "uz", "KZT": "kz", "SYP": "sy", "JOD": "jo", "IRT": "ir",
}

# Crypto brand palettes: (primary_rgb, dark_rgb, accent_rgb, glyph)
CRYPTO_THEMES: dict[str, tuple[tuple[int, int, int], tuple[int, int, int], tuple[int, int, int], str]] = {
    "USDT": ((38, 161, 123), (12, 58, 46), (110, 231, 183), "T"),
    "BTC":  ((247, 147, 26), (78, 38, 8), (254, 215, 170), "B"),
    "ETH":  ((98, 126, 234), (24, 32, 74), (199, 210, 254), "E"),
    "TON":  ((0, 152, 234), (8, 44, 78), (186, 230, 253), "TON"),
    "SOL":  ((153, 69, 255), (20, 22, 58), (20, 241, 149), "SOL"),
    "BNB":  ((243, 186, 47), (72, 52, 10), (254, 240, 138), "BNB"),
    "XRP":  ((35, 134, 216), (15, 23, 42), (147, 197, 253), "XRP"),
    "DOGE": ((194, 166, 51), (62, 50, 14), (253, 230, 138), "D"),
    "TRX":  ((239, 68, 68), (69, 10, 10), (252, 165, 165), "TRX"),
    "LTC":  ((148, 163, 184), (30, 41, 59), (226, 232, 240), "L"),
    "ADA":  ((0, 51, 173), (12, 24, 64), (147, 197, 253), "ADA"),
    "AVAX": ((232, 65, 66), (72, 14, 18), (254, 202, 202), "AVAX"),
    "NOT":  ((24, 24, 27), (9, 9, 11), (228, 228, 231), "NOT"),
    "SHIB": ((234, 88, 12), (67, 20, 7), (253, 186, 116), "SHIB"),
    "DOT":  ((230, 0, 122), (76, 5, 45), (251, 207, 232), "DOT"),
}

# Fallback tricolor/palette bands for offline flag rendering
_FALLBACK_FLAG_COLORS: dict[str, tuple[tuple[int, int, int], ...]] = {
    "us": ((178, 34, 52), (255, 255, 255), (60, 59, 110)),
    "eu": ((0, 51, 153), (255, 204, 0), (0, 51, 153)),
    "gb": ((1, 33, 105), (255, 255, 255), (200, 16, 46)),
    "cn": ((222, 41, 16), (255, 222, 0), (190, 28, 12)),
    "ae": ((0, 115, 47), (255, 255, 255), (20, 20, 20)),
    "tr": ((227, 10, 23), (255, 255, 255), (200, 8, 20)),
    "jp": ((255, 255, 255), (188, 0, 45), (255, 255, 255)),
    "ir": ((35, 159, 64), (255, 255, 255), (218, 0, 0)),
}


def _load_font(size: int, bold: bool = False) -> ImageFont.FreeTypeFont:
    candidates = (
        [
            _FONT_BOLD,
            "/usr/share/fonts/truetype/lato/Lato-Bold.ttf",
            "/usr/share/fonts/truetype/noto/NotoSans-Bold.ttf",
            "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        ]
        if bold
        else [
            _FONT_REG,
            "/usr/share/fonts/truetype/lato/Lato-Regular.ttf",
            "/usr/share/fonts/truetype/noto/NotoSans-Regular.ttf",
            "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        ]
    )
    for path in candidates:
        if path and os.path.isfile(path):
            try:
                return ImageFont.truetype(path, size=size)
            except Exception:
                continue
    return ImageFont.load_default()


def _load_gothic_or_serif_font(size: int) -> ImageFont.FreeTypeFont:
    for path in (
        "/usr/share/fonts/truetype/dejavu/DejaVuSerif-Bold.ttf",
        _FONT_BOLD,
    ):
        if os.path.isfile(path):
            try:
                return ImageFont.truetype(path, size=size)
            except Exception:
                continue
    return ImageFont.load_default()


def _format_num(val: float) -> str:
    if val >= 100:
        return f"{round(val):,}"
    if val >= 1:
        return f"{val:,.2f}".rstrip("0").rstrip(".")
    return f"{val:,.4f}".rstrip("0").rstrip(".")


def _cover_crop(img: Image.Image, target_w: int, target_h: int) -> Image.Image:
    src_w, src_h = img.size
    scale = max(target_w / max(1, src_w), target_h / max(1, src_h))
    nw, nh = max(1, int(round(src_w * scale))), max(1, int(round(src_h * scale)))
    resized = img.resize((nw, nh), Image.Resampling.LANCZOS)
    left = (nw - target_w) // 2
    top = (nh - target_h) // 2
    return resized.crop((left, top, left + target_w, top + target_h))


def _make_linear_gradient(
    w: int,
    h: int,
    c1: tuple[int, int, int],
    c2: tuple[int, int, int],
    diagonal: bool = True,
) -> Image.Image:
    """Fast smooth RGB linear gradient via small interpolation + bicubic upscale."""
    gw, gh = 96, 64
    small = Image.new("RGB", (gw, gh))
    px = small.load()
    for y in range(gh):
        fy = y / max(1, gh - 1)
        for x in range(gw):
            fx = x / max(1, gw - 1)
            t = (0.62 * fx + 0.38 * fy) if diagonal else fy
            px[x, y] = (
                int(c1[0] + (c2[0] - c1[0]) * t),
                int(c1[1] + (c2[1] - c1[1]) * t),
                int(c1[2] + (c2[2] - c1[2]) * t),
            )
    return small.resize((w, h), Image.Resampling.BICUBIC)


def _fetch_flag_image(cc: str) -> Image.Image | None:
    """Load crisp 640px country flag PNG from local cache or flagcdn.com."""
    cc_clean = str(cc or "").strip().lower()
    if not cc_clean or len(cc_clean) != 2:
        return None
    cache_path = os.path.join(_FLAG_CACHE_DIR, f"{cc_clean}.png")
    if os.path.isfile(cache_path) and os.path.getsize(cache_path) > 300:
        try:
            with Image.open(cache_path) as im:
                return im.convert("RGB")
        except Exception:
            pass
    try:
        r = HTTP.get(
            f"https://flagcdn.com/w640/{cc_clean}.png",
            headers={"User-Agent": "L-Bot/1.0"},
            timeout=6,
        )
        if r.status_code == 200 and len(r.content) > 300:
            with open(cache_path, "wb") as fh:
                fh.write(r.content)
            with Image.open(io.BytesIO(r.content)) as im:
                return im.convert("RGB")
    except Exception:
        log.debug("Flag fetch failed for %s; using vector fallback", cc_clean)
    return None


def _build_fallback_flag(cc: str, w: int = 640, h: int = 400) -> Image.Image:
    colors = _FALLBACK_FLAG_COLORS.get(cc, ((30, 64, 175), (248, 250, 252), (185, 28, 28)))
    im = Image.new("RGB", (w, h), colors[0])
    d = ImageDraw.Draw(im)
    band_h = h // len(colors)
    for i, c in enumerate(colors):
        d.rectangle([0, i * band_h, w, (i + 1) * band_h if i < len(colors) - 1 else h], fill=c)
    return im


def _apply_silk_wave_lighting(flag_img: Image.Image) -> Image.Image:
    """Overlay subtle vertical sinusoidal fabric lighting onto a flag for a realistic waving look."""
    w, h = flag_img.size
    base = flag_img.convert("RGBA")
    shade = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    px = shade.load()
    for x in range(w):
        nx = x / max(1, w)
        wave = math.sin(nx * math.pi * 3.1 - 0.5) * 0.55 + math.sin(nx * math.pi * 6.2) * 0.15
        if wave >= 0:
            alpha = int(min(44, wave * 54))
            col = (255, 255, 255, alpha)
        else:
            alpha = int(min(52, abs(wave) * 66))
            col = (10, 15, 30, alpha)
        for y in range(h):
            px[x, y] = col
    return Image.alpha_composite(base, shade).convert("RGB")


def _build_metal_artwork(code: str, w: int = 640, h: int = 400) -> tuple[Image.Image, Image.Image]:
    """Generate luxury metallic Gold Bullion, Gold Coin, or Silver Ingot hero + badge artwork."""
    is_silver = code == "SILVER"
    is_coin = code.startswith("COIN_")

    if is_silver:
        bg_c1, bg_c2 = (30, 41, 59), (100, 116, 139)
        hi, mid, lo = (248, 250, 252), (186, 198, 212), (92, 106, 124)
        top_lbl, sub_lbl, badge_txt = "FINE SILVER", "999.9  Ag", "Ag"
    else:
        bg_c1, bg_c2 = (38, 26, 8), (133, 94, 24)
        hi, mid, lo = (255, 243, 184), (218, 165, 32), (138, 94, 14)
        if code == "GOLD_18":
            top_lbl, sub_lbl, badge_txt = "18K GOLD", "750  PURE", "18K"
        elif code == "GOLD_24":
            top_lbl, sub_lbl, badge_txt = "24K GOLD", "999.9  FINE", "24K"
        elif code == "GOLD_MESGHAL":
            top_lbl, sub_lbl, badge_txt = "GOLD MESGHAL", "4.608g  705", "Au"
        elif code == "GOLD_OUNCE":
            top_lbl, sub_lbl, badge_txt = "GOLD OUNCE", "XAU  999.9", "XAU"
        else:
            top_lbl, sub_lbl, badge_txt = "GOLD COIN", "EMAMI  900", "Au"

    hero = _make_linear_gradient(w, h, bg_c1, bg_c2, diagonal=True).convert("RGBA")
    d = ImageDraw.Draw(hero)

    # Diagonal soft glow
    glow = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    gd = ImageDraw.Draw(glow)
    gd.ellipse([w * 0.12, -h * 0.15, w * 0.88, h * 0.95], fill=(*hi, 48))
    glow = glow.filter(ImageFilter.GaussianBlur(42))
    hero = Image.alpha_composite(hero, glow)
    d = ImageDraw.Draw(hero)

    if is_coin:
        cx, cy = w // 2, h // 2
        r = int(min(w, h) * 0.39)
        # Outer coin shadow
        sh = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        ImageDraw.Draw(sh).ellipse([cx - r - 6, cy - r + 10, cx + r + 6, cy + r + 18], fill=(0, 0, 0, 125))
        hero = Image.alpha_composite(hero, sh.filter(ImageFilter.GaussianBlur(14)))
        d = ImageDraw.Draw(hero)
        # Coin body gradient clipped to circle
        coin_grad = _make_linear_gradient(r * 2, r * 2, hi, lo, diagonal=True).convert("RGBA")
        mask = Image.new("L", (r * 2, r * 2), 0)
        ImageDraw.Draw(mask).ellipse([0, 0, r * 2 - 1, r * 2 - 1], fill=255)
        hero.paste(coin_grad, (cx - r, cy - r), mask)
        d = ImageDraw.Draw(hero)
        # Concentric embossed rings
        d.ellipse([cx - r + 10, cy - r + 10, cx + r - 10, cy + r - 10], outline=(*hi, 200), width=4)
        d.ellipse([cx - r + 24, cy - r + 24, cx + r - 24, cy + r - 24], outline=(*lo, 170), width=3)
        f_big = _load_font(54, bold=True)
        f_sm = _load_font(24, bold=True)
        d.text((cx, cy - 18), "900", fill=(74, 48, 8, 235), font=f_big, anchor="mm")
        d.text((cx, cy + 36), top_lbl, fill=(74, 48, 8, 210), font=f_sm, anchor="mm")
    else:
        # Luxury beveled bullion ingot bar
        pad_x, pad_y = int(w * 0.14), int(h * 0.17)
        bw, bh = w - pad_x * 2, h - pad_y * 2
        sh = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        ImageDraw.Draw(sh).rounded_rectangle(
            [pad_x + 4, pad_y + 14, pad_x + bw + 4, pad_y + bh + 18],
            radius=34, fill=(0, 0, 0, 130),
        )
        hero = Image.alpha_composite(hero, sh.filter(ImageFilter.GaussianBlur(16)))
        bar = _make_linear_gradient(bw, bh, hi, lo, diagonal=True).convert("RGBA")
        # Specular diagonal reflection stripe
        spec = Image.new("RGBA", (bw, bh), (0, 0, 0, 0))
        ImageDraw.Draw(spec).polygon(
            [(int(bw * 0.18), 0), (int(bw * 0.42), 0), (int(bw * 0.16), bh), (0, bh)],
            fill=(255, 255, 255, 72),
        )
        bar = Image.alpha_composite(bar, spec.filter(ImageFilter.GaussianBlur(10)))
        bmask = Image.new("L", (bw, bh), 0)
        ImageDraw.Draw(bmask).rounded_rectangle([0, 0, bw - 1, bh - 1], radius=32, fill=255)
        hero.paste(bar, (pad_x, pad_y), bmask)
        d = ImageDraw.Draw(hero)
        d.rounded_rectangle([pad_x + 12, pad_y + 12, pad_x + bw - 12, pad_y + bh - 12], radius=24, outline=(*hi, 175), width=3)
        ink = (30, 41, 59, 230) if is_silver else (66, 42, 6, 230)
        d.text((w // 2, h // 2 - 24), top_lbl, fill=ink, font=_load_font(44, bold=True), anchor="mm")
        d.text((w // 2, h // 2 + 34), sub_lbl, fill=(*ink[:3], 185), font=_load_font(26, bold=True), anchor="mm")

    # Circular badge artwork (160x160): crisp 3D SVG gold ingot / silver ingot / coin emblem
    from services.crypto_icons import get_metal_icon_rgba

    metal_svg = get_metal_icon_rgba(code, size=160)
    if metal_svg is not None:
        badge = Image.new("RGBA", (160, 160), (*bg_c1, 255))
        badge.alpha_composite(metal_svg, (0, 0))
    else:
        badge = _make_linear_gradient(160, 160, hi, lo, diagonal=True).convert("RGBA")
        bd = ImageDraw.Draw(badge)
        ink_b = (24, 34, 48, 240) if is_silver else (66, 42, 6, 240)
        bd.text((80, 82), badge_txt, fill=ink_b, font=_load_font(54 if len(badge_txt) <= 2 else 42, bold=True), anchor="mm")
    return hero.convert("RGB"), badge.convert("RGB")


def _build_crypto_artwork(code: str, w: int = 640, h: int = 400) -> tuple[Image.Image, Image.Image]:
    """Generate sleek glossy crypto hero card & circular emblem using embedded official SVG icons."""
    from services.crypto_icons import get_crypto_icon_rgba

    c_pri, c_dark, c_acc, glyph = CRYPTO_THEMES.get(
        code, ((59, 130, 246), (15, 23, 42), (147, 197, 253), code[:3]),
    )
    hero = _make_linear_gradient(w, h, c_dark, c_pri, diagonal=True).convert("RGBA")
    glow = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    ImageDraw.Draw(glow).ellipse([w * 0.18, -h * 0.02, w * 0.86, h * 0.98], fill=(*c_acc, 88))
    hero = Image.alpha_composite(hero, glow.filter(ImageFilter.GaussianBlur(46)))

    icon_hero = get_crypto_icon_rgba(code, size=256)
    icon_badge = get_crypto_icon_rgba(code, size=160)

    if icon_hero is not None:
        ix = (w - icon_hero.width) // 2
        iy = (h - icon_hero.height) // 2
        # Soft drop shadow + crisp white ring around official SVG coin icon
        sh = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        ImageDraw.Draw(sh).ellipse(
            [ix - 4, iy + 8, ix + icon_hero.width + 4, iy + icon_hero.height + 16],
            fill=(0, 0, 0, 120),
        )
        hero = Image.alpha_composite(hero, sh.filter(ImageFilter.GaussianBlur(14)))
        hero.alpha_composite(icon_hero, (ix, iy))
        ImageDraw.Draw(hero).ellipse(
            [ix, iy, ix + icon_hero.width - 1, iy + icon_hero.height - 1],
            outline=(255, 255, 255, 130),
            width=4,
        )
    else:
        d = ImageDraw.Draw(hero)
        cx, cy = w // 2, h // 2
        r = int(min(w, h) * 0.34)
        d.ellipse([cx - r, cy - r, cx + r, cy + r], fill=(*c_pri, 235), outline=(255, 255, 255, 190), width=5)
        f_size = 96 if len(glyph) == 1 else (58 if len(glyph) <= 3 else 46)
        d.text((cx, cy + 2), glyph, fill=(255, 255, 255, 250), font=_load_font(f_size, bold=True), anchor="mm")

    if icon_badge is not None:
        badge_bg = Image.new("RGBA", (160, 160), (*c_dark, 255))
        badge_bg.alpha_composite(icon_badge, (0, 0))
        badge = badge_bg
    else:
        badge = _make_linear_gradient(160, 160, c_pri, c_dark, diagonal=True).convert("RGBA")
        bd = ImageDraw.Draw(badge)
        bf_size = 76 if len(glyph) == 1 else (44 if len(glyph) <= 3 else 36)
        bd.text((80, 82), glyph, fill=(255, 255, 255, 250), font=_load_font(bf_size, bold=True), anchor="mm")

    return hero.convert("RGB"), badge.convert("RGB")


def _resolve_asset_visuals(code: str, kind: str) -> tuple[Image.Image, Image.Image, Image.Image]:
    """Return `(backdrop_rgb, hero_rgb, badge_rgb)` for any asset."""
    if kind in ("fiat", "toman"):
        cc = CURRENCY_TO_CC.get(code, "us")
        flag = _fetch_flag_image(cc) or _build_fallback_flag(cc)
        backdrop = _cover_crop(flag, CARD_W, CARD_H)
        hero = _apply_silk_wave_lighting(_cover_crop(flag, 600, 368))
        badge = _cover_crop(flag, 160, 160)
        return backdrop, hero, badge

    if kind in ("metal", "metal_usd"):
        hero, badge = _build_metal_artwork(code, 640, 400)
        backdrop = _cover_crop(hero, CARD_W, CARD_H)
        return backdrop, hero, badge

    hero, badge = _build_crypto_artwork(code, 640, 400)
    backdrop = _cover_crop(hero, CARD_W, CARD_H)
    return backdrop, hero, badge


def _draw_minimal_L_logo(size: int = 38, color: tuple[int, int, int] = (15, 23, 42)) -> Image.Image:
    """Render an ultra-crisp, minimal Death-Note `L` character monogram at 4x supersampling.
    Combines an Old-English Gothic `L` silhouette inside a clean minimal monochrome emblem."""
    ss = 4
    S = size * ss
    im = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)

    # Minimal rounded-square obsidian badge with crisp white Gothic L inside
    pad = int(S * 0.04)
    rad = int(S * 0.24)
    d.rounded_rectangle([pad, pad, S - pad, S - pad], radius=rad, fill=(*color, 255))
    # Subtle silver inner rim
    d.rounded_rectangle(
        [pad + ss, pad + ss, S - pad - ss, S - pad - ss],
        radius=max(4, rad - ss),
        outline=(255, 255, 255, 42),
        width=ss,
    )

    white = (248, 250, 252, 255)
    # Bespoke Gothic Old-English "L" vector geometry (Death Note L Lawliet iconic monogram):
    # 1) Top calligraphic serif cap (angled Gothic finial)
    d.polygon([
        (int(S * 0.26), int(S * 0.23)),
        (int(S * 0.44), int(S * 0.16)),
        (int(S * 0.52), int(S * 0.21)),
        (int(S * 0.36), int(S * 0.29)),
    ], fill=white)
    # 2) Slender left hairline accent stem (classic blackletter double-stem feel)
    d.rectangle([int(S * 0.30), int(S * 0.27), int(S * 0.34), int(S * 0.72)], fill=(226, 232, 240, 220))
    # 3) Primary bold Gothic vertical pillar
    d.polygon([
        (int(S * 0.38), int(S * 0.23)),
        (int(S * 0.48), int(S * 0.20)),
        (int(S * 0.48), int(S * 0.76)),
        (int(S * 0.38), int(S * 0.78)),
    ], fill=white)
    # 4) Iconic small mid-stem diamond ornament
    mx, my, dr = int(S * 0.34), int(S * 0.49), int(S * 0.055)
    d.polygon([(mx, my - dr), (mx + dr, my), (mx, my + dr), (mx - dr, my)], fill=white)
    # 5) Sweeping calligraphic lower horizontal bar + upturned Gothic tail serif
    d.polygon([
        (int(S * 0.26), int(S * 0.76)),
        (int(S * 0.38), int(S * 0.71)),
        (int(S * 0.69), int(S * 0.74)),
        (int(S * 0.77), int(S * 0.65)),
        (int(S * 0.80), int(S * 0.70)),
        (int(S * 0.70), int(S * 0.82)),
        (int(S * 0.32), int(S * 0.81)),
    ], fill=white)

    return im.resize((size, size), Image.Resampling.LANCZOS)


def _draw_double_chevron(
    draw_canvas: Image.Image,
    cx: int,
    cy: int,
    up: bool,
    color: tuple[int, int, int],
):
    """Render a crisp 4x supersampled double-chevron arrow inside the 24h badge."""
    ss = 4
    w, h = 22 * ss, 24 * ss
    im = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    lw = max(3, int(2.6 * ss))
    for offset_y in (-4 * ss, 4 * ss):
        my = h // 2 + offset_y
        if up:
            pts = [(4 * ss, my + 4 * ss), (w // 2, my - 4 * ss), (w - 4 * ss, my + 4 * ss)]
        else:
            pts = [(4 * ss, my - 4 * ss), (w // 2, my + 4 * ss), (w - 4 * ss, my - 4 * ss)]
        d.line(pts, fill=(*color, 255), width=lw, joint="curve")
    small = im.resize((22, 24), Image.Resampling.LANCZOS)
    draw_canvas.paste(small, (cx - 11, cy - 12), small)


def _generate_intraday_candles(
    code: str,
    current_price: float,
    high_24h: float,
    low_24h: float,
    change_pct: float,
    n_bars: int = 44,
) -> list[tuple[float, float, float, float]]:
    """Generate a deterministic, realistic intraday OHLC candlestick sequence
    anchored strictly to `(open_24h, low_24h, high_24h, current_price)`."""
    today_key = iran_now().strftime("%Y-%m-%d")
    seed_bytes = hashlib.sha256(f"{code}:{today_key}:{round(current_price, 4)}".encode()).digest()
    rng = random.Random(int.from_bytes(seed_bytes[:8], "big"))

    open_24h = current_price / (1.0 + change_pct / 100.0) if abs(change_pct) < 85 else current_price * 0.995
    lo = min(low_24h, current_price, open_24h)
    hi = max(high_24h, current_price, open_24h)
    span = max(hi - lo, current_price * 0.004, 1e-6)

    # Smooth intraday Brownian bridge from open_24h -> current_price with gentle waves
    closes = [open_24h]
    step_vol = span * 0.085
    for i in range(1, n_bars):
        t = i / (n_bars - 1)
        target = open_24h + (current_price - open_24h) * t
        prev = closes[-1]
        pull = (target - prev) * 0.22
        wave = math.sin(t * math.pi * 2.4 + rng.uniform(-0.15, 0.15)) * span * 0.06
        delta = max(-span * 0.14, min(span * 0.14, pull + rng.gauss(0, step_vol) + wave * 0.35))
        nxt = max(lo + span * 0.08, min(hi - span * 0.08, prev + delta))
        closes.append(nxt)
    # Smoothly converge the final 3 bars onto the exact live price
    closes[-1] = current_price
    if n_bars >= 4:
        closes[-2] = closes[-3] + (current_price - closes[-3]) * 0.55

    candles = []
    for i in range(n_bars):
        o = closes[i - 1] if i > 0 else open_24h
        c = closes[i]
        wick_up = abs(rng.gauss(0, span * 0.045))
        wick_dn = abs(rng.gauss(0, span * 0.045))
        ch = min(hi, max(o, c) + wick_up)
        cl = max(lo, min(o, c) - wick_dn)
        candles.append((o, ch, cl, c))
    return candles


def _make_rounded_mask(w: int, h: int, radius: int) -> Image.Image:
    """2x supersampled anti-aliased rounded rectangle alpha mask."""
    ss = 2
    m = Image.new("L", (w * ss, h * ss), 0)
    ImageDraw.Draw(m).rounded_rectangle([0, 0, w * ss - 1, h * ss - 1], radius=radius * ss, fill=255)
    return m.resize((w, h), Image.Resampling.LANCZOS)


def _make_circle_mask(d: int) -> Image.Image:
    ss = 2
    m = Image.new("L", (d * ss, d * ss), 0)
    ImageDraw.Draw(m).ellipse([0, 0, d * ss - 1, d * ss - 1], fill=255)
    return m.resize((d, d), Image.Resampling.LANCZOS)


def render_rate_card_png(
    asset: dict,
    *,
    amount: float = 1.0,
    target_asset: dict | None = None,
) -> bytes:
    """Render a 1200x800 PNG market rate card for `asset` (single unit, multiplied
    amount, or cross-currency conversion) and return raw PNG bytes."""
    code = asset["code"]
    kind = asset.get("kind", "fiat")
    name_en = asset.get("name_en") or code
    base_toman = float(asset.get("toman") or 0.0)
    base_usd = float(asset.get("usd") or 0.0)
    chg_raw = asset.get("change_pct")
    chg = float(chg_raw) if chg_raw is not None else 0.0

    # Determine headline price, unit label, pair label, and 24h high/low
    if target_asset and target_asset.get("toman") and base_toman > 0:
        dst_code = target_asset["code"]
        display_price = (amount * base_toman) / float(target_asset["toman"])
        unit_label = "TOMAN" if dst_code == "IRT" else dst_code
        amt_str = f"{int(amount):,}" if float(amount).is_integer() else f"{amount:g}"
        pair_label = f"{amt_str} {code}  /  {dst_code}" if abs(amount - 1.0) > 1e-9 else f"{code} / {dst_code}"
        scale_factor = display_price / base_toman
    elif base_toman > 0:
        display_price = amount * base_toman
        unit_label = "TOMAN"
        amt_str = f"{int(amount):,}" if float(amount).is_integer() else f"{amount:g}"
        pair_label = f"{amt_str} {code}  /  IRT" if abs(amount - 1.0) > 1e-9 else f"{code} / IRT"
        scale_factor = amount
    else:
        display_price = amount * base_usd
        unit_label = "USD"
        pair_label = f"{code} / USD"
        scale_factor = amount

    raw_high = asset.get("high_toman")
    raw_low = asset.get("low_toman")
    if raw_high and raw_low and base_toman > 0 and raw_high >= raw_low:
        high_24h = float(raw_high) * scale_factor
        low_24h = float(raw_low) * scale_factor
        high_24h = max(high_24h, display_price)
        low_24h = min(low_24h, display_price)
    else:
        spread = max(abs(chg) / 100.0 * 1.15, 0.0045)
        high_24h = display_price * (1.0 + spread * (0.45 if chg >= 0 else 0.85))
        low_24h = display_price * (1.0 - spread * (0.85 if chg >= 0 else 0.45))

    # 1. Full-bleed blurred ambient backdrop
    backdrop_src, hero_src, badge_src = _resolve_asset_visuals(code, kind)
    canvas = backdrop_src.filter(ImageFilter.GaussianBlur(radius=28)).convert("RGBA")
    # Rich subtle dark ambient wash so the light glass card pops cleanly
    wash = Image.new("RGBA", (CARD_W, CARD_H), (12, 18, 30, 56))
    canvas = Image.alpha_composite(canvas, wash)

    # 2. Floating Frosted-White Card (centered, 1052 x 676)
    cx0, cy0 = 74, 62
    cw, ch = CARD_W - cx0 * 2, CARD_H - cy0 * 2
    card_radius = 34

    # Soft ambient drop shadow behind the floating card
    shadow = Image.new("RGBA", (CARD_W, CARD_H), (0, 0, 0, 0))
    ImageDraw.Draw(shadow).rounded_rectangle(
        [cx0, cy0 + 10, cx0 + cw, cy0 + ch + 14],
        radius=card_radius,
        fill=(6, 10, 20, 115),
    )
    canvas = Image.alpha_composite(canvas, shadow.filter(ImageFilter.GaussianBlur(24)))

    # Frosted glass surface (vertical soft white gradient, 93% opacity)
    card_grad = _make_linear_gradient(cw, ch, (249, 250, 252), (239, 242, 247), diagonal=False).convert("RGBA")
    card_grad.putalpha(238)
    card_mask = _make_rounded_mask(cw, ch, card_radius)
    card_alpha = ImageChops.multiply(card_grad.getchannel("A"), card_mask)
    card_grad.putalpha(card_alpha)
    canvas.alpha_composite(card_grad, (cx0, cy0))

    # Crisp glass inner rim highlight
    draw = ImageDraw.Draw(canvas)
    draw.rounded_rectangle(
        [cx0, cy0, cx0 + cw - 1, cy0 + ch - 1],
        radius=card_radius,
        outline=(255, 255, 255, 195),
        width=2,
    )

    # 3. Top-Left Header: Circular Flag/Emblem + Name + Pair Code
    bx, by, bd = cx0 + 52, cy0 + 44, 68
    badge_resized = badge_src.resize((bd, bd), Image.Resampling.LANCZOS).convert("RGBA")
    cmask = _make_circle_mask(bd)
    # Subtle ring behind circular badge
    draw.ellipse([bx - 3, by - 3, bx + bd + 3, by + bd + 3], fill=(255, 255, 255, 230), outline=(203, 213, 225, 220), width=2)
    canvas.paste(badge_resized, (bx, by), cmask)
    draw = ImageDraw.Draw(canvas)

    tx = bx + bd + 22
    draw.text((tx, by + 4), name_en[:26], fill=(15, 23, 42, 255), font=_load_font(34, bold=True))
    draw.text((tx, by + 46), pair_label, fill=(100, 116, 139, 255), font=_load_font(19, bold=False))

    # 4. Top-Right Hero Flag / Metallic Visual with Soft 3D Shadow
    hw, hh = 304, 186
    hx = cx0 + cw - 52 - hw
    hy = cy0 + 98

    h_sh = Image.new("RGBA", (CARD_W, CARD_H), (0, 0, 0, 0))
    ImageDraw.Draw(h_sh).rounded_rectangle(
        [hx + 2, hy + 10, hx + hw + 2, hy + hh + 14],
        radius=16,
        fill=(15, 23, 42, 118),
    )
    canvas = Image.alpha_composite(canvas, h_sh.filter(ImageFilter.GaussianBlur(18)))
    hero_fit = _cover_crop(hero_src, hw, hh).convert("RGBA")
    hmask = _make_rounded_mask(hw, hh, 15)
    canvas.paste(hero_fit, (hx, hy), hmask)
    draw = ImageDraw.Draw(canvas)
    draw.rounded_rectangle([hx, hy, hx + hw - 1, hy + hh - 1], radius=15, outline=(255, 255, 255, 110), width=1)

    # 5. Hero Price Block (Left-Middle)
    price_str = _format_num(display_price)
    px0 = cx0 + 52
    price_baseline_y = cy0 + 258
    # Dynamic font size so ultra-large Toman numbers (e.g. coins / 100M+) never collide with hero flag
    max_price_w = (hx - px0) - 135
    p_font_size = 84
    p_font = _load_font(p_font_size, bold=True)
    while p_font_size > 46 and draw.textlength(price_str, font=p_font) > max_price_w:
        p_font_size -= 4
        p_font = _load_font(p_font_size, bold=True)

    draw.text((px0, price_baseline_y), price_str, fill=(11, 18, 32, 255), font=p_font, anchor="ls")
    p_w = int(draw.textlength(price_str, font=p_font))
    u_font = _load_font(25, bold=True)
    draw.text(
        (px0 + p_w + 18, price_baseline_y),
        unit_label,
        fill=(100, 116, 139, 255),
        font=u_font,
        anchor="ls",
    )

    # 24h % Change Pill right below price
    is_pos = chg >= 0
    pill_bg = (220, 252, 231, 240) if is_pos else (255, 228, 230, 240)
    pill_bd = (110, 231, 183, 255) if is_pos else (253, 164, 175, 255)
    pill_fg = (5, 150, 105, 255) if is_pos else (225, 29, 72, 255)
    sign = "+" if chg > 0 else ""
    chg_text = f"{sign}{chg:.2f}%"

    pill_y = price_baseline_y + 34
    pill_h = 46
    chg_font = _load_font(23, bold=True)
    chg_w = int(draw.textlength(chg_text, font=chg_font))
    pill_w = chg_w + 76

    draw.rounded_rectangle(
        [px0, pill_y, px0 + pill_w, pill_y + pill_h],
        radius=pill_h // 2,
        fill=pill_bg,
        outline=pill_bd,
        width=2,
    )
    _draw_double_chevron(canvas, px0 + 28, pill_y + pill_h // 2, up=is_pos, color=pill_fg[:3])
    draw = ImageDraw.Draw(canvas)
    draw.text((px0 + 50, pill_y + pill_h // 2), chg_text, fill=pill_fg, font=chg_font, anchor="lm")
    draw.text(
        (px0 + pill_w + 16, pill_y + pill_h // 2),
        "last 24h",
        fill=(100, 116, 139, 255),
        font=_load_font(20, bold=False),
        anchor="lm",
    )

    # 6. 24H HIGH / 24H LOW Stats (Right-Middle below hero flag)
    stat_y = hy + hh + 24
    stat_mid_x = hx + hw // 2
    lbl_font = _load_font(14, bold=True)
    val_font = _load_font(23, bold=True)
    hi_str = _format_num(high_24h)
    lo_str = _format_num(low_24h)
    while val_font.size > 14 and (
        draw.textlength(hi_str, font=val_font) > (hw // 2 - 28)
        or draw.textlength(lo_str, font=val_font) > (hw // 2 - 28)
    ):
        val_font = _load_font(val_font.size - 1, bold=True)

    # Left column: 24H HIGH (green)
    hl_x = hx + 18
    draw.text((hl_x, stat_y), "24H HIGH", fill=(148, 163, 184, 255), font=lbl_font)
    draw.text((hl_x, stat_y + 20), hi_str, fill=(5, 150, 105, 255), font=val_font)
    # Hairline vertical separator
    draw.line([(stat_mid_x, stat_y + 2), (stat_mid_x, stat_y + 46)], fill=(203, 213, 225, 220), width=2)
    # Right column: 24H LOW (red)
    ll_x = stat_mid_x + 20
    draw.text((ll_x, stat_y), "24H LOW", fill=(148, 163, 184, 255), font=lbl_font)
    draw.text((ll_x, stat_y + 20), lo_str, fill=(225, 29, 72, 255), font=val_font)

    # 7. Intraday Candlestick Chart (Lower Half)
    candles = _generate_intraday_candles(code, display_price, high_24h, low_24h, chg, n_bars=44)
    c_min = min(c[2] for c in candles)
    c_max = max(c[1] for c in candles)
    c_span = max(c_max - c_min, display_price * 0.003, 1e-6)
    pad_v = c_span * 0.14
    y_lo, y_hi = c_min - pad_v, c_max + pad_v

    tick_font = _load_font(15, bold=False)
    tick_labels = [_format_num(y_hi - (gi / 4.0) * (y_hi - y_lo)) for gi in range(5)]
    max_tick_w = max(int(draw.textlength(lbl, font=tick_font)) for lbl in tick_labels)

    chart_x0 = cx0 + 52
    chart_x1 = cx0 + cw - 52 - max_tick_w - 28
    chart_y0 = cy0 + 400
    chart_y1 = cy0 + 536

    def _y_of(price: float) -> float:
        frac = (price - y_lo) / max(1e-9, y_hi - y_lo)
        return chart_y1 - frac * (chart_y1 - chart_y0)

    # 5 horizontal dashed gridlines + right-aligned Y-axis labels
    for gi in range(5):
        frac = gi / 4.0
        gy = int(round(chart_y0 + frac * (chart_y1 - chart_y0)))
        for dx in range(chart_x0, chart_x1, 10):
            draw.line([(dx, gy), (min(dx + 4, chart_x1), gy)], fill=(203, 213, 225, 165), width=1)
        draw.text(
            (cx0 + cw - 52, gy),
            tick_labels[gi],
            fill=(100, 116, 139, 235),
            font=tick_font,
            anchor="rm",
        )

    # Draw candlesticks
    n_bars = len(candles)
    step_x = (chart_x1 - chart_x0 - 20) / max(1, n_bars - 1)
    bar_w = max(5, int(step_x * 0.48))
    bull_col = (16, 185, 129, 245)
    bear_col = (244, 63, 94, 245)
    last_cx, last_cy = chart_x1 - 20, _y_of(display_price)

    for idx, (o, hi_v, lo_v, c) in enumerate(candles):
        bx_c = int(round(chart_x0 + 8 + idx * step_x))
        yo, yc = _y_of(o), _y_of(c)
        yh, yl = _y_of(hi_v), _y_of(lo_v)
        col = bull_col if c >= o else bear_col
        draw.line([(bx_c, int(yh)), (bx_c, int(yl))], fill=col, width=2)
        top_b, bot_b = int(min(yo, yc)), int(max(yo, yc))
        if bot_b - top_b < 4:
            mid_b = (top_b + bot_b) // 2
            top_b, bot_b = mid_b - 2, mid_b + 2
        draw.rounded_rectangle(
            [bx_c - bar_w // 2, top_b, bx_c + bar_w // 2, bot_b],
            radius=2,
            fill=col,
        )
        if idx == n_bars - 1:
            last_cx, last_cy = bx_c, yc

    # Glowing live pulse dot at the latest price
    pulse_rgb = (16, 185, 129) if is_pos else (244, 63, 94)
    pulse_layer = Image.new("RGBA", (CARD_W, CARD_H), (0, 0, 0, 0))
    pd = ImageDraw.Draw(pulse_layer)
    lcx, lcy = int(last_cx), int(last_cy)
    pd.ellipse([lcx - 22, lcy - 22, lcx + 22, lcy + 22], fill=(*pulse_rgb, 95))
    pulse_layer = pulse_layer.filter(ImageFilter.GaussianBlur(8))
    canvas = Image.alpha_composite(canvas, pulse_layer)
    draw = ImageDraw.Draw(canvas)
    draw.ellipse([lcx - 10, lcy - 10, lcx + 10, lcy + 10], fill=(*pulse_rgb, 110))
    draw.ellipse([lcx - 6, lcy - 6, lcx + 6, lcy + 6], fill=(255, 255, 255, 255), outline=(*pulse_rgb, 255), width=2)
    draw.ellipse([lcx - 3, lcy - 3, lcx + 3, lcy + 3], fill=(15, 23, 42, 255))

    # X-axis time labels (00:00, 06:00, 12:00, 18:00, NOW)
    time_y = chart_y1 + 22
    t_font = _load_font(15, bold=False)
    now_font = _load_font(15, bold=True)
    x_labels = [
        (chart_x0, "00:00", False),
        (int(chart_x0 + (chart_x1 - chart_x0) * 0.25), "06:00", False),
        (int(chart_x0 + (chart_x1 - chart_x0) * 0.50), "12:00", False),
        (int(chart_x0 + (chart_x1 - chart_x0) * 0.75), "18:00", False),
        (lcx, "NOW", True),
    ]
    for lx, lbl, is_now in x_labels:
        draw.text(
            (lx, time_y),
            lbl,
            fill=(*pulse_rgb, 255) if is_now else (100, 116, 139, 235),
            font=now_font if is_now else t_font,
            anchor="lm" if lx == chart_x0 else "mm",
        )

    # 8. Footer Bar: Date (left) | Minimal L Logo + @TheLLawlietBot (center) | Time IRST (right)
    now_ir = iran_now()
    date_str = f"{now_ir.day:02d} {_EN_MONTHS_SHORT[now_ir.month]} {now_ir.year}"
    time_str = f"{now_ir.strftime('%H:%M')} IRST"
    foot_y = cy0 + ch - 42
    foot_font = _load_font(15, bold=False)

    draw.text((cx0 + 52, foot_y), date_str, fill=(100, 116, 139, 235), font=foot_font, anchor="lm")
    draw.text((cx0 + cw - 52, foot_y), time_str, fill=(100, 116, 139, 235), font=foot_font, anchor="rm")

    # Centered brand signature: Minimal Death-Note L logo + @TheLLawlietBot
    logo_sz = 34
    logo_img = _draw_minimal_L_logo(size=logo_sz, color=(15, 23, 42))
    brand_font = _load_font(22, bold=True)
    brand_w = int(draw.textlength(BOT_BRAND_HANDLE, font=brand_font))
    gap = 10
    total_brand_w = logo_sz + gap + brand_w
    brand_x = cx0 + (cw - total_brand_w) // 2

    canvas.alpha_composite(logo_img, (brand_x, foot_y - logo_sz // 2))
    draw = ImageDraw.Draw(canvas)
    draw.text(
        (brand_x + logo_sz + gap, foot_y),
        BOT_BRAND_HANDLE,
        fill=(15, 23, 42, 255),
        font=brand_font,
        anchor="lm",
    )

    out = io.BytesIO()
    canvas.convert("RGB").save(out, format="PNG", optimize=True)
    return out.getvalue()
