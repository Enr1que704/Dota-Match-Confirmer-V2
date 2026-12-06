"""Replays a recorded match through the real tracker and screen reader. Nothing touches the game.

Usage: replay.py RECORDING_FOLDER START_OFFSET END_OFFSET POSITION [--turbo]"""
import json
import os
import sys
from pathlib import Path

import cv2

from dota_afk.draft import DraftTracker
from dota_afk.matchups import ReplacementSource, load_hero_rows, load_matchups, load_win_rates
from dota_afk.screen import grid_cells, read_view

folder, start, end, position = Path(sys.argv[1]), float(sys.argv[2]), float(sys.argv[3]), int(sys.argv[4])
turbo = "--turbo" in sys.argv
rows = load_hero_rows()
names = {r["id"]: r["localized_name"] for r in rows}
ids = {name: hero for hero, name in names.items()}
heroes = [ids["Lich"], ids["Axe"], ids["Crystal Maiden"]]  # Lich was banned in the recorded match
label = cv2.imread("cache/sort_attributes.png")
banner = cv2.imread("cache/ban_banner.png")
cells = grid_cells(rows)
now = [0.0]

gsi = [json.loads(line) for line in (folder / "gsi.jsonl").open(encoding="utf-8")]
t0 = gsi[0]["t"]
events = [(g["t"] - t0, "gsi", g["state"]) for g in gsi]
events += [(os.path.getmtime(p) - t0, "frame", p) for p in folder.glob("*.jpg")]
events = sorted((e for e in events if start <= e[0] <= end), key=lambda e: e[0])


def say(text):
    print(f"[{now[0]:6.1f}s] {text}")


def ask(text, options):
    say(text + "\n         buttons: " + ", ".join(o[0] for o in options))


tracker = DraftTracker(position, heroes, load_matchups(heroes), names, say, ask=ask,
                       pick=lambda h: (say(f"(replay) would lock in {names[h]}"), True)[1],
                       replacements=ReplacementSource(position, rows, load_win_rates()),
                       turbo=turbo, expect_lock=False, now=lambda: now[0])
views = 0
for offset, kind, payload in events:
    now[0] = offset
    if kind == "gsi":
        tracker.update(payload)
    elif tracker.team:
        view = read_view(cv2.imread(str(payload)), cells, tracker.team, label, banner)
        if view is not None:
            views += 1
            tracker.update_screen(view)
print("grid frames read:", views, "| allies:", [names[h] for h in tracker.allies],
      "| enemies:", [names[h] for h in tracker.enemies], "| locked:", tracker.locked, "| finished:", tracker.finished)
