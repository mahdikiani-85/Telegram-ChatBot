"""Live Currency, Cryptocurrency, Gold, Coin & Silver Rates + Converter.

Supports natural Persian & English queries in both groups and private chats:
- Single asset: `دلار`, `تتر`, `طلا`, `سکه امامی`, `نقره`, `یوان چین`, `CNY`, `Chinese Yuan`, `BTC`
- Amount calculation: `23 دلار`, `۲۳.۵ یورو`, `100 CNY`, `23$`, `2 مثقال طلا`, `0.5 ETH`
- Cross-conversion: `23 دلار به یورو`, `100 EUR to USD`, `5000000 تومان به دلار`

Data sources (cached 90s in-memory, fail-graceful multi-tier fallback):
1. TGJU live JSON (`call1.tgju.org/ajax.json`) — Iranian free-market fiat, gold, coins, silver
2. Nobitex public market stats (`api.nobitex.ir/market/stats`) — live USDT-IRT & top cryptos
3. Open Exchange Rates (`open.er-api.com/v6/latest/USD`) — 160+ world currencies cross-calculated
   against Iran's live USD/USDT Toman rate so EVERY world currency always works.
4. CoinGecko public simple price — fallback for global crypto & gold/silver spot.
"""
from __future__ import annotations

import logging
import re
import threading
import time

from infra import HTTP
from services.streaming import to_fa_digits
from timeutil import gregorian_to_jalali, iran_now

log = logging.getLogger("L-bot")

_CACHE_TTL = 90.0
_cache_lock = threading.Lock()
_cache_store: dict[str, tuple[object, float]] = {}

_PERSIAN_ARABIC_DIGITS = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩٬،", "01234567890123456789,,")

# =========================
# Comprehensive Asset Catalog (Fiat, Gold/Coins/Silver, Crypto, Toman)
# =========================
# Each entry: code -> {name_fa, name_en, flag, kind, tgju?, nobitex?, coingecko?, aliases}
ASSETS: dict[str, dict] = {
    # --- Iran local ---
    "IRT": {
        "name_fa": "تومان", "name_en": "Iranian Toman", "flag": "🇮🇷", "kind": "toman",
        "aliases": ("تومان", "تومن", "irt", "toman", "tmn"),
    },
    # --- Major & World Fiat Currencies ---
    "USD": {
        "name_fa": "دلار آمریکا", "name_en": "US Dollar", "flag": "🇺🇸", "kind": "fiat",
        "tgju": "price_dollar_rl",
        "aliases": ("دلار", "دلار آمریکا", "دلار امریکا", "usd", "dollar", "us dollar", "$"),
    },
    "EUR": {
        "name_fa": "یورو", "name_en": "Euro", "flag": "🇪🇺", "kind": "fiat",
        "tgju": "price_eur",
        "aliases": ("یورو", "eur", "euro", "€"),
    },
    "GBP": {
        "name_fa": "پوند انگلیس", "name_en": "British Pound", "flag": "🇬🇧", "kind": "fiat",
        "tgju": "price_gbp",
        "aliases": ("پوند", "پوند انگلیس", "پوند بریتانیا", "gbp", "pound", "british pound", "sterling", "£"),
    },
    "CNY": {
        "name_fa": "یوان چین", "name_en": "Chinese Yuan", "flag": "🇨🇳", "kind": "fiat",
        "tgju": "price_cny",
        "aliases": ("یوان", "یوان چین", "رنمینبی", "cny", "rmb", "yuan", "chinese yuan", "renminbi"),
    },
    "AED": {
        "name_fa": "درهم امارات", "name_en": "UAE Dirham", "flag": "🇦🇪", "kind": "fiat",
        "tgju": "price_aed",
        "aliases": ("درهم", "درهم امارات", "aed", "dirham", "uae dirham"),
    },
    "TRY": {
        "name_fa": "لیر ترکیه", "name_en": "Turkish Lira", "flag": "🇹🇷", "kind": "fiat",
        "tgju": "price_try",
        "aliases": ("لیر", "لیر ترکیه", "try", "tl", "lira", "turkish lira", "₺"),
    },
    "CAD": {
        "name_fa": "دلار کانادا", "name_en": "Canadian Dollar", "flag": "🇨🇦", "kind": "fiat",
        "tgju": "price_cad",
        "aliases": ("دلار کانادا", "cad", "canadian dollar"),
    },
    "AUD": {
        "name_fa": "دلار استرالیا", "name_en": "Australian Dollar", "flag": "🇦🇺", "kind": "fiat",
        "tgju": "price_aud",
        "aliases": ("دلار استرالیا", "aud", "australian dollar"),
    },
    "CHF": {
        "name_fa": "فرانک سوئیس", "name_en": "Swiss Franc", "flag": "🇨🇭", "kind": "fiat",
        "tgju": "price_chf",
        "aliases": ("فرانک", "فرانک سوئیس", "فرانک سوییس", "chf", "swiss franc", "franc"),
    },
    "JPY": {
        "name_fa": "ین ژاپن", "name_en": "Japanese Yen", "flag": "🇯🇵", "kind": "fiat",
        "tgju": "price_jpy", "tgju_unit": 100,
        "aliases": ("ین", "ین ژاپن", "jpy", "yen", "japanese yen", "¥"),
    },
    "SAR": {
        "name_fa": "ریال عربستان", "name_en": "Saudi Riyal", "flag": "🇸🇦", "kind": "fiat",
        "tgju": "price_sar",
        "aliases": ("ریال عربستان", "ریال سعودی", "سعودی", "sar", "saudi riyal"),
    },
    "IQD": {
        "name_fa": "دینار عراق", "name_en": "Iraqi Dinar", "flag": "🇮🇶", "kind": "fiat",
        "tgju": "price_iqd",
        "aliases": ("دینار عراق", "دینار", "iqd", "iraqi dinar"),
    },
    "QAR": {
        "name_fa": "ریال قطر", "name_en": "Qatari Riyal", "flag": "🇶🇦", "kind": "fiat",
        "tgju": "price_qar",
        "aliases": ("ریال قطر", "qar", "qatari riyal"),
    },
    "KWD": {
        "name_fa": "دینار کویت", "name_en": "Kuwaiti Dinar", "flag": "🇰🇼", "kind": "fiat",
        "tgju": "price_kwd",
        "aliases": ("دینار کویت", "kwd", "kuwaiti dinar"),
    },
    "OMR": {
        "name_fa": "ریال عمان", "name_en": "Omani Rial", "flag": "🇴🇲", "kind": "fiat",
        "tgju": "price_omr",
        "aliases": ("ریال عمان", "omr", "omani rial"),
    },
    "BHD": {
        "name_fa": "دینار بحرین", "name_en": "Bahraini Dinar", "flag": "🇧🇭", "kind": "fiat",
        "tgju": "price_bhd",
        "aliases": ("دینار بحرین", "bhd", "bahraini dinar"),
    },
    "RUB": {
        "name_fa": "روبل روسیه", "name_en": "Russian Ruble", "flag": "🇷🇺", "kind": "fiat",
        "tgju": "price_rub",
        "aliases": ("روبل", "روبل روسیه", "rub", "ruble", "russian ruble"),
    },
    "KRW": {
        "name_fa": "وون کره جنوبی", "name_en": "South Korean Won", "flag": "🇰🇷", "kind": "fiat",
        "aliases": ("وون", "وون کره", "وون کره جنوبی", "krw", "won", "korean won"),
    },
    "INR": {
        "name_fa": "روپیه هند", "name_en": "Indian Rupee", "flag": "🇮🇳", "kind": "fiat",
        "tgju": "price_inr",
        "aliases": ("روپیه", "روپیه هند", "inr", "indian rupee", "rupee"),
    },
    "PKR": {
        "name_fa": "روپیه پاکستان", "name_en": "Pakistani Rupee", "flag": "🇵🇰", "kind": "fiat",
        "tgju": "price_pkr",
        "aliases": ("روپیه پاکستان", "pkr", "pakistani rupee"),
    },
    "AFN": {
        "name_fa": "افغانی", "name_en": "Afghan Afghani", "flag": "🇦🇫", "kind": "fiat",
        "tgju": "price_afn",
        "aliases": ("افغانی", "افغان", "afn", "afghani"),
    },
    "SEK": {
        "name_fa": "کرون سوئد", "name_en": "Swedish Krona", "flag": "🇸🇪", "kind": "fiat",
        "tgju": "price_sek",
        "aliases": ("کرون سوئد", "کرون", "sek", "swedish krona"),
    },
    "NOK": {
        "name_fa": "کرون نروژ", "name_en": "Norwegian Krone", "flag": "🇳🇴", "kind": "fiat",
        "tgju": "price_nok",
        "aliases": ("کرون نروژ", "nok", "norwegian krone"),
    },
    "DKK": {
        "name_fa": "کرون دانمارک", "name_en": "Danish Krone", "flag": "🇩🇰", "kind": "fiat",
        "tgju": "price_dkk",
        "aliases": ("کرون دانمارک", "dkk", "danish krone"),
    },
    "PLN": {
        "name_fa": "زلوتی لهستان", "name_en": "Polish Zloty", "flag": "🇵🇱", "kind": "fiat",
        "aliases": ("زلوتی", "زلوتی لهستان", "pln", "zloty"),
    },
    "MYR": {
        "name_fa": "رینگیت مالزی", "name_en": "Malaysian Ringgit", "flag": "🇲🇾", "kind": "fiat",
        "tgju": "price_myr",
        "aliases": ("رینگیت", "رینگیت مالزی", "myr", "ringgit"),
    },
    "THB": {
        "name_fa": "بات تایلند", "name_en": "Thai Baht", "flag": "🇹🇭", "kind": "fiat",
        "tgju": "price_thb",
        "aliases": ("بات", "بات تایلند", "thb", "baht", "thai baht"),
    },
    "SGD": {
        "name_fa": "دلار سنگاپور", "name_en": "Singapore Dollar", "flag": "🇸🇬", "kind": "fiat",
        "tgju": "price_sgd",
        "aliases": ("دلار سنگاپور", "sgd", "singapore dollar"),
    },
    "HKD": {
        "name_fa": "دلار هنگ‌کنگ", "name_en": "Hong Kong Dollar", "flag": "🇭🇰", "kind": "fiat",
        "tgju": "price_hkd",
        "aliases": ("دلار هنگ کنگ", "دلار هنگ‌کنگ", "hkd", "hong kong dollar"),
    },
    "NZD": {
        "name_fa": "دلار نیوزیلند", "name_en": "New Zealand Dollar", "flag": "🇳🇿", "kind": "fiat",
        "tgju": "price_nzd",
        "aliases": ("دلار نیوزیلند", "nzd", "new zealand dollar"),
    },
    "AZN": {
        "name_fa": "منات آذربایجان", "name_en": "Azerbaijani Manat", "flag": "🇦🇿", "kind": "fiat",
        "tgju": "price_azn",
        "aliases": ("منات", "منات آذربایجان", "azn", "manat"),
    },
    "AMD": {
        "name_fa": "درام ارمنستان", "name_en": "Armenian Dram", "flag": "🇦🇲", "kind": "fiat",
        "tgju": "price_amd",
        "aliases": ("درام", "درام ارمنستان", "amd", "dram"),
    },
    "GEL": {
        "name_fa": "لاری گرجستان", "name_en": "Georgian Lari", "flag": "🇬🇪", "kind": "fiat",
        "tgju": "price_gel",
        "aliases": ("لاری", "لاری گرجستان", "gel", "lari"),
    },
    "EGP": {
        "name_fa": "پوند مصر", "name_en": "Egyptian Pound", "flag": "🇪🇬", "kind": "fiat",
        "aliases": ("پوند مصر", "egp", "egyptian pound"),
    },
    "BRL": {
        "name_fa": "رئال برزیل", "name_en": "Brazilian Real", "flag": "🇧🇷", "kind": "fiat",
        "aliases": ("رئال برزیل", "brl", "brazilian real"),
    },
    "MXN": {
        "name_fa": "پزو مکزیک", "name_en": "Mexican Peso", "flag": "🇲🇽", "kind": "fiat",
        "aliases": ("پزو مکزیک", "پزو", "mxn", "mexican peso"),
    },
    "ZAR": {
        "name_fa": "رند آفریقای جنوبی", "name_en": "South African Rand", "flag": "🇿🇦", "kind": "fiat",
        "aliases": ("رند", "رند آفریقای جنوبی", "zar", "rand"),
    },
    "UAH": {
        "name_fa": "گریونا اوکراین", "name_en": "Ukrainian Hryvnia", "flag": "🇺🇦", "kind": "fiat",
        "aliases": ("گریونا", "uah", "hryvnia"),
    },
    "TJS": {
        "name_fa": "سامانی تاجیکستان", "name_en": "Tajikistani Somoni", "flag": "🇹🇯", "kind": "fiat",
        "aliases": ("سامانی", "tjs", "somoni"),
    },
    "UZS": {
        "name_fa": "سوم ازبکستان", "name_en": "Uzbekistani Som", "flag": "🇺🇿", "kind": "fiat",
        "aliases": ("سوم ازبکستان", "uzs"),
    },
    "KZT": {
        "name_fa": "تنگه قزاقستان", "name_en": "Kazakhstani Tenge", "flag": "🇰🇿", "kind": "fiat",
        "aliases": ("تنگه", "تنگه قزاقستان", "kzt", "tenge"),
    },
    "SYP": {
        "name_fa": "لیر سوریه", "name_en": "Syrian Pound", "flag": "🇸🇾", "kind": "fiat",
        "tgju": "price_syp",
        "aliases": ("لیر سوریه", "syp", "syrian pound"),
    },
    "JOD": {
        "name_fa": "دینار اردن", "name_en": "Jordanian Dinar", "flag": "🇯🇴", "kind": "fiat",
        "aliases": ("دینار اردن", "jod", "jordanian dinar"),
    },

    # --- Gold, Coins & Silver ---
    "GOLD_18": {
        "name_fa": "طلای ۱۸ عیار (هر گرم)", "name_en": "18K Gold (gram)", "flag": "🥇", "kind": "metal",
        "tgju": "geram18",
        "aliases": ("طلا", "طلا ۱۸", "طلای ۱۸", "طلا 18", "طلای 18", "طلا ۱۸ عیار", "طلای ۱۸ عیار",
                    "طلا 18 عیار", "طلای 18 عیار", "گرم طلا", "gold", "gold 18k", "18k gold"),
    },
    "GOLD_24": {
        "name_fa": "طلای ۲۴ عیار (هر گرم)", "name_en": "24K Gold (gram)", "flag": "🥇", "kind": "metal",
        "tgju": "geram24",
        "aliases": ("طلا ۲۴", "طلای ۲۴", "طلا 24", "طلای 24", "طلا ۲۴ عیار", "طلای ۲۴ عیار",
                    "طلا 24 عیار", "طلای 24 عیار", "gold 24k", "24k gold"),
    },
    "GOLD_MESGHAL": {
        "name_fa": "مثقال طلا", "name_en": "Gold Mesghal", "flag": "⚖️", "kind": "metal",
        "tgju": "mesghal",
        "aliases": ("مثقال طلا", "مثقال", "مظنه طلا", "مظنه", "mesghal"),
    },
    "GOLD_OUNCE": {
        "name_fa": "انس جهانی طلا", "name_en": "Gold Ounce (XAU)", "flag": "🏅", "kind": "metal_usd",
        "tgju": "ons",
        "aliases": ("انس طلا", "اونس طلا", "انس", "اونس", "xau", "gold ounce", "ons"),
    },
    "SILVER": {
        "name_fa": "نقره (هر گرم / انس)", "name_en": "Silver (XAG)", "flag": "🥈", "kind": "metal",
        "tgju": "silver_999",
        "tgju_usd": "silver",
        "aliases": ("نقره", "گرم نقره", "انس نقره", "اونس نقره", "silver", "xag"),
    },
    "COIN_EMAMI": {
        "name_fa": "سکه امامی", "name_en": "Emami Gold Coin", "flag": "🪙", "kind": "metal",
        "tgju": "sekee",
        "aliases": ("سکه", "سکه امامی", "سکه تمام", "امامی", "سکه طرح جدید", "emami coin", "sekke"),
    },
    "COIN_BAHAR": {
        "name_fa": "سکه بهار آزادی", "name_en": "Bahar Azadi Coin", "flag": "🪙", "kind": "metal",
        "tgju": "sekeb",
        "aliases": ("سکه بهار آزادی", "بهار آزادی", "سکه بهار", "طرح قدیم", "سکه طرح قدیم"),
    },
    "COIN_NIM": {
        "name_fa": "نیم سکه", "name_en": "Half Gold Coin", "flag": "🪙", "kind": "metal",
        "tgju": "nim",
        "aliases": ("نیم سکه", "نیم‌سکه", "سکه نیم"),
    },
    "COIN_ROB": {
        "name_fa": "ربع سکه", "name_en": "Quarter Gold Coin", "flag": "🪙", "kind": "metal",
        "tgju": "rob",
        "aliases": ("ربع سکه", "ربع‌سکه", "سکه ربع"),
    },
    "COIN_GERAMI": {
        "name_fa": "سکه گرمی", "name_en": "1g Gold Coin", "flag": "🪙", "kind": "metal",
        "tgju": "gerami",
        "aliases": ("سکه گرمی", "گرمی"),
    },

    # --- Cryptocurrencies ---
    "USDT": {
        "name_fa": "تتر", "name_en": "Tether (USDT)", "flag": "💵", "kind": "crypto",
        "nobitex": "usdt", "coingecko": "tether", "tgju": "crypto-tether-irr",
        "aliases": ("تتر", "usdt", "tether"),
    },
    "BTC": {
        "name_fa": "بیت‌کوین", "name_en": "Bitcoin", "flag": "₿", "kind": "crypto",
        "nobitex": "btc", "coingecko": "bitcoin",
        "aliases": ("بیت کوین", "بیت‌کوین", "بیتکوین", "btc", "bitcoin"),
    },
    "ETH": {
        "name_fa": "اتریوم", "name_en": "Ethereum", "flag": "💠", "kind": "crypto",
        "nobitex": "eth", "coingecko": "ethereum",
        "aliases": ("اتریوم", "اتریم", "eth", "ethereum"),
    },
    "TON": {
        "name_fa": "تون‌کوین", "name_en": "Toncoin", "flag": "💎", "kind": "crypto",
        "nobitex": "ton", "coingecko": "the-open-network",
        "aliases": ("تون", "تون کوین", "تون‌کوین", "ton", "toncoin"),
    },
    "SOL": {
        "name_fa": "سولانا", "name_en": "Solana", "flag": "◎", "kind": "crypto",
        "nobitex": "sol", "coingecko": "solana",
        "aliases": ("سولانا", "sol", "solana"),
    },
    "BNB": {
        "name_fa": "بی‌ان‌بی", "name_en": "BNB", "flag": "🟡", "kind": "crypto",
        "nobitex": "bnb", "coingecko": "binancecoin",
        "aliases": ("بی ان بی", "بی‌ان‌بی", "بایننس کوین", "bnb"),
    },
    "TRX": {
        "name_fa": "ترون", "name_en": "TRON", "flag": "🔺", "kind": "crypto",
        "nobitex": "trx", "coingecko": "tron",
        "aliases": ("ترون", "trx", "tron"),
    },
    "XRP": {
        "name_fa": "ریپل", "name_en": "XRP", "flag": "💧", "kind": "crypto",
        "nobitex": "xrp", "coingecko": "ripple",
        "aliases": ("ریپل", "xrp", "ripple"),
    },
    "DOGE": {
        "name_fa": "دوج‌کوین", "name_en": "Dogecoin", "flag": "🐕", "kind": "crypto",
        "nobitex": "doge", "coingecko": "dogecoin",
        "aliases": ("دوج", "دوج کوین", "دوج‌کوین", "doge", "dogecoin"),
    },
    "ADA": {
        "name_fa": "کاردانو", "name_en": "Cardano", "flag": "🔵", "kind": "crypto",
        "nobitex": "ada", "coingecko": "cardano",
        "aliases": ("کاردانو", "ada", "cardano"),
    },
    "LTC": {
        "name_fa": "لایت‌کوین", "name_en": "Litecoin", "flag": "🪙", "kind": "crypto",
        "nobitex": "ltc", "coingecko": "litecoin",
        "aliases": ("لایت کوین", "لایت‌کوین", "ltc", "litecoin"),
    },
    "NOT": {
        "name_fa": "نات‌کوین", "name_en": "Notcoin", "flag": "⚡", "kind": "crypto",
        "nobitex": "not", "coingecko": "notcoin",
        "aliases": ("نات کوین", "نات‌کوین", "ناتکوین", "notcoin"),
    },
    "SHIB": {
        "name_fa": "شیبا", "name_en": "Shiba Inu", "flag": "🐶", "kind": "crypto",
        "nobitex": "shib", "coingecko": "shiba-inu",
        "aliases": ("شیبا", "شیبا اینو", "shib", "shiba"),
    },
    "SUI": {
        "name_fa": "سویی", "name_en": "Sui", "flag": "🌊", "kind": "crypto",
        "nobitex": "sui", "coingecko": "sui",
        "aliases": ("سویی", "sui"),
    },
    "PEPE": {
        "name_fa": "پپه", "name_en": "Pepe", "flag": "🐸", "kind": "crypto",
        "nobitex": "pepe", "coingecko": "pepe",
        "aliases": ("پپه", "pepe"),
    },
    "LINK": {
        "name_fa": "چین‌لینک", "name_en": "Chainlink", "flag": "🔗", "kind": "crypto",
        "nobitex": "link", "coingecko": "chainlink",
        "aliases": ("چین لینک", "چین‌لینک", "chainlink"),
    },
    "AVAX": {
        "name_fa": "آوالانچ", "name_en": "Avalanche", "flag": "🔺", "kind": "crypto",
        "nobitex": "avax", "coingecko": "avalanche-2",
        "aliases": ("آوالانچ", "avax", "avalanche"),
    },
    "DOT": {
        "name_fa": "پولکادات", "name_en": "Polkadot", "flag": "⚪", "kind": "crypto",
        "nobitex": "dot", "coingecko": "polkadot",
        "aliases": ("پولکادات", "polkadot"),
    },
}


def _norm_key(s: str) -> str:
    s = str(s or "").translate(_PERSIAN_ARABIC_DIGITS)
    s = s.replace("\u200c", " ").replace("ي", "ی").replace("ك", "ک").replace("ة", "ه")
    s = re.sub(r"\s+", " ", s).strip().lower()
    return s


# Pre-build alias lookup table (longest aliases matched cleanly)
_ALIAS_TO_CODE: dict[str, str] = {}
for _code, _meta in ASSETS.items():
    _ALIAS_TO_CODE[_norm_key(_code)] = _code
    for _al in _meta.get("aliases", ()):
        _ALIAS_TO_CODE[_norm_key(_al)] = _code


def resolve_asset_code(raw: str) -> str | None:
    """Resolve Persian/English asset name, symbol, or ISO code to canonical code."""
    key = _norm_key(raw)
    if not key:
        return None
    if key in _ALIAS_TO_CODE:
        return _ALIAS_TO_CODE[key]
    # Strip trailing plural 's' for English names (e.g. "dollars", "euros", "yuans")
    if key.endswith("s") and key[:-1] in _ALIAS_TO_CODE:
        return _ALIAS_TO_CODE[key[:-1]]
    return None


def _parse_number(raw: str) -> float | None:
    s = str(raw or "").translate(_PERSIAN_ARABIC_DIGITS).replace(",", "").replace(" ", "").strip()
    if not s:
        return None
    try:
        val = float(s)
        if val <= 0 or val > 1e15:
            return None
        return val
    except ValueError:
        return None


_NUM_TOKEN_RE = r"[0-9۰-۹٠-٩]+(?:[.,٬،][0-9۰-۹٠-٩]+)?"
_LEADING_FILLER_RE = re.compile(
    r"^(?:(?:نرخ|قیمت|ارزش|تبدیل|محاسبه|rate|price|convert)\s+)+",
    re.IGNORECASE,
)
_TRAILING_FILLER_RE = re.compile(
    r"(?:\s+(?:الان|امروز|چنده|چقدره|چقدر\s*میشه|چقدر\s*است|چند\s*است|چند\s*میشه|تومان\s*است|تومن\s*میشه|today|now|price|rate))*\s*[?؟!.]*$",
    re.IGNORECASE,
)
_SYMBOL_AMOUNT_RE = re.compile(rf"^([$€£¥₺])\s*({_NUM_TOKEN_RE})$|^({_NUM_TOKEN_RE})\s*([$€£¥₺])$")
_CONVERSION_SPLIT_RE = re.compile(r"\s+(?:به|در|to|in)\s+", re.IGNORECASE)
_AMT_FIRST_RE = re.compile(rf"^({_NUM_TOKEN_RE})\s+(.+)$")
_AMT_LAST_RE = re.compile(rf"^(.+?)\s+({_NUM_TOKEN_RE})$")


def parse_rate_query(text: str) -> dict | None:
    """Parse a natural Persian or English currency/gold/crypto rate query.

    Returns `{amount: float, source: str, target: str | None}` or `None` if
    the text is ordinary conversation (never false-triggers on long sentences).
    """
    if not text:
        return None
    raw = str(text).strip()
    if not raw or len(raw) > 80 or "\n" in raw or raw.startswith("/"):
        return None

    # Normalize & strip optional polite wrappers ("قیمت دلار چنده؟" -> "دلار")
    cleaned = _norm_key(raw)
    cleaned = _LEADING_FILLER_RE.sub("", cleaned).strip()
    cleaned = _TRAILING_FILLER_RE.sub("", cleaned).strip()
    if not cleaned:
        return None

    # Handle attached currency symbol: "$23" or "23$"
    sm = _SYMBOL_AMOUNT_RE.match(cleaned)
    if sm:
        sym = sm.group(1) or sm.group(4)
        num_s = sm.group(2) or sm.group(3)
        code = resolve_asset_code(sym)
        amt = _parse_number(num_s)
        if code and amt is not None:
            return {"amount": amt, "source": code, "target": None}

    # Handle explicit conversion: "<amount> <src> به/to <dst>" or "<src> به/to <dst>"
    parts = _CONVERSION_SPLIT_RE.split(cleaned, maxsplit=1)
    target_code = None
    left = cleaned
    if len(parts) == 2:
        dst_candidate = resolve_asset_code(parts[1])
        if dst_candidate:
            target_code = dst_candidate
            left = parts[0].strip()

    # Check exact single asset name (e.g. "دلار", "یوان چین", "chinese yuan", "سکه امامی")
    direct = resolve_asset_code(left)
    if direct:
        # Don't trigger on bare "تومان" alone without target
        if direct == "IRT" and target_code is None:
            return None
        return {"amount": 1.0, "source": direct, "target": target_code}

    # Check "<amount> <asset>" (e.g. "23 دلار", "100 cny", "2.5 مثقال طلا")
    m1 = _AMT_FIRST_RE.match(left)
    if m1:
        amt = _parse_number(m1.group(1))
        code = resolve_asset_code(m1.group(2))
        if amt is not None and code:
            if code == "IRT" and target_code is None:
                return None
            return {"amount": amt, "source": code, "target": target_code}

    # Check "<asset> <amount>" (e.g. "دلار 23", "cny 500")
    m2 = _AMT_LAST_RE.match(left)
    if m2:
        code = resolve_asset_code(m2.group(1))
        amt = _parse_number(m2.group(2))
        if amt is not None and code:
            if code == "IRT" and target_code is None:
                return None
            return {"amount": amt, "source": code, "target": target_code}

    return None


# =========================
# Cached Live Data Fetchers
# =========================
def _cache_get(key: str):
    now = time.time()
    with _cache_lock:
        entry = _cache_store.get(key)
        if entry and entry[1] > now:
            return entry[0]
    return None


def _cache_set(key: str, value, ttl: float = _CACHE_TTL):
    with _cache_lock:
        _cache_store[key] = (value, time.time() + ttl)


def clear_rates_cache():
    with _cache_lock:
        _cache_store.clear()


def _parse_float_clean(val) -> float | None:
    if val is None:
        return None
    s = str(val).replace(",", "").strip()
    try:
        v = float(s)
        return v if v > 0 else None
    except ValueError:
        return None


def _fetch_tgju_current() -> dict:
    """Fetch TGJU live JSON (`current` section). Cached 90s."""
    cached = _cache_get("tgju")
    if cached is not None:
        return cached
    try:
        r = HTTP.get(
            "https://call1.tgju.org/ajax.json",
            headers={"User-Agent": "Mozilla/5.0", "Accept": "application/json"},
            timeout=8,
        )
        if r.status_code == 200:
            data = r.json()
            cur = data.get("current") if isinstance(data, dict) else None
            if isinstance(cur, dict) and cur:
                _cache_set("tgju", cur)
                return cur
    except Exception:
        log.debug("TGJU rates fetch failed", exc_info=True)
    return {}


def _fetch_nobitex_stats() -> dict:
    """Fetch Nobitex public market stats (USDT-IRT + crypto pairs).
    Cached 90s on success; negative-cached 180s on failure so foreign hosts
    (where Nobitex may be geo-blocked) never stall repeated queries."""
    cached = _cache_get("nobitex")
    if cached is not None:
        return cached
    try:
        r = HTTP.get(
            "https://api.nobitex.ir/market/stats",
            headers={"User-Agent": "Mozilla/5.0", "Accept": "application/json"},
            timeout=4,
        )
        if r.status_code == 200:
            data = r.json()
            stats = data.get("stats") if isinstance(data, dict) else None
            if isinstance(stats, dict) and stats:
                _cache_set("nobitex", stats, ttl=90.0)
                return stats
    except Exception:
        log.debug("Nobitex market stats fetch failed", exc_info=True)
    _cache_set("nobitex", {}, ttl=180.0)
    return {}


def _fetch_fx_usd_rates() -> dict[str, float]:
    """Fetch global USD -> currency FX table (160+ world currencies). Cached 10 min."""
    cached = _cache_get("fx_usd")
    if cached is not None:
        return cached
    try:
        r = HTTP.get("https://open.er-api.com/v6/latest/USD", timeout=8)
        if r.status_code == 200:
            data = r.json()
            rates = data.get("rates") if isinstance(data, dict) else None
            if isinstance(rates, dict) and rates:
                clean = {str(k).upper(): float(v) for k, v in rates.items() if _parse_float_clean(v)}
                _cache_set("fx_usd", clean, ttl=600.0)
                return clean
    except Exception:
        log.debug("FX USD rates fetch failed", exc_info=True)
    return {}


def _fetch_coingecko_usd(cg_id: str) -> tuple[float | None, float | None]:
    """Fallback single-coin USD price + 24h change from CoinGecko."""
    ckey = f"cg:{cg_id}"
    cached = _cache_get(ckey)
    if cached is not None:
        return cached
    try:
        r = HTTP.get(
            "https://api.coingecko.com/api/v3/simple/price",
            params={"ids": cg_id, "vs_currencies": "usd", "include_24hr_change": "true"},
            timeout=8,
        )
        if r.status_code == 200:
            item = (r.json() or {}).get(cg_id) or {}
            usd = _parse_float_clean(item.get("usd"))
            chg = item.get("usd_24h_change")
            chg_f = float(chg) if chg is not None else None
            if usd:
                _cache_set(ckey, (usd, chg_f), ttl=90.0)
                return usd, chg_f
    except Exception:
        log.debug("CoinGecko fetch failed for %s", cg_id, exc_info=True)
    return None, None


def _tgju_item_toman(tgju: dict, key: str, unit: float = 1.0) -> tuple[float | None, float | None]:
    """Return `(price_toman, change_pct)` from a TGJU Rial entry.
    `unit` divides multi-unit TGJU quotes (e.g., `price_jpy` is quoted per 100 JPY)."""
    item = tgju.get(key)
    if not isinstance(item, dict):
        return None, None
    rial = _parse_float_clean(item.get("p"))
    if not rial:
        return None, None
    divisor = 10.0 * (float(unit) if unit and unit > 0 else 1.0)
    toman = rial / divisor
    dp = item.get("dp")
    dt = str(item.get("dt") or "").lower()
    chg = None
    if dp is not None:
        try:
            chg = float(str(dp).replace(",", "").strip())
            if dt == "low" and chg > 0:
                chg = -chg
        except ValueError:
            chg = None
    return toman, chg


def _tgju_item_raw(tgju: dict, key: str) -> tuple[float | None, float | None]:
    """Return `(raw_usd_price, change_pct)` for USD-denominated TGJU items like `ons` / `silver`."""
    item = tgju.get(key)
    if not isinstance(item, dict):
        return None, None
    val = _parse_float_clean(item.get("p"))
    if not val:
        return None, None
    dp = item.get("dp")
    dt = str(item.get("dt") or "").lower()
    chg = None
    if dp is not None:
        try:
            chg = float(str(dp).replace(",", "").strip())
            if dt == "low" and chg > 0:
                chg = -chg
        except ValueError:
            chg = None
    return val, chg


def _resolve_usd_toman(tgju: dict, nobitex: dict) -> float | None:
    """Resolve Iran's live USD rate in Toman (TGJU free-market USD -> Nobitex USDT fallback)."""
    toman, _ = _tgju_item_toman(tgju, "price_dollar_rl")
    if toman:
        return toman
    usdt_rls = nobitex.get("usdt-rls")
    if isinstance(usdt_rls, dict):
        rial = _parse_float_clean(usdt_rls.get("latest"))
        if rial:
            return rial / 10.0
    return None


def _tgju_item_hl_toman(tgju: dict, key: str, unit: float = 1.0) -> tuple[float | None, float | None]:
    """Return `(high_toman, low_toman)` from a TGJU Rial entry when available."""
    item = tgju.get(key)
    if not isinstance(item, dict):
        return None, None
    divisor = 10.0 * (float(unit) if unit and unit > 0 else 1.0)
    h = _parse_float_clean(item.get("h"))
    l = _parse_float_clean(item.get("l"))
    return (h / divisor if h else None), (l / divisor if l else None)


def get_asset_price(code: str) -> dict | None:
    """Resolve live price for canonical asset `code`.

    Returns `{code, name_fa, name_en, flag, kind, toman, usd, high_toman, low_toman, change_pct, source}`
    or None if all sources failed.
    """
    meta = ASSETS.get(code)
    if not meta:
        return None

    tgju = _fetch_tgju_current()
    kind = meta["kind"]
    # Only hit Nobitex when needed (crypto queries or when TGJU USD is unavailable)
    tgju_usd_toman, _ = _tgju_item_toman(tgju, "price_dollar_rl")
    nobitex = _fetch_nobitex_stats() if (kind == "crypto" or not tgju_usd_toman) else {}
    usd_toman = tgju_usd_toman or _resolve_usd_toman(tgju, nobitex)
    toman = None
    usd = None
    high_toman = None
    low_toman = None
    change_pct = None
    source = ""

    if kind == "toman":
        toman = 1.0
        usd = (1.0 / usd_toman) if usd_toman else None
        source = "پایه تومان"

    elif kind == "fiat":
        if code == "USD":
            toman, change_pct = _tgju_item_toman(tgju, "price_dollar_rl")
            high_toman, low_toman = _tgju_item_hl_toman(tgju, "price_dollar_rl")
            usd = 1.0
            if toman:
                source = "بازار آزاد (TGJU)"
            elif usd_toman:
                toman = usd_toman
                source = "نرخ تتر (نوبیتکس)"
        else:
            tgju_key = meta.get("tgju")
            tgju_unit = float(meta.get("tgju_unit") or 1.0)
            if tgju_key:
                toman, change_pct = _tgju_item_toman(tgju, tgju_key, unit=tgju_unit)
                high_toman, low_toman = _tgju_item_hl_toman(tgju, tgju_key, unit=tgju_unit)
                if toman:
                    source = "بازار آزاد (TGJU)"
            fx = _fetch_fx_usd_rates()
            fx_rate = fx.get(code)
            if fx_rate and fx_rate > 0:
                usd = 1.0 / fx_rate
                if toman is None and usd_toman:
                    toman = usd * usd_toman
                    source = "نرخ جهانی + بازار آزاد"
                elif toman and usd_toman and tgju_unit == 1.0:
                    # Auto-guard against undocumented TGJU 10x / 100x / 1000x unit quotes
                    expected_toman = usd * usd_toman
                    if expected_toman > 0:
                        ratio = toman / expected_toman
                        for factor in (1000.0, 100.0, 10.0):
                            if 0.75 * factor <= ratio <= 1.35 * factor:
                                toman /= factor
                                if high_toman:
                                    high_toman /= factor
                                if low_toman:
                                    low_toman /= factor
                                break
            elif toman and usd_toman:
                usd = toman / usd_toman

    elif kind == "crypto":
        nb_sym = meta.get("nobitex")
        if nb_sym:
            pair_rls = nobitex.get(f"{nb_sym}-rls")
            pair_usdt = nobitex.get(f"{nb_sym}-usdt")
            if isinstance(pair_rls, dict):
                rial = _parse_float_clean(pair_rls.get("latest"))
                if rial:
                    toman = rial / 10.0
                    source = "نوبیتکس"
                dh = _parse_float_clean(pair_rls.get("dayHigh"))
                dl = _parse_float_clean(pair_rls.get("dayLow"))
                if dh:
                    high_toman = dh / 10.0
                if dl:
                    low_toman = dl / 10.0
                if pair_rls.get("dayChange") is not None:
                    try:
                        change_pct = float(pair_rls["dayChange"])
                    except ValueError:
                        pass
            if code == "USDT":
                usd = 1.0
            elif isinstance(pair_usdt, dict):
                u = _parse_float_clean(pair_usdt.get("latest"))
                if u:
                    usd = u
                if change_pct is None and pair_usdt.get("dayChange") is not None:
                    try:
                        change_pct = float(pair_usdt["dayChange"])
                    except ValueError:
                        pass
        if usd is None and meta.get("coingecko"):
            cg_usd, cg_chg = _fetch_coingecko_usd(meta["coingecko"])
            if cg_usd:
                usd = cg_usd
                if change_pct is None:
                    change_pct = cg_chg
                if not source:
                    source = "CoinGecko"
        if toman is None and usd and usd_toman:
            toman = usd * usd_toman
            if not source:
                source = "قیمت جهانی"
        if usd is None and toman and usd_toman:
            usd = toman / usd_toman

    elif kind == "metal_usd":
        tgju_key = meta.get("tgju")
        if tgju_key:
            usd, change_pct = _tgju_item_raw(tgju, tgju_key)
            if usd:
                source = "انس جهانی (TGJU)"
        if usd and usd_toman:
            toman = usd * usd_toman

    elif kind == "metal":
        tgju_key = meta.get("tgju")
        if tgju_key:
            toman, change_pct = _tgju_item_toman(tgju, tgju_key)
            high_toman, low_toman = _tgju_item_hl_toman(tgju, tgju_key)
            if toman:
                source = "بازار طلای ایران (TGJU)"
        if code == "SILVER":
            usd_ons, chg_s = _tgju_item_raw(tgju, meta.get("tgju_usd", "silver"))
            if usd_ons:
                usd = usd_ons / 31.1034768  # per gram USD
                if toman is None and usd_toman:
                    toman = usd * usd_toman
                    source = "انس جهانی نقره"
                if change_pct is None:
                    change_pct = chg_s
        elif toman is None and code in ("GOLD_18", "GOLD_24", "GOLD_MESGHAL") and usd_toman:
            # Cross-estimate from global gold ounce if local TGJU key unavailable
            ons_usd, chg_o = _tgju_item_raw(tgju, "ons")
            if ons_usd:
                gram24_toman = (ons_usd / 31.1034768) * usd_toman
                if code == "GOLD_24":
                    toman = gram24_toman
                elif code == "GOLD_18":
                    toman = gram24_toman * 0.75
                elif code == "GOLD_MESGHAL":
                    toman = gram24_toman * 0.75 * 4.3318
                change_pct = chg_o
                source = "محاسبه از انس جهانی"
        if usd is None and toman and usd_toman:
            usd = toman / usd_toman

    if toman is None and usd is None:
        return None

    return {
        "code": code,
        "name_fa": meta["name_fa"],
        "name_en": meta["name_en"],
        "flag": meta["flag"],
        "kind": kind,
        "toman": toman,
        "usd": usd,
        "high_toman": high_toman,
        "low_toman": low_toman,
        "change_pct": change_pct,
        "source": source,
    }


def _fmt_toman(val: float) -> str:
    if val >= 100:
        return to_fa_digits(f"{round(val):,}")
    if val >= 1:
        return to_fa_digits(f"{val:,.2f}".rstrip("0").rstrip("."))
    return to_fa_digits(f"{val:,.4f}".rstrip("0").rstrip("."))


def _fmt_usd(val: float) -> str:
    if val >= 100:
        return f"${val:,.2f}"
    if val >= 1:
        return f"${val:,.3f}".rstrip("0").rstrip(".")
    return f"${val:,.6f}".rstrip("0").rstrip(".")


def _fmt_amount(val: float) -> str:
    if float(val).is_integer():
        return to_fa_digits(f"{int(val):,}")
    return to_fa_digits(f"{val:,.4f}".rstrip("0").rstrip("."))


def format_rate_response(query: dict) -> str | None:
    """Resolve live rates and render a crisp Persian Telegram card."""
    src = get_asset_price(query["source"])
    if not src:
        return None

    amount = float(query.get("amount") or 1.0)
    target_code = query.get("target")
    now = iran_now()
    jy, jm, jd = gregorian_to_jalali(now.year, now.month, now.day)
    stamp = to_fa_digits(f"{jy:04d}/{jm:02d}/{jd:02d} · {now.strftime('%H:%M')}")

    chg = src.get("change_pct")
    chg_str = ""
    if chg is not None:
        icon = "🟢" if chg > 0 else ("🔴" if chg < 0 else "⚪")
        sign = "+" if chg > 0 else ""
        chg_str = f"  {icon} `{sign}{chg:.2f}%`"

    lines = [
        f"{src['flag']} **{src['name_fa']}** (`{src['code']}`){chg_str}",
        "━━━━━━━━━━━━━━━",
    ]

    # Cross-currency conversion mode (e.g. "23 دلار به یورو" or "5000000 تومان به دلار")
    if target_code and target_code != src["code"]:
        dst = get_asset_price(target_code)
        if dst and src.get("toman") and dst.get("toman"):
            converted = (amount * src["toman"]) / dst["toman"]
            lines.append(
                f"🔄 **{_fmt_amount(amount)} {src['name_fa']}** ≈ "
                f"**{_fmt_toman(converted)} {dst['name_fa']}**"
            )
            if src["code"] != "IRT" and dst["code"] != "IRT":
                total_toman = amount * src["toman"]
                lines.append(f"💰 معادل تومانی: **{_fmt_toman(total_toman)} تومان**")
            if src["code"] != "IRT":
                lines.append(f"• نرخ هر ۱ {src['name_fa']}: `{_fmt_toman(src['toman'])}` تومان")
            if dst["code"] != "IRT":
                lines.append(f"• نرخ هر ۱ {dst['name_fa']}: `{_fmt_toman(dst['toman'])}` تومان")
            lines.append(f"\n🕒 _{stamp}_")
            return "\n".join(lines)

    # Amount calculation mode (e.g. "23 دلار", "100 CNY", "2.5 مثقال طلا")
    if abs(amount - 1.0) > 1e-9:
        if src.get("toman") is not None:
            total_t = amount * src["toman"]
            lines.append(f"🧮 **{_fmt_amount(amount)} {src['name_fa']}:**")
            lines.append(f"💰 **{_fmt_toman(total_t)} تومان**")
            lines.append(f"🧾 معادل ریال: `{_fmt_toman(total_t * 10)}` ریال")
        if src.get("usd") is not None and src["code"] != "USD":
            lines.append(f"💵 معادل دلار: `{_fmt_usd(amount * src['usd'])}`")
        lines.append("")
        if src.get("toman") is not None:
            lines.append(f"• نرخ هر واحد: `{_fmt_toman(src['toman'])}` تومان")
    else:
        # Single unit price
        if src.get("toman") is not None:
            lines.append(f"💰 قیمت: **{_fmt_toman(src['toman'])} تومان**")
            lines.append(f"🧾 به ریال: `{_fmt_toman(src['toman'] * 10)}` ریال")
        if src.get("usd") is not None and src["code"] != "USD":
            lines.append(f"💵 نرخ جهانی: `{_fmt_usd(src['usd'])}`")

    footer_parts = [stamp]
    if src.get("source"):
        footer_parts.append(src["source"])
    lines.append(f"\n🕒 _{' | '.join(footer_parts)}_")
    return "\n".join(lines)


def build_rate_response_with_image(query: dict) -> tuple[str | None, bytes | None]:
    """Resolve live rate data once and return `(caption_markdown, png_bytes)`.
    `png_bytes` is a 1200x800 frosted-glass market card (or None on image error)."""
    caption = format_rate_response(query)
    if not caption:
        return None, None
    try:
        from services.rate_card import render_rate_card_png

        src = get_asset_price(query["source"])
        if not src:
            return caption, None
        target_code = query.get("target")
        dst = get_asset_price(target_code) if (target_code and target_code != src["code"]) else None
        amount = float(query.get("amount") or 1.0)
        png_bytes = render_rate_card_png(src, amount=amount, target_asset=dst)
        return caption, png_bytes
    except Exception:
        log.debug("Rate card image render failed; falling back to text card", exc_info=True)
        return caption, None
