"""Death Note Ludo map definitions with genuinely distinct board topologies."""
from __future__ import annotations

from typing import Any, Dict, List

LUDO_MAPS: Dict[str, Dict[str, Any]] = {
    "classic": {
        "id": "classic",
        "title": "قلعه گوتیک کلاسیک",
        "subtitle": "تخته اصیل ۴ گوشه با ۴ مهره و خانه‌های امن ستاره",
        "layout": "classic",
        "track_len": 52,
        "home_len": 5,
        "pawns_per_player": 4,
        "safe_indices": [0, 8, 13, 21, 26, 34, 39, 47],
        "special_tiles": {},
        "start_offsets_by_seats": {
            2: [0, 26],
            3: [0, 13, 26],
            4: [0, 13, 26, 39],
        },
        # Which visual quadrant (0=Red TL, 1=Green TR, 2=Gold BR, 3=Blue BL) each seat owns
        "slot_colors_by_seats": {
            2: [0, 2],
            3: [0, 1, 2],
            4: [0, 1, 2, 3],
        },
    },
    "graveyard": {
        "id": "graveyard",
        "title": "مسیر گورستان",
        "subtitle": "مسیر سنگی پرپیچ‌وخم با پورتال ارواح، جهش و تله نفرین",
        "layout": "graveyard",
        "track_len": 40,
        "home_len": 4,
        "pawns_per_player": 3,
        "safe_indices": [0, 5, 10, 15, 20, 25, 30, 35],
        "special_tiles": {
            3: {"kind": "boost", "delta": 3},
            7: {"kind": "portal", "delta": 6},
            13: {"kind": "trap", "delta": -3},
            17: {"kind": "boost", "delta": 3},
            23: {"kind": "portal", "delta": 6},
            27: {"kind": "trap", "delta": -3},
            33: {"kind": "boost", "delta": 3},
            37: {"kind": "trap", "delta": -3},
        },
        "start_offsets_by_seats": {
            2: [0, 20],
            3: [0, 10, 20],
            4: [0, 10, 20, 30],
        },
        "slot_colors_by_seats": {
            2: [0, 2],
            3: [0, 1, 2],
            4: [0, 1, 2, 3],
        },
    },
    "express": {
        "id": "express",
        "title": "تخته‌سنگ سریع کیرا",
        "subtitle": "مسیر کوتاه ۳۶ خانه‌ای با جهش سرعت برای نبردهای برق‌آسا",
        "layout": "express",
        "track_len": 36,
        "home_len": 4,
        "pawns_per_player": 3,
        "safe_indices": [0, 5, 9, 14, 18, 23, 27, 32],
        "special_tiles": {
            4: {"kind": "boost", "delta": 3},
            13: {"kind": "boost", "delta": 3},
            22: {"kind": "boost", "delta": 3},
            31: {"kind": "boost", "delta": 3},
        },
        "start_offsets_by_seats": {
            2: [0, 18],
            3: [0, 9, 18],
            4: [0, 9, 18, 27],
        },
        "slot_colors_by_seats": {
            2: [0, 2],
            3: [0, 1, 2],
            4: [0, 1, 2, 3],
        },
    },
}

DEFAULT_MAP = "classic"


def get_ludo_map(map_id: str) -> Dict[str, Any]:
    key = str(map_id or DEFAULT_MAP).strip().lower()
    if key not in LUDO_MAPS:
        raise ValueError("نقشه منچ نامعتبر است")
    return LUDO_MAPS[key]


def map_catalog_summary() -> List[Dict[str, str]]:
    return [
        {"id": m["id"], "title": m["title"], "subtitle": m["subtitle"]}
        for m in LUDO_MAPS.values()
    ]
