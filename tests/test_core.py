import json
import urllib.request

import cv2
import numpy as np

from dota_afk.accept import AcceptActions, AcceptWatcher, ButtonDetector, Phase
from dota_afk.gsi import GSIServer, find_dota_dir, install_cfg, render_cfg


class Fake:
    def __init__(self, focus=True):
        self.focus_ok, self.presses, self.messages = focus, 0, []

    def actions(self):
        def press():
            self.presses += 1
        return AcceptActions(lambda: self.focus_ok, press, self.messages.append)


def live(f):
    return AcceptWatcher(f.actions(), dry_run=False)


def test_no_press_without_confirmed_button():
    f = Fake(); w = live(f)
    w.tick(True, 0); w.tick(False, 1); w.tick(True, 2)
    assert f.presses == 0


def test_press_once_then_never_while_idle():
    f = Fake(); w = live(f)
    w.tick(True, 0); w.tick(True, 1)
    assert f.presses == 1
    w.tick(True, 1.5)
    assert f.presses == 1
    w.tick(False, 2)
    assert w.phase is Phase.AWAITING_DRAFT and any("Accepted" in m for m in f.messages)
    w.tick(False, 50)
    assert f.presses == 1


def test_dry_run_never_presses():
    f = Fake(); w = AcceptWatcher(f.actions(), dry_run=True)
    for t in range(5):
        w.tick(True, t * 3)
    assert f.presses == 0


def test_no_press_when_focus_fails_and_warns_once():
    f = Fake(focus=False); w = live(f)
    for t in range(6):
        w.tick(True, t * 3)
    assert f.presses == 0
    assert sum("front" in m for m in f.messages) == 1


def test_press_cap():
    f = Fake(); w = live(f)
    for t in range(20):
        w.tick(True, t * 3)
    assert f.presses == 3 and sum("still showing" in m for m in f.messages) == 1


def test_declined_match_rearms():
    f = Fake(); w = live(f)
    w.tick(True, 0); w.tick(True, 1); w.tick(False, 2)
    w.tick(True, 10); w.tick(True, 11)
    assert f.presses == 2 and any("fell through" in m for m in f.messages)


def test_timeout_then_draft_stops_watching():
    f = Fake(); w = live(f)
    w.tick(True, 0); w.tick(True, 1); w.tick(False, 2)
    w.tick(False, 100)
    assert w.phase is Phase.WATCHING
    w.draft_started()
    w.tick(True, 200); w.tick(True, 201)
    assert f.presses == 1


def scene(seed):
    noise = np.random.default_rng(seed).integers(0, 255, (720, 1280, 3), dtype=np.uint8)
    return cv2.GaussianBlur(noise, (15, 15), 0)


def test_detector_matches_across_resolutions_and_rejects_others():
    frame = scene(1)
    detector = ButtonDetector(frame[300:360, 500:700].copy(), (1280, 720))
    assert detector.visible(frame)
    assert detector.visible(cv2.resize(frame, (1920, 1080), interpolation=cv2.INTER_CUBIC))
    assert not detector.visible(scene(2))
    assert not detector.visible(np.zeros((720, 1280, 3), dtype=np.uint8))


def post(port, payload):
    req = urllib.request.Request(f"http://127.0.0.1:{port}/", json.dumps(payload).encode(), method="POST")
    urllib.request.urlopen(req, timeout=5).read()


def test_gsi_server_checks_token_and_records(tmp_path):
    seen, record = [], tmp_path / "r.jsonl"
    server = GSIServer(0, "secret", seen.append, record)
    server.start()
    try:
        post(server.port, {"map": {}, "auth": {"token": "wrong"}})
        post(server.port, {"map": {"game_state": "x"}, "auth": {"token": "secret"}})
    finally:
        server.stop()
    assert seen == [{"map": {"game_state": "x"}}] and "secret" not in record.read_text()


def test_cfg_install_and_lookup(tmp_path):
    dota = tmp_path / "steamapps" / "common" / "dota 2 beta" / "game" / "dota"
    dota.mkdir(parents=True)
    assert find_dota_dir([tmp_path]) == dota and find_dota_dir([tmp_path / "none"]) is None
    assert '"draft"    "1"' in render_cfg(4242, "t")
    path = install_cfg(dota, 4242, "t")
    assert path.parent.name == "gamestate_integration" and '"token" "t"' in path.read_text()
