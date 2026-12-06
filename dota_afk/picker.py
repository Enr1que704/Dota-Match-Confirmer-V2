"""Clicks a hero and Lock In. Refuses unless the grid layout can be trusted."""
from __future__ import annotations

import logging
import time
from typing import Callable

import cv2

from . import dota_window as dw
from .config import SORT_LABEL_PATH
from .screen import LOCK_IN_BUTTON, REFERENCE, CELL_SIZE, normalize, sort_is_attributes

log = logging.getLogger(__name__)
PARK_POINT = (1880, 1150)  # empty corner, so the hover card can't cover the grid


class Picker:
    def __init__(self, cells: dict[int, tuple[int, int]], names: dict[int, str], notify: Callable[[str], None],
                 dry_run: bool = True):
        self.cells, self.names, self.notify, self.dry_run = cells, names, notify, dry_run
        self.sort_label = cv2.imread(str(SORT_LABEL_PATH))

    def _to_screen(self, hwnd: int, point: tuple[int, int]) -> tuple[int, int]:
        width, height = dw.client_size(hwnd)
        return dw.client_to_screen(hwnd, (round(point[0] * width / REFERENCE[0]), round(point[1] * height / REFERENCE[1])))

    def park_mouse(self) -> None:
        hwnd = dw.find_window()
        if hwnd is not None and not self.dry_run:
            dw.move_mouse(*self._to_screen(hwnd, PARK_POINT))

    def pick(self, hero_id: int) -> bool:
        name = self.names.get(hero_id, str(hero_id))
        if self.dry_run:
            log.info("Dry run: would lock in %s", name)
            return True
        hwnd = dw.find_window()
        if hwnd is None or not dw.focus(hwnd) or hero_id not in self.cells:
            return False
        frame = normalize(dw.capture(hwnd))
        if frame is None or self.sort_label is None or not sort_is_attributes(frame, self.sort_label):
            self.notify("The hero grid isn't in the expected Attributes layout, so nothing was clicked.")
            return False
        x, y = self.cells[hero_id]
        dw.click(*self._to_screen(hwnd, (x + CELL_SIZE[0] // 2, y + CELL_SIZE[1] // 2)))
        time.sleep(0.25)
        dw.click(*self._to_screen(hwnd, LOCK_IN_BUTTON))
        time.sleep(0.1)
        self.park_mouse()
        return True
