"""Game registry for the unified Games Arena."""
from __future__ import annotations

from typing import Dict, List

from games.base import GameEngine, GameResult, GameSpec, IllegalAction
from games.billiards import (
    BilliardsEngine,
    billiards_queue_key,
    make_billiards,
    map_catalog_summary as billiards_maps_catalog,
    normalize_billiards,
)
from games.chess import ChessEngine, chess_queue_key, make_chess, normalize_chess
from games.connect4 import Connect4Engine, c4_queue_key, make_c4, normalize_c4
from games.hokm import HokmEngine, hokm_queue_key, make_hokm, normalize_hokm
from games.ludo import (
    LudoEngine,
    ludo_queue_key,
    make_ludo,
    map_catalog_summary as ludo_maps_catalog,
    normalize_ludo,
)
from games.snakes import (
    SnakesEngine,
    make_snakes,
    map_catalog_summary as snakes_maps_catalog,
    normalize_snakes,
    snakes_queue_key,
)
from games.xo import XOEngine, make_xo, normalize_xo, xo_queue_key

SPECS: Dict[str, GameSpec] = {
    "billiards": GameSpec(
        key="billiards",
        title="بیلیارد",
        factory=make_billiards,
        seat_options=[2],
        normalize=normalize_billiards,
        queue_key=billiards_queue_key,
        rated=True,
    ),
    "ludo": GameSpec(
        key="ludo",
        title="منچ",
        factory=make_ludo,
        seat_options=[2, 3, 4],
        normalize=normalize_ludo,
        queue_key=ludo_queue_key,
        rated=True,
    ),
    "snakes": GameSpec(
        key="snakes",
        title="مار و پله",
        factory=make_snakes,
        seat_options=[2, 3, 4],
        normalize=normalize_snakes,
        queue_key=snakes_queue_key,
        rated=True,
    ),
    "chess": GameSpec(
        key="chess",
        title="شطرنج",
        factory=make_chess,
        seat_options=[2],
        normalize=normalize_chess,
        queue_key=chess_queue_key,
        rated=True,
    ),
    "hokm": GameSpec(
        key="hokm",
        title="حکم",
        factory=make_hokm,
        seat_options=[2, 3, 4],
        normalize=normalize_hokm,
        queue_key=hokm_queue_key,
        rated=True,
    ),
    "connect4": GameSpec(
        key="connect4",
        title="چهار در ردیف",
        factory=make_c4,
        seat_options=[2],
        normalize=normalize_c4,
        queue_key=c4_queue_key,
        rated=True,
    ),
    "xo": GameSpec(
        key="xo",
        title="دوز",
        factory=make_xo,
        seat_options=[2],
        normalize=normalize_xo,
        queue_key=xo_queue_key,
        rated=True,
    ),
}

CATALOG: List[dict] = [
    {
        "key": "billiards",
        "title": "بیلیارد",
        "subtitle": "۸-بال حرفه‌ای با فیزیک واقعی، ۴ میز گوتیک و ۷ چوب",
        "players": "۲ نفره",
        "accent": "sky",
        "modes": [
            {"id": "8ball", "label": "۸-بال کلاسیک", "options": {}},
        ],
        "maps": billiards_maps_catalog(),
    },
    {
        "key": "ludo",
        "title": "منچ",
        "subtitle": "۲ تا ۴ نفره روی ۳ نقشه متفاوت (کلاسیک، گورستان، سریع)",
        "players": "۲ تا ۴ نفره",
        "accent": "amber",
        "modes": [
            {"id": "4p", "label": "۴ نفره", "options": {"mode": 4}},
            {"id": "2p", "label": "۲ نفره", "options": {"mode": 2}},
            {"id": "3p", "label": "۳ نفره", "options": {"mode": 3}},
        ],
        "maps": ludo_maps_catalog(),
    },
    {
        "key": "snakes",
        "title": "مار و پله",
        "subtitle": "۳ نقشه گوتیک با خانه‌های ویژه دث نوت (سپر، نفرین، سیب ریوک)",
        "players": "۲ تا ۴ نفره",
        "accent": "rose",
        "modes": [
            {"id": "2p", "label": "۲ نفره", "options": {"mode": 2}},
            {"id": "3p", "label": "۳ نفره", "options": {"mode": 3}},
            {"id": "4p", "label": "۴ نفره", "options": {"mode": 4}},
        ],
        "maps": snakes_maps_catalog(),
    },
    {
        "key": "chess",
        "title": "شطرنج",
        "subtitle": "کلاسیک و سرعتی با ساعت مسابقه‌ای",
        "players": "۲ نفره",
        "accent": "emerald",
        "modes": [
            {"id": "1+0", "label": "بولت ۱+۰", "options": {"tc": "1+0"}},
            {"id": "3+2", "label": "بلیتس ۳+۲", "options": {"tc": "3+2"}},
            {"id": "5+0", "label": "رپید ۵+۰", "options": {"tc": "5+0"}},
            {"id": "10+0", "label": "کلاسیک ۱۰+۰", "options": {"tc": "10+0"}},
        ],
    },
    {
        "key": "hokm",
        "title": "حکم",
        "subtitle": "۲، ۳ و ۴ نفره تیمی با هوش مصنوعی و اتاق دوستان",
        "players": "۲ تا ۴ نفره",
        "accent": "amber",
        "modes": [
            {"id": "4p", "label": "۴ نفره تیمی", "options": {"mode": 4, "target": 7}},
            {"id": "2p", "label": "۲ نفره درفت", "options": {"mode": 2, "target": 7}},
            {"id": "3p", "label": "۳ نفره آزاد", "options": {"mode": 3, "target": 7}},
        ],
    },
    {
        "key": "connect4",
        "title": "چهار در ردیف",
        "subtitle": "استراتژی سریع روی صفحه ۶×۷، سری برد",
        "players": "۲ نفره",
        "accent": "rose",
        "modes": [
            {"id": "bo3", "label": "بهترین از ۳", "options": {"need": 2}},
            {"id": "bo5", "label": "بهترین از ۵", "options": {"need": 3}},
            {"id": "single", "label": "تک‌دست", "options": {"need": 1}},
        ],
    },
    {
        "key": "xo",
        "title": "دوز",
        "subtitle": "کلاسیک و حالت بی‌نهایت بدون تساوی",
        "players": "۲ نفره",
        "accent": "sky",
        "modes": [
            {"id": "infinite", "label": "بی‌نهایت", "options": {"mode": "infinite", "need": 2}},
            {"id": "classic", "label": "کلاسیک", "options": {"mode": "classic", "need": 2}},
        ],
    },
]

__all__ = [
    "BilliardsEngine",
    "CATALOG",
    "ChessEngine",
    "Connect4Engine",
    "GameEngine",
    "GameResult",
    "GameSpec",
    "HokmEngine",
    "IllegalAction",
    "LudoEngine",
    "SPECS",
    "SnakesEngine",
    "XOEngine",
]
