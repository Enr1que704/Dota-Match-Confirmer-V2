"""Ready-check handling. Enter is pressed only while the Accept button is visibly on screen,
because a stray Enter anywhere else in Dota opens chat."""
from __future__ import annotations

import json
from dataclasses import dataclass
from enum import Enum
from pathlib import Path
from typing import Callable

import cv2
import numpy as np

CONFIRM_FRAMES = 2       # consecutive sightings required before acting
RETRY_SECONDS = 2.0
MAX_PRESSES = 3
DRAFT_TIMEOUT = 90.0     # no draft this long after accepting means the match fell through


class ButtonDetector:
    def __init__(self, template: np.ndarray, reference_size: tuple[int, int], threshold: float = 0.85):
        self.template = template
        self.reference_size = reference_size  # (width, height) of the calibration frame
        self.threshold = threshold

    @classmethod
    def load(cls, image: Path, meta: Path) -> "ButtonDetector":
        template = cv2.imread(str(image))
        if template is None:
            raise FileNotFoundError("No Accept template yet. Run the calibrate command first.")
        info = json.loads(meta.read_text(encoding="utf-8"))
        return cls(template, tuple(info["reference_size"]))

    def score(self, frame: np.ndarray) -> float:
        width, height = self.reference_size
        if (frame.shape[1], frame.shape[0]) != (width, height):
            frame = cv2.resize(frame, (width, height), interpolation=cv2.INTER_AREA)
        result = cv2.matchTemplate(frame, self.template, cv2.TM_CCOEFF_NORMED)
        return float(np.nan_to_num(result, posinf=0.0, neginf=0.0).max())

    def visible(self, frame: np.ndarray) -> bool:
        return self.score(frame) >= self.threshold


class Phase(Enum):
    WATCHING = "watching"
    PRESSING = "pressing"
    AWAITING_DRAFT = "awaiting_draft"
    DONE = "done"


@dataclass
class AcceptActions:
    focus: Callable[[], bool]     # True only if Dota really is the foreground window
    press_enter: Callable[[], None]
    notify: Callable[[str], None]


class AcceptWatcher:
    def __init__(self, actions: AcceptActions, dry_run: bool = True):
        self.actions = actions
        self.dry_run = dry_run
        self.phase = Phase.WATCHING
        self.seen = 0
        self.accepted_at = 0.0
        self._clear_attempts()

    def _clear_attempts(self) -> None:
        self.presses = 0
        self.last_press = -1e9
        self.gave_up = False
        self.focus_warned = False

    def draft_started(self) -> None:
        self.phase = Phase.DONE

    def tick(self, button_visible: bool, now: float) -> None:
        if self.phase is Phase.DONE:
            return
        self.seen = self.seen + 1 if button_visible else 0
        if self.phase is Phase.AWAITING_DRAFT:
            if button_visible:  # a new ready check: someone declined the last one
                self.actions.notify("Match fell through. A new ready check is up.")
                self._rearm()
            elif now - self.accepted_at > DRAFT_TIMEOUT:
                self.actions.notify("No draft started after that ready check. Watching for the next match.")
                self._rearm()
                return
        if self.phase is Phase.WATCHING and self.seen >= CONFIRM_FRAMES:
            self.phase = Phase.PRESSING
            self.actions.notify("Match found!" + (" Dry run: not pressing Enter." if self.dry_run else ""))
        if self.phase is Phase.PRESSING:
            self._pressing(button_visible, now)

    def _pressing(self, button_visible: bool, now: float) -> None:
        if not button_visible:
            self.phase = Phase.AWAITING_DRAFT
            self.accepted_at = now
            if self.dry_run:
                self.actions.notify("Dry run: the Accept button went away.")
            elif self.presses:
                self.actions.notify("Accepted. Waiting for the draft to start.")
            else:
                self.actions.notify("The Accept button went away before Enter was pressed.")
            return
        if self.dry_run or now - self.last_press < RETRY_SECONDS:
            return
        if self.presses >= MAX_PRESSES:
            if not self.gave_up:
                self.gave_up = True
                self.actions.notify("Pressed Enter 3 times and the Accept button is still showing. Please check Dota.")
            return
        self.last_press = now
        if not self.actions.focus():
            if not self.focus_warned:
                self.focus_warned = True
                self.actions.notify("Couldn't bring Dota to the front, so Enter was not pressed.")
            return
        self.actions.press_enter()
        self.presses += 1

    def _rearm(self) -> None:
        self.phase = Phase.WATCHING
        self._clear_attempts()
