"""Weather Forecast & Official Iranian Prayer Times (اوقات شرعی).

- Weather: Open-Meteo Geocoding + Forecast API (free, zero API key, global coverage)
  with a built-in Persian/English city coordinate table for instant resolution.
- Prayer Times: Aladhan API using Method 7 (Institute of Geophysics, University
  of Tehran — the exact official Iranian prayer-time standard) with Hijri + Jalali
  date and live countdown to the next prayer time.
"""
from __future__ import annotations

import datetime
import logging
import re
import threading
import time

from infra import HTTP
from services.streaming import to_fa_digits
from timeutil import JALALI_MONTHS_FA, WEEKDAYS_FA, gregorian_to_jalali, iran_now

log = logging.getLogger("L-bot")

_CACHE_LOCK = threading.Lock()
_CACHE: dict[str, tuple[object, float]] = {}

# Built-in fast lookup: normalized name -> (display_fa, en_name, country_fa, lat, lon, tz)
KNOWN_CITIES: dict[str, tuple[str, str, str, float, float, str]] = {
    # --- Major Iranian Cities ---
    "تهران": ("تهران", "Tehran", "ایران", 35.6892, 51.3890, "Asia/Tehran"),
    "tehran": ("تهران", "Tehran", "ایران", 35.6892, 51.3890, "Asia/Tehran"),
    "مشهد": ("مشهد", "Mashhad", "ایران", 36.2605, 59.6168, "Asia/Tehran"),
    "mashhad": ("مشهد", "Mashhad", "ایران", 36.2605, 59.6168, "Asia/Tehran"),
    "اصفهان": ("اصفهان", "Isfahan", "ایران", 32.6546, 51.6680, "Asia/Tehran"),
    "isfahan": ("اصفهان", "Isfahan", "ایران", 32.6546, 51.6680, "Asia/Tehran"),
    "شیراز": ("شیراز", "Shiraz", "ایران", 29.5918, 52.5837, "Asia/Tehran"),
    "shiraz": ("شیراز", "Shiraz", "ایران", 29.5918, 52.5837, "Asia/Tehran"),
    "تبریز": ("تبریز", "Tabriz", "ایران", 38.0962, 46.2738, "Asia/Tehran"),
    "tabriz": ("تبریز", "Tabriz", "ایران", 38.0962, 46.2738, "Asia/Tehran"),
    "کرج": ("کرج", "Karaj", "ایران", 35.8400, 50.9391, "Asia/Tehran"),
    "karaj": ("کرج", "Karaj", "ایران", 35.8400, 50.9391, "Asia/Tehran"),
    "اهواز": ("اهواز", "Ahvaz", "ایران", 31.3183, 48.6706, "Asia/Tehran"),
    "ahvaz": ("اهواز", "Ahvaz", "ایران", 31.3183, 48.6706, "Asia/Tehran"),
    "قم": ("قم", "Qom", "ایران", 34.6416, 50.8746, "Asia/Tehran"),
    "qom": ("قم", "Qom", "ایران", 34.6416, 50.8746, "Asia/Tehran"),
    "کرمانشاه": ("کرمانشاه", "Kermanshah", "ایران", 34.3142, 47.0650, "Asia/Tehran"),
    "ارومیه": ("ارومیه", "Urmia", "ایران", 37.5527, 45.0761, "Asia/Tehran"),
    "رشت": ("رشت", "Rasht", "ایران", 37.2808, 49.5832, "Asia/Tehran"),
    "rasht": ("رشت", "Rasht", "ایران", 37.2808, 49.5832, "Asia/Tehran"),
    "زاهدان": ("زاهدان", "Zahedan", "ایران", 29.4963, 60.8629, "Asia/Tehran"),
    "همدان": ("همدان", "Hamadan", "ایران", 34.7990, 48.5150, "Asia/Tehran"),
    "کرمان": ("کرمان", "Kerman", "ایران", 30.2839, 57.0834, "Asia/Tehran"),
    "یزد": ("یزد", "Yazd", "ایران", 31.8974, 54.3569, "Asia/Tehran"),
    "yazd": ("یزد", "Yazd", "ایران", 31.8974, 54.3569, "Asia/Tehran"),
    "اردبیل": ("اردبیل", "Ardabil", "ایران", 38.2498, 48.2933, "Asia/Tehran"),
    "بندرعباس": ("بندرعباس", "Bandar Abbas", "ایران", 27.1865, 56.2808, "Asia/Tehran"),
    "بندر عباس": ("بندرعباس", "Bandar Abbas", "ایران", 27.1865, 56.2808, "Asia/Tehran"),
    "اراک": ("اراک", "Arak", "ایران", 34.0954, 49.7013, "Asia/Tehran"),
    "زنجان": ("زنجان", "Zanjan", "ایران", 36.6736, 48.4787, "Asia/Tehran"),
    "سنندج": ("سنندج", "Sanandaj", "ایران", 35.3219, 46.9862, "Asia/Tehran"),
    "قزوین": ("قزوین", "Qazvin", "ایران", 36.2688, 50.0041, "Asia/Tehran"),
    "خرم آباد": ("خرم‌آباد", "Khorramabad", "ایران", 33.4878, 48.3558, "Asia/Tehran"),
    "گرگان": ("گرگان", "Gorgan", "ایران", 36.8427, 54.4439, "Asia/Tehran"),
    "ساری": ("ساری", "Sari", "ایران", 36.5633, 53.0601, "Asia/Tehran"),
    "بوشهر": ("بوشهر", "Bushehr", "ایران", 28.9234, 50.8203, "Asia/Tehran"),
    "بیرجند": ("بیرجند", "Birjand", "ایران", 32.8663, 59.2211, "Asia/Tehran"),
    "بجنورد": ("بجنورد", "Bojnord", "ایران", 37.4747, 57.3290, "Asia/Tehran"),
    "ایلام": ("ایلام", "Ilam", "ایران", 33.6374, 46.4227, "Asia/Tehran"),
    "شهرکرد": ("شهرکرد", "Shahrekord", "ایران", 32.3256, 50.8644, "Asia/Tehran"),
    "یاسوج": ("یاسوج", "Yasuj", "ایران", 30.6682, 51.5880, "Asia/Tehran"),
    "سمنان": ("سمنان", "Semnan", "ایران", 35.5769, 53.3953, "Asia/Tehran"),
    "کیش": ("کیش", "Kish", "ایران", 26.5578, 53.9803, "Asia/Tehran"),
    "قشم": ("قشم", "Qeshm", "ایران", 26.9581, 56.2719, "Asia/Tehran"),
    "کاشان": ("کاشان", "Kashan", "ایران", 33.9850, 51.4100, "Asia/Tehran"),
    "آبادان": ("آبادان", "Abadan", "ایران", 30.3392, 48.3043, "Asia/Tehran"),
    "نیشابور": ("نیشابور", "Neyshabur", "ایران", 36.2133, 58.7958, "Asia/Tehran"),
    # --- Major Global Cities ---
    "لندن": ("لندن", "London", "بریتانیا", 51.5072, -0.1276, "Europe/London"),
    "london": ("لندن", "London", "بریتانیا", 51.5072, -0.1276, "Europe/London"),
    "پاریس": ("پاریس", "Paris", "فرانسه", 48.8566, 2.3522, "Europe/Paris"),
    "paris": ("پاریس", "Paris", "فرانسه", 48.8566, 2.3522, "Europe/Paris"),
    "برلین": ("برلین", "Berlin", "آلمان", 52.5200, 13.4050, "Europe/Berlin"),
    "berlin": ("برلین", "Berlin", "آلمان", 52.5200, 13.4050, "Europe/Berlin"),
    "دبی": ("دبی", "Dubai", "امارات", 25.2048, 55.2708, "Asia/Dubai"),
    "دوبی": ("دبی", "Dubai", "امارات", 25.2048, 55.2708, "Asia/Dubai"),
    "dubai": ("دبی", "Dubai", "امارات", 25.2048, 55.2708, "Asia/Dubai"),
    "استانبول": ("استانبول", "Istanbul", "ترکیه", 41.0082, 28.9784, "Europe/Istanbul"),
    "istanbul": ("استانبول", "Istanbul", "ترکیه", 41.0082, 28.9784, "Europe/Istanbul"),
    "آنکارا": ("آنکارا", "Ankara", "ترکیه", 39.9334, 32.8597, "Europe/Istanbul"),
    "نیویورک": ("نیویورک", "New York", "آمریکا", 40.7128, -74.0060, "America/New_York"),
    "new york": ("نیویورک", "New York", "آمریکا", 40.7128, -74.0060, "America/New_York"),
    "لس آنجلس": ("لس‌آنجلس", "Los Angeles", "آمریکا", 34.0522, -118.2437, "America/Los_Angeles"),
    "تورنتو": ("تورنتو", "Toronto", "کانادا", 43.6532, -79.3832, "America/Toronto"),
    "toronto": ("تورنتو", "Toronto", "کانادا", 43.6532, -79.3832, "America/Toronto"),
    "ونکوور": ("ونکوور", "Vancouver", "کانادا", 49.2827, -123.1207, "America/Vancouver"),
    "توکیو": ("توکیو", "Tokyo", "ژاپن", 35.6762, 139.6503, "Asia/Tokyo"),
    "tokyo": ("توکیو", "Tokyo", "ژاپن", 35.6762, 139.6503, "Asia/Tokyo"),
    "سئول": ("سئول", "Seoul", "کره جنوبی", 37.5665, 126.9780, "Asia/Seoul"),
    "پکن": ("پکن", "Beijing", "چین", 39.9042, 116.4074, "Asia/Shanghai"),
    "مسکو": ("مسکو", "Moscow", "روسیه", 55.7558, 37.6173, "Europe/Moscow"),
    "رم": ("رم", "Rome", "ایتالیا", 41.9028, 12.4964, "Europe/Rome"),
    "مادرید": ("مادرید", "Madrid", "اسپانیا", 40.4168, -3.7038, "Europe/Madrid"),
    "آمستردام": ("آمستردام", "Amsterdam", "هلند", 52.3676, 4.9041, "Europe/Amsterdam"),
    "دوحه": ("دوحه", "Doha", "قطر", 25.2854, 51.5310, "Asia/Qatar"),
    "ریاض": ("ریاض", "Riyadh", "عربستان", 24.7136, 46.6753, "Asia/Riyadh"),
    "مکه": ("مکه", "Mecca", "عربستان", 21.3891, 39.8579, "Asia/Riyadh"),
    "مدینه": ("مدینه", "Medina", "عربستان", 24.5247, 39.5692, "Asia/Riyadh"),
    "نجف": ("نجف", "Najaf", "عراق", 31.9996, 44.3267, "Asia/Baghdad"),
    "کربلا": ("کربلا", "Karbala", "عراق", 32.6160, 44.0249, "Asia/Baghdad"),
    "بغداد": ("بغداد", "Baghdad", "عراق", 33.3152, 44.3661, "Asia/Baghdad"),
    "مسقط": ("مسقط", "Muscat", "عمان", 23.5880, 58.3829, "Asia/Muscat"),
    "باکو": ("باکو", "Baku", "آذربایجان", 40.4093, 49.8671, "Asia/Baku"),
    "ایروان": ("ایروان", "Yerevan", "ارمنستان", 40.1792, 44.4991, "Asia/Yerevan"),
    "تفلیس": ("تفلیس", "Tbilisi", "گرجستان", 41.7151, 44.8271, "Asia/Tbilisi"),
    "سیدنی": ("سیدنی", "Sydney", "استرالیا", -33.8688, 151.2093, "Australia/Sydney"),
    "ملبورن": ("ملبورن", "Melbourne", "استرالیا", -37.8136, 144.9631, "Australia/Melbourne"),
    "سنگاپور": ("سنگاپور", "Singapore", "سنگاپور", 1.3521, 103.8198, "Asia/Singapore"),
    "بانکوک": ("بانکوک", "Bangkok", "تایلند", 13.7563, 100.5018, "Asia/Bangkok"),
}

_WMO_CODES_FA: dict[int, tuple[str, str]] = {
    0: ("☀️", "آسمان صاف"),
    1: ("🌤", "عمدتاً صاف"),
    2: ("⛅", "نیمه‌ابری"),
    3: ("☁️", "ابری"),
    45: ("🌫", "مه‌آلود"),
    48: ("🌫", "مه یخ‌زده"),
    51: ("🌦", "نم‌نم باران خفیف"),
    53: ("🌦", "نم‌نم باران"),
    55: ("🌧", "نم‌نم باران شدید"),
    56: ("🌨", "نم‌نم باران یخ‌زده"),
    57: ("🌨", "باران یخ‌زده شدید"),
    61: ("🌦", "باران خفیف"),
    63: ("🌧", "باران متوسط"),
    65: ("🌧", "باران شدید"),
    66: ("🌨", "باران یخ‌زده"),
    67: ("🌨", "باران یخ‌زده شدید"),
    71: ("🌨", "برف خفیف"),
    73: ("❄️", "برف متوسط"),
    75: ("❄️", "برف شدید"),
    77: ("❄️", "دانه‌های برف"),
    80: ("🌦", "رگبار خفیف"),
    81: ("🌧", "رگبار متوسط"),
    82: ("⛈", "رگبار شدید"),
    85: ("🌨", "رگبار برف خفیف"),
    86: ("❄️", "رگبار برف شدید"),
    95: ("⛈", "طوفان و رعدوبرق"),
    96: ("⛈", "رعدوبرق همراه با تگرگ"),
    99: ("⛈", "طوفان شدید و تگرگ"),
}


def _norm_city(s: str) -> str:
    s = str(s or "").replace("\u200c", " ").replace("ي", "ی").replace("ك", "ک").replace("ة", "ه")
    s = re.sub(r"[?؟!.,،]+$", "", s).strip()
    s = re.sub(r"\s+", " ", s).lower()
    return s


_WEATHER_QUERY_RE = re.compile(
    r"^(?:(?:وضعیت\s+)?(?:آب|اب)\s*و\s*هوای|هوای|weather(?:\s+in|\s+of)?)\s+(.+?)"
    r"(?:\s+(?:امروز|الان|چطوره|چجوریه|چنده|چقدر|است|هست))*\s*[?؟!.]*$",
    re.IGNORECASE,
)

_PRAYER_QUERY_RE = re.compile(
    r"^(?:اوقات\s*شرعی|اوقات|(?:وقت\s+)?اذان|prayer(?:\s+times?)?(?:\s+in|\s+of)?)\s+(.+?)"
    r"(?:\s+(?:امروز|کی|ساعت\s*چنده|چنده|است|هست))*\s*[?؟!.]*$",
    re.IGNORECASE,
)


def parse_weather_query(text: str) -> str | None:
    """Return city string if `text` is a natural weather query, else None."""
    if not text:
        return None
    s = str(text).strip()
    if not s or len(s) > 70 or "\n" in s or s.startswith("/"):
        return None
    s_norm = s.replace("\u200c", " ").replace("ي", "ی").replace("ك", "ک")
    m = _WEATHER_QUERY_RE.match(s_norm)
    if not m:
        return None
    city = m.group(1).strip()
    # Reject overly long non-city phrases (e.g., "هوای دلم گرفته خیلی ناراحتم")
    if not city or len(city) > 36 or len(city.split()) > 3:
        return None
    if city in ("دلم", "دلت", "دلش", "خونه", "اتاق", "اینجا", "بیرون", "تو", "من"):
        return None
    return city


def parse_prayer_query(text: str) -> str | None:
    """Return city string if `text` is a natural prayer-times query, else None."""
    if not text:
        return None
    s = str(text).strip()
    if not s or len(s) > 70 or "\n" in s or s.startswith("/"):
        return None
    s_norm = s.replace("\u200c", " ").replace("ي", "ی").replace("ك", "ک")
    m = _PRAYER_QUERY_RE.match(s_norm)
    if not m:
        return None
    city = m.group(1).strip()
    if not city or len(city) > 36 or len(city.split()) > 3:
        return None
    if city in ("فراغت", "خوش", "تلخ", "شیرین", "صبح", "ظهر", "مغرب"):
        return None
    return city


def _cache_get(key: str):
    now = time.time()
    with _CACHE_LOCK:
        item = _CACHE.get(key)
        if item and item[1] > now:
            return item[0]
    return None


def _cache_set(key: str, val, ttl: float):
    with _CACHE_LOCK:
        _CACHE[key] = (val, time.time() + ttl)


def resolve_city(raw_city: str) -> dict | None:
    """Resolve a Persian or English city name to `{name, country, lat, lon, tz}`."""
    key = _norm_city(raw_city)
    if not key:
        return None
    if key in KNOWN_CITIES:
        disp, _en, country, lat, lon, tz = KNOWN_CITIES[key]
        return {"name": disp, "country": country, "lat": lat, "lon": lon, "tz": tz}

    ckey = f"geo:{key}"
    cached = _cache_get(ckey)
    if cached is not None:
        return cached

    for lang in ("fa", "en"):
        try:
            r = HTTP.get(
                "https://geocoding-api.open-meteo.com/v1/search",
                params={"name": raw_city.strip(), "count": 1, "language": lang, "format": "json"},
                timeout=8,
            )
            if r.status_code == 200:
                results = (r.json() or {}).get("results") or []
                if results:
                    top = results[0]
                    out = {
                        "name": str(top.get("name") or raw_city.strip()),
                        "country": str(top.get("country") or ""),
                        "lat": float(top["latitude"]),
                        "lon": float(top["longitude"]),
                        "tz": str(top.get("timezone") or "auto"),
                    }
                    _cache_set(ckey, out, ttl=3600.0)
                    return out
        except Exception:
            log.debug("Geocoding failed for %s (%s)", raw_city, lang, exc_info=True)
    return None


def fetch_weather_card(raw_city: str) -> str:
    """Fetch live weather + 3-day forecast for `raw_city` and return a sleek Persian card."""
    loc = resolve_city(raw_city)
    if not loc:
        return f"❌ شهر «{raw_city}» پیدا نشد. نام شهر را دقیق‌تر وارد کنید (مثلاً `هوای تهران` یا `هوای لندن`)."

    ckey = f"wx:{loc['lat']:.2f},{loc['lon']:.2f}"
    data = _cache_get(ckey)
    if data is None:
        try:
            r = HTTP.get(
                "https://api.open-meteo.com/v1/forecast",
                params={
                    "latitude": loc["lat"],
                    "longitude": loc["lon"],
                    "current": "temperature_2m,relative_humidity_2m,apparent_temperature,weather_code,wind_speed_10m,precipitation",
                    "daily": "weather_code,temperature_2m_max,temperature_2m_min,precipitation_probability_max",
                    "timezone": "auto",
                    "forecast_days": 4,
                },
                timeout=10,
            )
            if r.status_code != 200:
                return "⚠️ سرویس آب‌وهوا موقتاً در دسترس نیست. کمی بعد دوباره امتحان کنید."
            data = r.json()
            _cache_set(ckey, data, ttl=300.0)
        except Exception:
            log.warning("Weather fetch failed for %s", raw_city, exc_info=True)
            return "⚠️ خطا در دریافت اطلاعات آب‌وهوا. لطفاً کمی بعد تلاش کنید."

    cur = data.get("current") or {}
    daily = data.get("daily") or {}
    code = int(cur.get("weather_code", 0) or 0)
    icon, desc = _WMO_CODES_FA.get(code, ("🌤", "متغیر"))
    temp = cur.get("temperature_2m")
    feels = cur.get("apparent_temperature")
    hum = cur.get("relative_humidity_2m")
    wind = cur.get("wind_speed_10m")

    title_loc = f"{loc['name']} ({loc['country']})" if loc.get("country") else loc["name"]
    lines = [
        f"{icon} **آب‌وهوای {title_loc}**",
        "━━━━━━━━━━━━━━━",
        f"🌡 دما: **{to_fa_digits(round(temp))}°C**  _(حس واقعی: {to_fa_digits(round(feels))}°C)_" if temp is not None and feels is not None else "",
        f"☁️ وضعیت: **{desc}**",
    ]
    details = []
    if hum is not None:
        details.append(f"💧 رطوبت: `{to_fa_digits(round(hum))}%`")
    if wind is not None:
        details.append(f"💨 باد: `{to_fa_digits(round(wind))} km/h`")
    if details:
        lines.append("  ·  ".join(details))

    times = daily.get("time") or []
    t_max = daily.get("temperature_2m_max") or []
    t_min = daily.get("temperature_2m_min") or []
    w_codes = daily.get("weather_code") or []
    rain_p = daily.get("precipitation_probability_max") or []

    if times and t_max and t_min:
        lines.append(f"🔺 بیشینه امروز: `{to_fa_digits(round(t_max[0]))}°`  ·  🔻 کمینه: `{to_fa_digits(round(t_min[0]))}°`")
        if len(times) > 1:
            lines.append("\n📅 **پیش‌بینی روزهای آینده:**")
            for i in range(1, min(4, len(times))):
                try:
                    dt_day = datetime.date.fromisoformat(times[i])
                    day_lbl = WEEKDAYS_FA[dt_day.weekday()]
                except Exception:
                    day_lbl = times[i]
                di, dd = _WMO_CODES_FA.get(int(w_codes[i] or 0), ("🌤", "")) if i < len(w_codes) else ("🌤", "")
                hi = to_fa_digits(round(t_max[i])) if i < len(t_max) else "?"
                lo = to_fa_digits(round(t_min[i])) if i < len(t_min) else "?"
                rp = f" · 🌧 {to_fa_digits(int(rain_p[i]))}%" if i < len(rain_p) and rain_p[i] and rain_p[i] >= 20 else ""
                lines.append(f"• {day_lbl}: {di} {dd} (`{lo}°` تا `{hi}°`){rp}")

    return "\n".join(ln for ln in lines if ln != "")


def _clean_hm(raw_t: str) -> str:
    """Strip timezone suffix like '(+0330)' from Aladhan timing strings."""
    return re.sub(r"\s*\(.*?\)", "", str(raw_t or "")).strip()[:5]


def fetch_prayer_card(raw_city: str) -> str:
    """Fetch official Iranian prayer times (University of Tehran method 7) for `raw_city`."""
    loc = resolve_city(raw_city)
    if not loc:
        return f"❌ شهر «{raw_city}» پیدا نشد. نام شهر را دقیق‌تر وارد کنید (مثلاً `اوقات شرعی تهران` یا `اوقات مشهد`)."

    now = iran_now()
    date_ddmmyyyy = now.strftime("%d-%m-%Y")
    ckey = f"pr:{loc['lat']:.2f},{loc['lon']:.2f}:{date_ddmmyyyy}"
    payload = _cache_get(ckey)
    if payload is None:
        try:
            r = HTTP.get(
                f"https://api.aladhan.com/v1/timings/{date_ddmmyyyy}",
                params={
                    "latitude": loc["lat"],
                    "longitude": loc["lon"],
                    "method": 7,  # Institute of Geophysics, University of Tehran
                },
                timeout=10,
            )
            if r.status_code != 200:
                return "⚠️ سرویس اوقات شرعی موقتاً در دسترس نیست. لطفاً کمی بعد تلاش کنید."
            payload = (r.json() or {}).get("data") or {}
            if not payload.get("timings"):
                return "⚠️ دریافت اوقات شرعی برای این شهر ناموفق بود."
            _cache_set(ckey, payload, ttl=1800.0)
        except Exception:
            log.warning("Prayer times fetch failed for %s", raw_city, exc_info=True)
            return "⚠️ خطا در دریافت اوقات شرعی. لطفاً کمی بعد تلاش کنید."

    timings = payload.get("timings") or {}
    fajr = _clean_hm(timings.get("Fajr"))
    sunrise = _clean_hm(timings.get("Sunrise"))
    dhuhr = _clean_hm(timings.get("Dhuhr"))
    sunset = _clean_hm(timings.get("Sunset"))
    maghrib = _clean_hm(timings.get("Maghrib"))
    midnight = _clean_hm(timings.get("Midnight"))

    jy, jm, jd = gregorian_to_jalali(now.year, now.month, now.day)
    wd_fa = WEEKDAYS_FA[now.weekday()]
    j_str = f"{wd_fa} {to_fa_digits(jd)} {JALALI_MONTHS_FA[jm]} {to_fa_digits(jy)}"

    hijri = ((payload.get("date") or {}).get("hijri")) or {}
    h_day = hijri.get("day") or ""
    h_month = (hijri.get("month") or {}).get("ar") or ""
    h_year = hijri.get("year") or ""
    h_str = f" · {to_fa_digits(h_day)} {h_month} {to_fa_digits(h_year)}" if (h_day and h_month) else ""

    title_loc = f"{loc['name']} ({loc['country']})" if loc.get("country") else loc["name"]
    lines = [
        f"🕌 **اوقات شرعی {title_loc}**",
        f"📅 _{j_str}{h_str}_",
        "━━━━━━━━━━━━━━━",
        f"🌙 اذان صبح: `{to_fa_digits(fajr)}`",
        f"🌅 طلوع آفتاب: `{to_fa_digits(sunrise)}`",
        f"☀️ اذان ظهر: `{to_fa_digits(dhuhr)}`",
        f"🌇 غروب آفتاب: `{to_fa_digits(sunset)}`",
        f"🌆 اذان مغرب: `{to_fa_digits(maghrib)}`",
        f"🌌 نیمه‌شب شرعی: `{to_fa_digits(midnight)}`",
    ]

    # Countdown to next upcoming prayer time (for Iran timezone cities)
    if loc.get("tz") == "Asia/Tehran":
        schedule = [
            ("اذان صبح", fajr),
            ("طلوع آفتاب", sunrise),
            ("اذان ظهر", dhuhr),
            ("غروب آفتاب", sunset),
            ("اذان مغرب", maghrib),
        ]
        now_mins = now.hour * 60 + now.minute
        for lbl, hm in schedule:
            parts = hm.split(":")
            if len(parts) == 2 and parts[0].isdigit() and parts[1].isdigit():
                t_mins = int(parts[0]) * 60 + int(parts[1])
                if t_mins > now_mins:
                    diff = t_mins - now_mins
                    hrs, mins = divmod(diff, 60)
                    if hrs and mins:
                        rem = f"{to_fa_digits(hrs)} ساعت و {to_fa_digits(mins)} دقیقه"
                    elif hrs:
                        rem = f"{to_fa_digits(hrs)} ساعت"
                    else:
                        rem = f"{to_fa_digits(mins)} دقیقه"
                    lines.append(f"\n⏳ تا **{lbl}**: _{rem}_")
                    break

    return "\n".join(lines)
