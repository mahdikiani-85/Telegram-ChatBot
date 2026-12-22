"""Death Note Snakes & Ladders map definitions (10x10 serpentine boards)."""
from __future__ import annotations

from typing import Any, Dict, List, Tuple

# Special Death Note tiles:
#   "shield"     -> Shinigami Shield (blocks next snake bite)
#   "extra_roll" -> Shinigami Feather (bonus dice roll)
#   "curse"      -> Death Note Curse (pushes leading rival back 3 tiles, or +2 self)
#   "apple"      -> Ryuk's Apple (+3 tiles forward)

SNAKES_MAPS: Dict[str, Dict[str, Any]] = {
    "checker": {
        "id": "checker",
        "title": "شطرنجی سیب ریوک",
        "subtitle": "کلاسیک متعادل با سیب قرمز خانه ۱۰۰",
        "theme": "checker",
        "size": 10,
        "ladders": [
            (4, 25),
            (13, 46),
            (33, 49),
            (42, 63),
            (50, 69),
            (62, 81),
            (74, 92),
        ],
        "snakes": [
            (27, 5),
            (40, 3),
            (43, 18),
            (54, 31),
            (66, 45),
            (76, 58),
            (89, 53),
            (97, 78),
        ],
        "specials": {
            9: "extra_roll",
            17: "shield",
            29: "apple",
            37: "curse",
            56: "shield",
            68: "extra_roll",
            79: "curse",
            86: "apple",
        },
    },
    "parchment": {
        "id": "parchment",
        "title": "کاغذ پوستی کهنه",
        "subtitle": "نبرد پرفراز و نشیب با نردبان‌های بلند",
        "theme": "parchment",
        "size": 10,
        "ladders": [
            (3, 22),
            (8, 26),
            (20, 41),
            (28, 55),
            (44, 65),
            (52, 72),
            (71, 91),
            (80, 96),
        ],
        "snakes": [
            (24, 6),
            (35, 14),
            (48, 29),
            (59, 38),
            (67, 47),
            (78, 57),
            (88, 64),
            (95, 73),
            (99, 77),
        ],
        "specials": {
            11: "shield",
            16: "apple",
            32: "extra_roll",
            46: "curse",
            53: "shield",
            69: "apple",
            83: "extra_roll",
            93: "curse",
        },
    },
    "tower": {
        "id": "tower",
        "title": "برج پرریسک ریوک",
        "subtitle": "مارهای مرگبار و جهش‌های سرنوشت‌ساز",
        "theme": "tower",
        "size": 10,
        "ladders": [
            (5, 34),
            (15, 44),
            (23, 56),
            (39, 61),
            (51, 79),
            (64, 85),
            (72, 94),
        ],
        "snakes": [
            (21, 2),
            (36, 12),
            (49, 19),
            (58, 26),
            (68, 35),
            (77, 46),
            (87, 54),
            (93, 62),
            (98, 41),
        ],
        "specials": {
            7: "shield",
            14: "extra_roll",
            28: "curse",
            31: "apple",
            45: "shield",
            55: "extra_roll",
            66: "curse",
            75: "shield",
            84: "apple",
            91: "curse",
        },
    },
}

DEFAULT_MAP = "checker"


def get_snakes_map(map_id: str) -> Dict[str, Any]:
    key = str(map_id or DEFAULT_MAP).strip().lower()
    if key not in SNAKES_MAPS:
        raise ValueError("نقشه مار و پله نامعتبر است")
    return SNAKES_MAPS[key]


def cell_to_rc(cell: int, size: int = 10) -> Tuple[int, int]:
    """Convert 1-based cell (1..100) to (row_from_top, col_from_left)."""
    idx = max(0, min(size * size - 1, cell - 1))
    row_from_bottom = idx // size
    offset = idx % size
    col = offset if (row_from_bottom % 2 == 0) else (size - 1 - offset)
    row = (size - 1) - row_from_bottom
    return row, col


def map_catalog_summary() -> List[Dict[str, str]]:
    return [
        {"id": m["id"], "title": m["title"], "subtitle": m["subtitle"]}
        for m in SNAKES_MAPS.values()
    ]
