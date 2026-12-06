"""Reads the draft screen. Coordinates and thresholds were measured on a real 1920x1200 draft."""
from __future__ import annotations

from dataclasses import dataclass, field

import cv2
import numpy as np

REFERENCE = (1920, 1200)
COLUMNS = {"str": (35, 6), "agi": (392, 6), "int": (748, 6), "all": (1105, 4)}
CELL_X_STEP = 57
CELL_ROWS = (231, 323, 415, 507, 599, 691)
CELL_SIZE = (50, 84)
DIM_MAX_STD = 20.0      # dimmed heroes measured at 14 or less, the lowest available hero at 27

LEFT_SLOTS = (100, 238, 375, 513, 651)   # radiant
RIGHT_SLOTS = (1145, 1283, 1422, 1560, 1698)  # dire
SLOT_FILLED_MIN_STD = 30.0   # picked slots measured at 37 or more, empty at 18-20
SLOT_HOVER_MAX_STD = 17.0    # a teammate's greyed hover measured at 14-15
MIN_TEXTURED_CELLS = 40      # below this, the hero grid isn't on screen

LOCK_IN_BUTTON = (1540, 917)
SORT_LABEL_BOX = (85, 905, 370, 940)  # x0, y0, x1, y1
SORT_MATCH_MIN = 0.9
BAN_BANNER_BOX = (390, 160, 1000, 200)


def grid_cells(hero_rows: list[dict]) -> dict[int, tuple[int, int]]:
    """Heroes sit alphabetically under their attribute in the default Attributes sort."""
    groups: dict[str, list[dict]] = {}
    for row in hero_rows:
        groups.setdefault(row["primary_attr"], []).append(row)
    cells = {}
    for attr, rows in groups.items():
        left, columns = COLUMNS[attr]
        for index, row in enumerate(sorted(rows, key=lambda r: r["localized_name"].lower())):
            line, column = divmod(index, columns)
            if line < len(CELL_ROWS):
                cells[row["id"]] = (left + column * CELL_X_STEP, CELL_ROWS[line])
    return cells


def normalize(frame: np.ndarray) -> np.ndarray | None:
    """Scales to the measured layout, or returns None for a different aspect ratio."""
    height, width = frame.shape[:2]
    if abs(width / height - REFERENCE[0] / REFERENCE[1]) > 0.01:
        return None
    if (width, height) == REFERENCE:
        return frame
    return cv2.resize(frame, REFERENCE, interpolation=cv2.INTER_AREA)


def read_dimmed(frame: np.ndarray, cells: dict[int, tuple[int, int]]) -> set[int] | None:
    """Returns the unavailable heroes, or None when the grid isn't showing."""
    gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
    width, height = CELL_SIZE
    dim = set()
    for hero_id, (x, y) in cells.items():
        if float(gray[y + 4:y + height - 4, x + 4:x + width - 4].std()) < DIM_MAX_STD:
            dim.add(hero_id)
    return dim if len(cells) - len(dim) >= MIN_TEXTURED_CELLS else None


def read_slots(frame: np.ndarray, slots: tuple[int, ...]) -> list[str]:
    gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
    states = []
    for x in slots:
        spread = float(gray[8:70, x + 10:x + 120].std())
        states.append("picked" if spread >= SLOT_FILLED_MIN_STD else "hover" if spread <= SLOT_HOVER_MAX_STD else "empty")
    return states


def sort_is_attributes(frame: np.ndarray, label: np.ndarray) -> bool:
    x0, y0, x1, y1 = SORT_LABEL_BOX
    region = frame[y0 - 6:y1 + 6, x0 - 6:x1 + 6]
    result = cv2.matchTemplate(region, label, cv2.TM_CCOEFF_NORMED)
    return float(np.nan_to_num(result, posinf=0.0, neginf=0.0).max()) >= SORT_MATCH_MIN


@dataclass
class ScreenView:
    ally_picked: int = 0
    enemy_picked: int = 0
    ally_hovering: int = 0
    dimmed: set[int] = field(default_factory=set)


def ban_banner_showing(frame: np.ndarray, banner: np.ndarray) -> bool:
    x0, y0, x1, y1 = BAN_BANNER_BOX
    region = frame[y0 - 8:y1 + 8, x0 - 8:x1 + 8]
    result = cv2.matchTemplate(region, banner, cv2.TM_CCOEFF_NORMED)
    return float(np.nan_to_num(result, posinf=0.0, neginf=0.0).max()) >= SORT_MATCH_MIN


def read_view(frame: np.ndarray, cells: dict[int, tuple[int, int]], team: str,
              sort_label: np.ndarray, ban_banner: np.ndarray) -> ScreenView | None:
    """Returns None unless the hero grid is showing in the Attributes sort and picks are open.

    The sort label is the check that matters: hero models on the strategy screen have enough
    texture to pass as a grid. During a ban nomination the same grid shows, and a click there
    would nominate a ban, so that phase is treated as no view at all."""
    frame = normalize(frame)
    if frame is None or not sort_is_attributes(frame, sort_label) or ban_banner_showing(frame, ban_banner):
        return None
    dimmed = read_dimmed(frame, cells)
    if dimmed is None:
        return None
    mine, theirs = (LEFT_SLOTS, RIGHT_SLOTS) if team == "radiant" else (RIGHT_SLOTS, LEFT_SLOTS)
    allies, enemies = read_slots(frame, mine), read_slots(frame, theirs)
    return ScreenView(allies.count("picked"), enemies.count("picked"), allies.count("hover"), dimmed)
