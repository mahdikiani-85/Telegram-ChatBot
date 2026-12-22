"""Death Note Billiards maps and gothic cue catalog."""
from __future__ import annotations

from typing import Any, Dict, List

BILLIARDS_MAPS: Dict[str, Dict[str, Any]] = {
    "shinigami": {
        "id": "shinigami",
        "title": "تالار شینیگامی",
        "subtitle": "ماهوت آبی مهتابی با دست‌خط کهنه و قاب آهنین",
        "theme": "shinigami",
    },
    "kira": {
        "id": "kira",
        "title": "دفترچه کیرا",
        "subtitle": "مخمل زرشکی با تذهیب گوتیک و پرهای سیاه",
        "theme": "kira",
    },
    "detective": {
        "id": "detective",
        "title": "میز کارآگاه ال",
        "subtitle": "ابسیدین سرمه‌ای با نشانگر نقره‌ای کارآگاه",
        "theme": "detective",
    },
    "ryuk": {
        "id": "ryuk",
        "title": "محراب ریوک",
        "subtitle": "کاغذ پوستی دودی و برنز کهنه با هاله شمع",
        "theme": "ryuk",
    },
}

BILLIARDS_CUES: List[Dict[str, str]] = [
    {"id": "detective", "title": "کلاسیک ال"},
    {"id": "bat_cross", "title": "خفاش‌صلیب"},
    {"id": "barbed", "title": "سیم‌خاردار"},
    {"id": "lightning", "title": "صاعقه کیرا"},
    {"id": "studded", "title": "زرهی گوتیک"},
    {"id": "skull_crown", "title": "تاج شینیگامی"},
    {"id": "crystal", "title": "کریستال خونین"},
]

DEFAULT_MAP = "shinigami"


def get_billiards_map(map_id: str) -> Dict[str, Any]:
    key = str(map_id or DEFAULT_MAP).strip().lower()
    if key not in BILLIARDS_MAPS:
        raise ValueError("نقشه بیلیارد نامعتبر است")
    return BILLIARDS_MAPS[key]


def map_catalog_summary() -> List[Dict[str, str]]:
    return [
        {"id": m["id"], "title": m["title"], "subtitle": m["subtitle"]}
        for m in BILLIARDS_MAPS.values()
    ]
