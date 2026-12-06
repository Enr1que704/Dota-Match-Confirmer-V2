"""Runs the ready-check watcher, the draft screen reader and the GSI tracker until stopped."""
from __future__ import annotations

import ctypes
import logging
import threading
import time
from datetime import datetime

import cv2

from . import dota_window as dw
from .accept import AcceptActions, AcceptWatcher, ButtonDetector, Phase
from .config import BAN_BANNER_PATH, RECORDINGS_DIR, SORT_LABEL_PATH, TEMPLATE_META_PATH, TEMPLATE_PATH, Settings
from .draft import DraftTracker
from .gsi import GSIServer
from .matchups import ReplacementSource, load_hero_rows, load_matchups, load_win_rates
from .notify import make_notifier
from .picker import Picker
from .screen import grid_cells, read_view

log = logging.getLogger(__name__)
ES_CONTINUOUS, ES_SYSTEM, ES_DISPLAY = 0x80000000, 0x00000001, 0x00000002


def run(settings: Settings, stop: threading.Event) -> None:
    dw.make_dpi_aware()
    detector = ButtonDetector.load(TEMPLATE_PATH, TEMPLATE_META_PATH)
    rows = load_hero_rows()
    names = {row["id"]: row["localized_name"] for row in rows}
    matchups = load_matchups(settings.hero_ids)
    win_rates = load_win_rates()
    cells = grid_cells(rows)
    sort_label = cv2.imread(str(SORT_LABEL_PATH))
    ban_banner = cv2.imread(str(BAN_BANNER_PATH))
    if sort_label is None or ban_banner is None:
        raise FileNotFoundError("The draft screen images are missing from the cache folder.")
    if dw.find_window() is None:
        raise RuntimeError("Dota 2 isn't running. Start it and queue first.")
    RECORDINGS_DIR.mkdir(exist_ok=True)
    record = RECORDINGS_DIR / f"gsi_{datetime.now():%Y%m%d_%H%M%S}.jsonl"
    notifier = make_notifier(settings.telegram_token, settings.telegram_chat_id)

    def focus_dota() -> bool:
        hwnd = dw.find_window()
        return hwnd is not None and dw.focus(hwnd)

    picker = Picker(cells, names, notifier.send, dry_run=settings.dry_run)
    watcher = AcceptWatcher(AcceptActions(focus_dota, dw.press_enter, notifier.send), dry_run=settings.dry_run)

    def draft_started() -> None:
        watcher.draft_started()
        picker.park_mouse()

    tracker = DraftTracker(settings.position, settings.hero_ids, matchups, names, notifier.send, draft_started,
                           ask=notifier.ask, pick=picker.pick,
                           replacements=ReplacementSource(settings.position, rows, win_rates),
                           turbo=settings.turbo, expect_lock=not settings.dry_run)
    notifier.listen(tracker.choose)
    server = GSIServer(settings.gsi_port, settings.gsi_token, tracker.update, record)
    server.start()
    # Keeps the PC and display awake. Leaving the screen unlocked is still up to you.
    ctypes.windll.kernel32.SetThreadExecutionState(ES_CONTINUOUS | ES_SYSTEM | ES_DISPLAY)
    notifier.send(f"Tool started ({'dry run' if settings.dry_run else 'live'}). Watching for a match.")
    if not focus_dota():
        log.warning("Couldn't bring Dota to the front. The screen can't be read while it's covered.")
    warned_hidden = False
    try:
        while not stop.is_set() and not tracker.finished:
            hwnd = dw.find_window()
            if hwnd is None:
                log.warning("Dota window not found")
                stop.wait(5)
                continue
            needs_screen = watcher.phase is not Phase.DONE or (tracker.started and not tracker.locked)
            if needs_screen and dw.is_foreground(hwnd):
                warned_hidden = False
                frame = dw.capture(hwnd)
                if watcher.phase is not Phase.DONE:
                    watcher.tick(detector.visible(frame), time.monotonic())
                elif tracker.team:
                    view = read_view(frame, cells, tracker.team, sort_label, ban_banner)
                    if view is not None:
                        tracker.update_screen(view)
            elif needs_screen and not warned_hidden:
                warned_hidden = True
                log.warning("Dota isn't in front, so the screen can't be read. "
                            "Turn on 'Bring Dota 2 to front when match found' in Dota's settings.")
                if tracker.started:
                    focus_dota()
            stop.wait(0.5)
    finally:
        ctypes.windll.kernel32.SetThreadExecutionState(ES_CONTINUOUS)
        server.stop()
        notifier.close()
