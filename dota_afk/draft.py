"""Draft state machine: tracks rounds and picks, sends advice, and triggers the pick."""
from __future__ import annotations

import threading
import time
from typing import Callable

from .config import ROUND_FOR_POSITION
from .matchups import Ranked, format_advice, rank
from .screen import ScreenView

HERO_SELECTION = "DOTA_GAMERULES_STATE_HERO_SELECTION"
STRATEGY_TIME = "DOTA_GAMERULES_STATE_STRATEGY_TIME"
AUTO_PICK_SECONDS = 4
LOCK_CONFIRM_SECONDS = 3
BAN_CONFIRM_TICKS = 2    # a hero must stay dim this long, with no new pick, to count as double-pick banned


def round_from_enemies(enemy_count: int) -> int:
    # Enemy picks only appear when a round ends, so the visible count identifies the round.
    return 1 if enemy_count < 2 else 2 if enemy_count < 4 else 3


class DraftTracker:
    def __init__(self, position: int, hero_ids: list[int], matchups: dict, names: dict[int, str],
                 notify: Callable[[str], None],
                 on_draft_start: Callable[[], None] = lambda: None,
                 ask: Callable[[str, list[tuple[str, str]]], None] | None = None,
                 pick: Callable[[int], bool] = lambda hero_id: False,
                 replacements: Callable[[list[int], set[int]], list[Ranked]] = lambda enemies, gone: [],
                 turbo: bool = False, expect_lock: bool = True,
                 now: Callable[[], float] = time.monotonic):
        self.my_round = 1 if turbo else ROUND_FOR_POSITION[position]
        self.turbo, self.expect_lock, self.now = turbo, expect_lock, now
        self.current_round = 0
        self.tried_at: float | None = None
        self.hero_ids, self.matchups, self.names = hero_ids, matchups, names
        self.notify, self.on_draft_start = notify, on_draft_start
        self.ask = ask or (lambda text, options: notify(text))
        self.pick, self.replacements = pick, replacements
        self.lock = threading.RLock()
        self.started = self.locked = self.finished = False
        self.team = ""
        self.remaining: int | None = None
        self.view: ScreenView | None = None
        self.baseline: set[int] | None = None
        self.allies: list[int] = []
        self.enemies: list[int] = []
        self.banned: set[int] = set()
        self.pending_age = 0
        self.last_counts = (0, 0)
        self.advice_key: tuple | None = None
        self.ranked: list[Ranked] = []
        self.prompt = 0
        self.tried: int | None = None
        self.auto_done_for: int | None = None
        self.full_notified: int | None = None

    # ---- inputs -----------------------------------------------------------------------------

    def update(self, state: dict) -> None:
        game_map = state.get("map") or {}
        if str(game_map.get("matchid")) == "0":  # demo heroes and practice, not a real match
            return
        with self.lock:
            self.team = str((state.get("player") or {}).get("team_name", "")).lower() or self.team
            game_state = game_map.get("game_state")
            if game_state == HERO_SELECTION:
                clock = game_map.get("clock_time")
                self.remaining = -clock if isinstance(clock, int) and clock < 0 else 0
                self._in_draft(state)
            elif self.started and not self.finished and game_state:
                self.finished = True
                self.notify("Draft is over" + (" and your hero is locked in." if self.locked else ".")
                            + " Return to your computer.")

    def update_screen(self, view: ScreenView) -> None:
        with self.lock:
            if not self.started or self.locked or self.finished:
                return
            self.view = view
            self._track_picks(view)
            self._evaluate()

    def choose(self, prompt: int, hero_id: int) -> None:
        """A phone reply. Replies to an older prompt are ignored."""
        with self.lock:
            if self.prompt == 0 or prompt != self.prompt or self.locked or self.finished:
                return
            current = {item.hero_id for item in self.ranked}
            if hero_id not in current:
                self.notify(f"{self.names.get(hero_id, hero_id)} is no longer available.")
                self._send_advice(force=True)
                return
            self._attempt(hero_id)

    # ---- internals --------------------------------------------------------------------------

    def _in_draft(self, state: dict) -> None:
        if not self.started:
            self.started = True
            self.on_draft_start()
            self.notify("Draft started.")
        hero_id = (state.get("hero") or {}).get("id")
        if isinstance(hero_id, int) and hero_id > 0 and not self.locked:
            self.locked = True
            self.notify(f"{self.names.get(hero_id, hero_id)} is locked in. Return to your computer.")
            return
        self._evaluate()

    def _track_picks(self, view: ScreenView) -> None:
        if self.baseline is None:
            self.baseline = set(view.dimmed)
            self.last_counts = (view.ally_picked, view.enemy_picked)
            return
        known = self.baseline | set(self.allies) | set(self.enemies) | self.banned
        new = view.dimmed - known
        allies_up = view.ally_picked - self.last_counts[0]
        enemies_up = view.enemy_picked - self.last_counts[1]
        if enemies_up > 0:
            # Both teams' choices can appear together at a reveal, so ally-only news is separated out first.
            self.enemies.extend(sorted(new))
            self.last_counts = (view.ally_picked, view.enemy_picked)
            self.pending_age = 0
        elif allies_up > 0:
            self.allies.extend(sorted(new))
            self.last_counts = (view.ally_picked, view.enemy_picked)
            self.pending_age = 0
        elif new:
            self.pending_age += 1
            if self.pending_age >= BAN_CONFIRM_TICKS:
                self.banned |= new
                self.pending_age = 0
                listed = ", ".join(self.names.get(h, str(h)) for h in sorted(new))
                self.notify(f"{listed} just became unavailable, most likely a double pick.")
        else:
            self.pending_age = 0

    def _can_pick_now(self, view: ScreenView) -> tuple[bool, int]:
        current = round_from_enemies(view.enemy_picked)
        if current < self.my_round:
            return False, current
        if not self.turbo and view.ally_picked >= current * 2:
            if self.full_notified != current:
                self.full_notified = current
                if current == self.my_round:
                    self.notify(f"Your team has already used its picks for round {current}. "
                                "You'll be able to pick next round.")
            return False, current
        return True, current

    def _available(self, view: ScreenView) -> list[Ranked]:
        gone = set(view.dimmed)
        ranked = rank(self.hero_ids, self.enemies, gone, self.matchups)
        return ranked or self.replacements(self.enemies, gone)

    def _evaluate(self) -> None:
        view = self.view
        if not self.started or self.locked or self.finished or view is None:
            return
        allowed, current = self._can_pick_now(view)
        if not allowed:
            return
        self.ranked = self._available(view)
        self.current_round = current
        self._send_advice()
        if self.tried_at is not None and self.now() - self.tried_at >= LOCK_CONFIRM_SECONDS:
            self.tried_at = None
            self.notify(f"{self.names.get(self.tried, self.tried)} hasn't locked in. Choose again or check Dota.")
            self._send_advice(force=True)
        if self.remaining and 0 < self.remaining <= AUTO_PICK_SECONDS and self.ranked:
            if self.auto_done_for != current:
                self.auto_done_for = current
                top = self.ranked[0].hero_id
                self.notify(f"No reply in time. Locking in {self.names.get(top, top)}.")
                self._attempt(top)

    def _send_advice(self, force: bool = False) -> None:
        key = (self.current_round, tuple(item.hero_id for item in self.ranked), tuple(self.enemies))
        if key == self.advice_key and not force:
            return
        first = self.advice_key is None
        self.advice_key = key
        self.prompt += 1
        heading = "" if first else "Update, the draft changed.\n"
        replacing = "None of your 3 heroes are available. Suggested replacements:\n" if (
            self.ranked and self.ranked[0].hero_id not in self.hero_ids) else ""
        time_left = f"{self.remaining}s left. " if self.remaining else ""
        text = heading + replacing + format_advice(self.current_round, self.ranked, self.names)
        text += f"\n{time_left}Top hero locks automatically at {AUTO_PICK_SECONDS}s."
        options = [(self.names.get(item.hero_id, str(item.hero_id)), f"{self.prompt}:{item.hero_id}")
                   for item in self.ranked]
        self.ask(text, options)

    def _attempt(self, hero_id: int) -> None:
        self.tried = hero_id
        if not self.pick(hero_id):
            self.notify(f"Couldn't lock in {self.names.get(hero_id, hero_id)}. Please check Dota.")
        elif self.expect_lock:
            self.tried_at = self.now()
