"""OpenDota data with a local cache, and hero ranking done offline during the draft."""
from __future__ import annotations

import json
import logging
import time
from dataclasses import dataclass
from pathlib import Path

import requests

from .config import CACHE_DIR

log = logging.getLogger(__name__)
API = "https://api.opendota.com/api"
MAX_AGE = 24 * 3600
SHRINK_GAMES = 100  # a matchup needs this many games before its own rate gets half the weight


def _cached_get(path: str, cache_file: Path, session=requests, timeout: float = 15) -> list:
    if cache_file.exists() and time.time() - cache_file.stat().st_mtime < MAX_AGE:
        return json.loads(cache_file.read_text(encoding="utf-8"))
    try:
        reply = session.get(f"{API}{path}", timeout=timeout)
        reply.raise_for_status()
        data = reply.json()
    except (requests.RequestException, ValueError):
        if cache_file.exists():
            log.warning("OpenDota unavailable; using older cached data for %s", path)
            return json.loads(cache_file.read_text(encoding="utf-8"))
        raise
    cache_file.parent.mkdir(parents=True, exist_ok=True)
    cache_file.write_text(json.dumps(data), encoding="utf-8")
    return data


def load_hero_rows(cache_dir: Path = CACHE_DIR, session=requests) -> list[dict]:
    return _cached_get("/heroes", cache_dir / "heroes.json", session)


def load_heroes(cache_dir: Path = CACHE_DIR, session=requests) -> dict[int, str]:
    return {row["id"]: row["localized_name"] for row in load_hero_rows(cache_dir, session)}


def load_win_rates(cache_dir: Path = CACHE_DIR, session=requests) -> dict[int, float]:
    rows = _cached_get("/heroStats", cache_dir / "hero_stats.json", session)
    return {r["id"]: r["pub_win"] / r["pub_pick"] for r in rows if r.get("pub_pick")}


def load_matchups(hero_ids: list[int], cache_dir: Path = CACHE_DIR, session=requests) -> dict[int, list[dict]]:
    return {h: _cached_get(f"/heroes/{h}/matchups", cache_dir / f"matchups_{h}.json", session) for h in hero_ids}


@dataclass
class Ranked:
    hero_id: int
    score: float                          # summed win-rate edge, in percentage points
    versus: list[tuple[int, float, int]]  # (enemy id, edge, games)


def rank(preferences: list[int], enemies: list[int], unavailable: set[int],
         matchups: dict[int, list[dict]]) -> list[Ranked]:
    """Scores each hero's edge against the enemy relative to its own usual rate in the same data."""
    results = []
    for order, hero in enumerate(preferences):
        if hero in unavailable:
            continue
        rows = matchups.get(hero, [])
        total_games = sum(r["games_played"] for r in rows)
        base = sum(r["wins"] for r in rows) / total_games if total_games else 0.5
        by_enemy = {r["hero_id"]: r for r in rows}
        versus = []
        for enemy in enemies:
            row = by_enemy.get(enemy) or {"games_played": 0, "wins": 0}
            games = row["games_played"]
            edge = (row["wins"] + SHRINK_GAMES * base) / (games + SHRINK_GAMES) - base
            versus.append((enemy, edge * 100, games))
        score = sum(v[1] for v in versus)
        results.append((score, -order, Ranked(hero, score, versus)))
    results.sort(key=lambda item: item[:2], reverse=True)
    return [item[2] for item in results]


ROLES_FOR_POSITION = {1: {"Carry"}, 2: {"Nuker", "Carry"}, 3: {"Durable", "Initiator"},
                      4: {"Support", "Initiator"}, 5: {"Support"}}
REPLACEMENT_COUNT = 3
DRAFT_FETCH_TIMEOUT = 3.0


def suggest_replacements(position: int, enemies: list[int], gone: set[int], hero_rows: list[dict],
                         win_rates: dict[int, float], enemy_tables: dict[int, list[dict]]) -> list[Ranked]:
    """Heroes that fit the position. An enemy's table is read in reverse to get each hero's edge against it."""
    wanted = ROLES_FOR_POSITION[position]
    candidates = [r["id"] for r in hero_rows if r["id"] not in gone and wanted & set(r.get("roles", []))]
    enemy_data = {}
    for enemy in enemies:
        rows = enemy_tables.get(enemy, [])
        total = sum(r["games_played"] for r in rows)
        enemy_data[enemy] = (1 - sum(r["wins"] for r in rows) / total if total else 0.5,
                             {r["hero_id"]: r for r in rows})
    scored = []
    for hero in candidates:
        versus = []
        for enemy, (base, by_hero) in enemy_data.items():
            row = by_hero.get(hero) or {"games_played": 0, "wins": 0}
            games = row["games_played"]
            hero_wins = games - row["wins"]
            versus.append((enemy, ((hero_wins + SHRINK_GAMES * base) / (games + SHRINK_GAMES) - base) * 100, games))
        scored.append((sum(v[1] for v in versus), win_rates.get(hero, 0.0), Ranked(hero, sum(v[1] for v in versus), versus)))
    scored.sort(key=lambda item: item[:2], reverse=True)
    return [item[2] for item in scored[:REPLACEMENT_COUNT]]


class ReplacementSource:
    """Fetches only the enemy tables it needs, and keeps going on what it has if OpenDota is slow."""

    def __init__(self, position: int, hero_rows: list[dict], win_rates: dict[int, float], cache_dir: Path = CACHE_DIR):
        self.position, self.hero_rows, self.win_rates, self.cache_dir = position, hero_rows, win_rates, cache_dir

    def __call__(self, enemies: list[int], gone: set[int]) -> list[Ranked]:
        tables = {}
        for enemy in enemies:
            try:
                tables[enemy] = _cached_get(f"/heroes/{enemy}/matchups", self.cache_dir / f"matchups_{enemy}.json",
                                            timeout=DRAFT_FETCH_TIMEOUT)
            except (requests.RequestException, ValueError):
                log.warning("No matchup data for enemy hero %s", enemy)
        return suggest_replacements(self.position, enemies, gone, self.hero_rows, self.win_rates, tables)


def format_advice(round_no: int, ranked: list[Ranked], names: dict[int, str]) -> str:
    if not ranked:
        return f"Round {round_no}: all 3 of your heroes are unavailable. You need to choose another."
    lines = [f"Round {round_no}: your pick"]
    for index, item in enumerate(ranked, 1):
        name = names.get(item.hero_id, str(item.hero_id))
        if not item.versus:
            lines.append(f"{index}) {name}")
            continue
        detail = ", ".join(f"{names.get(e, e)} {edge:+.1f} ({games}g)" for e, edge, games in item.versus)
        lines.append(f"{index}) {name} {item.score:+.1f}% vs {detail}")
    return "\n".join(lines)
