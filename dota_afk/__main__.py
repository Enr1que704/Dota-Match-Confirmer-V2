from __future__ import annotations

import argparse
import getpass
import json
import logging
import sys
import threading
import time
from datetime import datetime

from .config import CACHE_DIR, RECORDINGS_DIR, TEMPLATE_META_PATH, TEMPLATE_PATH, Settings


def cmd_install_gsi(_):
    from .gsi import find_dota_dir, install_cfg
    settings = Settings.load()
    settings.save()  # keeps the generated GSI token stable
    dota = find_dota_dir()
    if dota is None:
        print("Dota 2 wasn't found in any Steam library on this PC.")
        return 1
    print("Installed", install_cfg(dota, settings.gsi_port, settings.gsi_token))
    print("Now add this to Dota 2's Steam launch options, then restart Dota: -gamestateintegration")
    return 0


def cmd_record(args):
    """Saves Dota screenshots without pressing anything, for calibration and draft testing."""
    import cv2
    from . import dota_window as dw
    from .gsi import GSIServer
    dw.make_dpi_aware()
    folder = RECORDINGS_DIR / f"screens_{datetime.now():%Y%m%d_%H%M%S}"
    folder.mkdir(parents=True)
    # Also keeps what Dota sends over GSI, so one match answers the draft-data question too.
    settings = Settings.load()
    server = GSIServer(settings.gsi_port, settings.gsi_token, lambda _: None, folder / "gsi.jsonl")
    server.start()
    print(f"Saving to {folder}. Press Ctrl+C to stop.", flush=True)
    try:
        for index in range(args.limit):
            hwnd = dw.find_window()
            if hwnd and dw.is_foreground(hwnd):
                cv2.imwrite(str(folder / f"{index:04d}.jpg"), dw.capture(hwnd), [cv2.IMWRITE_JPEG_QUALITY, 90])
            time.sleep(args.interval)
    except KeyboardInterrupt:
        pass
    finally:
        server.stop()
    return 0


def cmd_calibrate(args):
    """Draw a box around the Accept button in a saved screenshot."""
    import cv2
    frame = cv2.imread(args.screenshot)
    if frame is None:
        print("Couldn't read that image.")
        return 1
    x, y, w, h = cv2.selectROI("Drag a box around the ACCEPT button, then press Enter", frame)
    cv2.destroyAllWindows()
    if not w or not h:
        print("Nothing selected.")
        return 1
    CACHE_DIR.mkdir(exist_ok=True)
    cv2.imwrite(str(TEMPLATE_PATH), frame[y:y + h, x:x + w])
    TEMPLATE_META_PATH.write_text(json.dumps({"reference_size": [frame.shape[1], frame.shape[0]]}))
    print("Saved the Accept template.")
    return 0


def cmd_telegram_setup(_):
    import requests
    from .notify import find_chat_id
    token = getpass.getpass("Bot token from @BotFather: ").strip()
    try:
        chat = find_chat_id(token)
    except requests.RequestException as exc:
        print(f"Telegram check failed ({type(exc).__name__}). Check the token.")
        return 1
    if not chat:
        print("No messages found. Send your bot any message in Telegram, then run this again.")
        return 1
    settings = Settings.load()
    settings.telegram_token, settings.telegram_chat_id = token, chat
    settings.save()
    print("Telegram connected and saved.")
    return 0


def cmd_recommend(args):
    from .matchups import format_advice, load_heroes, load_matchups, rank
    names = load_heroes()
    ids = {name.lower(): hero_id for hero_id, name in names.items()}
    try:
        heroes = [ids[n.lower()] for n in args.heroes]
        enemies = [ids[n.lower()] for n in args.enemies]
    except KeyError as exc:
        print(f"Unknown hero: {exc}")
        return 1
    print(format_advice(args.round, rank(heroes, enemies, set(), load_matchups(heroes)), names))
    return 0


def cmd_run(_):
    from .app import run
    stop = threading.Event()
    try:
        run(Settings.load(), stop)
    except KeyboardInterrupt:
        stop.set()
    except (FileNotFoundError, RuntimeError) as exc:
        print(exc)
        return 1
    return 0


def cmd_gui(_):
    from .gui import main
    return main()


def main() -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s  %(message)s", datefmt="%H:%M:%S")
    parser = argparse.ArgumentParser(prog="dota_afk")
    commands = parser.add_subparsers(dest="command")
    commands.add_parser("gui").set_defaults(func=cmd_gui)
    commands.add_parser("run").set_defaults(func=cmd_run)
    commands.add_parser("install-gsi").set_defaults(func=cmd_install_gsi)
    commands.add_parser("telegram-setup").set_defaults(func=cmd_telegram_setup)
    record = commands.add_parser("record")
    record.add_argument("--interval", type=float, default=2.0)
    record.add_argument("--limit", type=int, default=600)
    record.set_defaults(func=cmd_record)
    calibrate = commands.add_parser("calibrate")
    calibrate.add_argument("screenshot")
    calibrate.set_defaults(func=cmd_calibrate)
    recommend = commands.add_parser("recommend")
    recommend.add_argument("--heroes", nargs=3, required=True)
    recommend.add_argument("--enemies", nargs="*", default=[])
    recommend.add_argument("--round", type=int, default=2)
    recommend.set_defaults(func=cmd_recommend)
    args = parser.parse_args()
    return args.func(args) if args.command else cmd_gui(args)


if __name__ == "__main__":
    sys.exit(main())
