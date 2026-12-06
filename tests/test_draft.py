import json
from pathlib import Path

import cv2
import numpy as np
import pytest

from dota_afk.draft import HERO_SELECTION, STRATEGY_TIME, DraftTracker, round_from_enemies
from dota_afk.matchups import format_advice, rank, suggest_replacements
from dota_afk.notify import TelegramNotifier, parse_reply
from dota_afk.picker import Picker
from dota_afk.screen import ScreenView, grid_cells, normalize, read_dimmed, read_slots, read_view, LEFT_SLOTS, RIGHT_SLOTS

ROOT = Path(__file__).resolve().parent.parent
RECORDED = ROOT / "recordings" / "screens_20261205_150355"
MATCHUPS = {
    1: [{"hero_id": 10, "games_played": 1000, "wins": 600}, {"hero_id": 11, "games_played": 1000, "wins": 400}],
    2: [{"hero_id": 10, "games_played": 1000, "wins": 400}, {"hero_id": 11, "games_played": 1000, "wins": 600}],
    3: [{"hero_id": 10, "games_played": 2, "wins": 2}, {"hero_id": 11, "games_played": 1000, "wins": 500}],
}
NAMES = {1: "A", 2: "B", 3: "C", 10: "X", 11: "Y", 12: "Z", 13: "W", 20: "R1", 21: "R2"}


def gsi(clock=-20, hero=None, game_state=HERO_SELECTION, team="radiant"):
    state = {"map": {"game_state": game_state, "clock_time": clock, "matchid": "123"}, "player": {"team_name": team}}
    if hero:
        state["hero"] = {"id": hero}
    return state


class Rig:
    def __init__(self, position=1, turbo=False, pick_ok=True, replacements=lambda e, g: []):
        self.msgs, self.asks, self.picks, self.started = [], [], [], []
        def pick(hero):
            self.picks.append(hero)
            return pick_ok
        self.t = DraftTracker(position, [1, 2, 3], MATCHUPS, NAMES, self.msgs.append, lambda: self.started.append(1),
                              ask=lambda text, options: self.asks.append((text, options)), pick=pick,
                              replacements=replacements, turbo=turbo)
        self.t.update(gsi())
        self.t.update_screen(ScreenView())  # baseline


def test_rounds():
    assert [round_from_enemies(n) for n in (0, 1, 2, 3, 4, 5)] == [1, 1, 2, 2, 3, 3]


def test_no_advice_before_my_round():
    r = Rig(position=1)
    r.t.update_screen(ScreenView(ally_picked=1, dimmed={12}))
    assert not r.asks and r.t.allies == [12]


def test_advice_in_my_round_counts_revealed_enemies():
    r = Rig(position=1)
    r.t.update_screen(ScreenView(ally_picked=2, enemy_picked=2, dimmed={10, 11, 12, 13}))
    assert len(r.asks) == 1
    assert set(r.t.enemies) == {10, 11, 12, 13}  # a simultaneous reveal
    text, options = r.asks[0]
    assert "Round 2" in text and [o[1] for o in options][0].startswith("1:")


def test_early_reveal_uses_counts_not_clock():
    r = Rig(position=2)
    r.t.update(gsi(clock=-20))
    r.t.update_screen(ScreenView(ally_picked=4, enemy_picked=4))
    assert "Round 3" in r.asks[0][0]


def test_round_full_waits_for_next_round():
    r = Rig(position=1)
    r.t.update_screen(ScreenView(ally_picked=4, enemy_picked=2))
    assert not r.asks and any("already used" in m for m in r.msgs)
    r.t.update_screen(ScreenView(ally_picked=4, enemy_picked=4))
    assert "Round 3" in r.asks[-1][0]


def test_reply_picks_and_stale_reply_ignored():
    r = Rig(position=1)
    r.t.update_screen(ScreenView(ally_picked=2, enemy_picked=2))
    r.t.choose(99, 1)
    assert not r.picks
    r.t.choose(r.t.prompt, 2)
    assert r.picks == [2]


def test_reply_for_taken_hero_warns_and_reoffers():
    r = Rig(position=1)
    r.t.update_screen(ScreenView(ally_picked=2, enemy_picked=2))
    prompt = r.t.prompt
    r.t.update_screen(ScreenView(ally_picked=3, enemy_picked=2, dimmed={1}))
    r.t.choose(r.t.prompt, 1)
    assert not r.picks and any("no longer available" in m for m in r.msgs)
    assert r.t.prompt > prompt


def test_auto_lock_top_hero_once_at_deadline():
    r = Rig(position=1)
    r.t.update_screen(ScreenView(ally_picked=2, enemy_picked=2))
    r.t.update(gsi(clock=-5))
    assert not r.picks
    r.t.update(gsi(clock=-4))
    r.t.update(gsi(clock=-3))
    assert r.picks == [1]
    assert any("No reply" in m for m in r.msgs)


def test_no_auto_lock_outside_my_round():
    r = Rig(position=2)
    r.t.update(gsi(clock=-2))
    assert not r.picks


def test_double_pick_ban_is_reported_and_drops_hero():
    r = Rig(position=1)
    r.t.update_screen(ScreenView(ally_picked=2, enemy_picked=2))
    for _ in range(2):
        r.t.update_screen(ScreenView(ally_picked=2, enemy_picked=2, dimmed={1}))
    assert any("A just became unavailable" in m for m in r.msgs)
    assert r.t.banned == {1} and 1 not in [i.hero_id for i in r.t.ranked]
    assert r.asks[-1][0].startswith("Update")


def test_all_heroes_gone_suggests_replacements():
    def replacements(enemies, gone):
        return rank([20, 21], enemies, gone, {})
    r = Rig(position=1, replacements=replacements)
    r.t.update_screen(ScreenView(ally_picked=2, enemy_picked=2, dimmed={1, 2, 3}))
    assert "Suggested replacements" in r.asks[-1][0] and r.asks[-1][1][0][0] == "R1"


def test_lock_detection_stops_everything_and_finish_message():
    r = Rig(position=1)
    r.t.update(gsi(hero=3))
    assert any("C is locked in" in m for m in r.msgs)
    r.t.update_screen(ScreenView(ally_picked=2, enemy_picked=2))
    assert not r.asks
    r.t.update(gsi(game_state=STRATEGY_TIME))
    assert r.t.finished and "locked in" in r.msgs[-1]


def test_turbo_ignores_rounds():
    r = Rig(position=2, turbo=True)
    r.t.update_screen(ScreenView(ally_picked=3))
    assert "Round 1" in r.asks[-1][0]


def test_demo_game_ignored():
    r = DraftTracker(1, [1], MATCHUPS, NAMES, lambda m: None)
    state = gsi(hero=3)
    state["map"]["matchid"] = "0"
    r.update(state)
    assert not r.started


ROWS = [{"id": 20, "localized_name": "R1", "roles": ["Support"]}, {"id": 21, "localized_name": "R2", "roles": ["Support"]},
        {"id": 22, "localized_name": "R3", "roles": ["Carry"]}]


def test_replacements_fit_position_and_read_enemy_table_in_reverse():
    tables = {10: [{"hero_id": 20, "games_played": 1000, "wins": 700}, {"hero_id": 21, "games_played": 1000, "wins": 300}]}
    best = suggest_replacements(5, [10], set(), ROWS, {}, tables)
    assert [b.hero_id for b in best] == [21, 20]  # the enemy loses most to 21
    assert best[0].score > 0 > best[1].score


def test_replacements_without_enemies_use_win_rate_and_skip_gone():
    best = suggest_replacements(5, [], {21}, ROWS + [{"id": 23, "localized_name": "R4", "roles": ["Support"]}],
                                {20: 0.48, 23: 0.52}, {})
    assert [b.hero_id for b in best] == [23, 20]


def test_parse_reply():
    assert parse_reply("3:86") == (3, 86)
    assert parse_reply("nope") is None and parse_reply("1:2:3") is None and parse_reply("a:b") is None


def test_telegram_only_accepts_own_chat():
    n = TelegramNotifier.__new__(TelegramNotifier)
    n.base, n.chat_id = "https://example.invalid", "42"
    class Session:
        def post(self, *a, **k):
            return None
    n.poll_session = Session()
    got = []
    n._handle({"id": "x", "data": "1:2", "message": {"chat": {"id": 7}}}, lambda *a: got.append(a))
    assert not got
    n._handle({"id": "x", "data": "1:2", "message": {"chat": {"id": 42}}}, lambda *a: got.append(a))
    assert got == [(1, 2)]


def test_dry_run_picker_touches_nothing(monkeypatch):
    from dota_afk import dota_window as dw
    for name in ("click", "move_mouse", "focus", "press_enter"):
        monkeypatch.setattr(dw, name, lambda *a: pytest.fail(f"{name} called in dry run"))
    picker = Picker({1: (0, 0)}, NAMES, lambda m: None, dry_run=True)
    assert picker.pick(1) is True
    picker.park_mouse()


def test_normalize_rejects_other_aspect_ratio():
    assert normalize(np.zeros((1080, 1920, 3), np.uint8)) is None
    assert normalize(np.zeros((1000, 1600, 3), np.uint8)).shape[:2] == (1200, 1920)


# ---- real frames from the Turbo match --------------------------------------------------------

needs_recording = pytest.mark.skipif(not RECORDED.exists(), reason="recording not present")


def hero_cells():
    rows = json.loads((ROOT / "cache" / "heroes.json").read_text(encoding="utf-8"))
    return grid_cells(rows), {r["localized_name"]: r["id"] for r in rows}


@needs_recording
def test_real_grid_matches_what_the_screenshot_shows():
    cells, ids = hero_cells()
    assert len(cells) == 127 and len(set(cells.values())) == 127
    dim = read_dimmed(cv2.imread(str(RECORDED / "0321.jpg")), cells)
    for name in ("Lich", "Pudge", "Earth Spirit", "Ogre Magi", "Ursa", "Io", "Sniper", "Morphling"):
        assert ids[name] in dim, name
    for name in ("Alchemist", "Spectre", "Axe", "Enigma", "Windranger", "Zeus", "Shadow Fiend"):
        assert ids[name] not in dim, name


def sort_label():
    return cv2.imread(str(ROOT / "cache" / "sort_attributes.png"))


def ban_banner():
    return cv2.imread(str(ROOT / "cache" / "ban_banner.png"))


@needs_recording
def test_real_grid_is_only_seen_during_picking():
    cells, _ = hero_cells()
    # accept prompt, ban nomination (twice), strategy, after locking, main menu
    for name in ("0294", "0317", "0319", "0342", "0324", "0258"):
        assert read_view(cv2.imread(str(RECORDED / f"{name}.jpg")), cells, "dire", sort_label(), ban_banner()) is None, name


def test_unconfirmed_lock_warns_and_reoffers():
    clock = [100.0]
    msgs, asks = [], []
    t = DraftTracker(1, [1, 2, 3], MATCHUPS, NAMES, msgs.append, ask=lambda a, b: asks.append(a),
                     pick=lambda h: True, now=lambda: clock[0])
    t.update(gsi())
    t.update_screen(ScreenView())
    t.update_screen(ScreenView(ally_picked=2, enemy_picked=2))
    t.choose(t.prompt, 2)
    offered = len(asks)
    clock[0] += 3.5
    t.update_screen(ScreenView(ally_picked=2, enemy_picked=2))
    assert any("hasn't locked in" in m for m in msgs) and len(asks) == offered + 1


@needs_recording
def test_real_top_bar_states():
    pick = cv2.imread(str(RECORDED / "0324.jpg"))
    assert read_slots(pick, LEFT_SLOTS).count("picked") == 0
    assert read_slots(pick, RIGHT_SLOTS) == ["picked", "hover", "picked", "picked", "empty"]
    strategy = cv2.imread(str(RECORDED / "0342.jpg"))
    assert read_slots(strategy, LEFT_SLOTS).count("picked") == 5
    assert read_slots(strategy, RIGHT_SLOTS).count("picked") == 5


@needs_recording
def test_real_view_from_the_players_side():
    cells, ids = hero_cells()
    view = read_view(cv2.imread(str(RECORDED / "0321.jpg")), cells, "dire", sort_label(), ban_banner())
    assert view.enemy_picked == 0 and view.ally_picked == 2 and view.ally_hovering == 1
    assert ids["Lich"] in view.dimmed
