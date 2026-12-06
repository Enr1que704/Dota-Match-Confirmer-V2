"""Find, focus and capture the Dota window, and press Enter via SendInput."""
from __future__ import annotations

import ctypes
import time
from ctypes import wintypes

import mss
import numpy as np
import psutil
import win32con
import win32gui
import win32process

PROCESS = "dota2.exe"
user32 = ctypes.WinDLL("user32", use_last_error=True)
KEYEVENTF_SCANCODE, KEYEVENTF_KEYUP, INPUT_KEYBOARD = 0x0008, 0x0002, 1
SCAN_ENTER, VK_MENU = 0x1C, 0x12


class KEYBDINPUT(ctypes.Structure):
    _fields_ = [("wVk", wintypes.WORD), ("wScan", wintypes.WORD), ("dwFlags", wintypes.DWORD),
                ("time", wintypes.DWORD), ("dwExtraInfo", ctypes.c_size_t)]


class _UNION(ctypes.Union):
    # MOUSEINPUT is the union's largest member; padding keeps sizeof(INPUT) correct.
    _fields_ = [("ki", KEYBDINPUT), ("_pad", ctypes.c_byte * 32)]


class INPUT(ctypes.Structure):
    _fields_ = [("type", wintypes.DWORD), ("u", _UNION)]


def make_dpi_aware() -> None:
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except OSError:
        pass


def find_window() -> int | None:
    """Matches by process, so a browser tab titled 'Dota 2' can't be mistaken for the game."""
    found: list[int] = []

    def visit(hwnd, _):
        if not win32gui.IsWindowVisible(hwnd) or not win32gui.GetWindowText(hwnd):
            return True
        _, pid = win32process.GetWindowThreadProcessId(hwnd)
        try:
            if psutil.Process(pid).name().lower() == PROCESS:
                found.append(hwnd)
        except psutil.Error:
            pass
        return True

    win32gui.EnumWindows(visit, None)
    return found[0] if found else None


def is_foreground(hwnd: int) -> bool:
    return win32gui.GetForegroundWindow() == hwnd


def focus(hwnd: int) -> bool:
    if is_foreground(hwnd):
        return True
    if win32gui.IsIconic(hwnd):
        win32gui.ShowWindow(hwnd, win32con.SW_RESTORE)
    # Windows only allows a focus change after recent input; a lone Alt tap satisfies that.
    user32.keybd_event(VK_MENU, 0, 0, 0)
    user32.keybd_event(VK_MENU, 0, KEYEVENTF_KEYUP, 0)
    try:
        win32gui.SetForegroundWindow(hwnd)
    except win32gui.error:
        return False
    time.sleep(0.15)
    return is_foreground(hwnd)


def press_enter() -> None:
    down = INPUT(type=INPUT_KEYBOARD, u=_UNION(ki=KEYBDINPUT(0, SCAN_ENTER, KEYEVENTF_SCANCODE, 0, 0)))
    up = INPUT(type=INPUT_KEYBOARD, u=_UNION(ki=KEYBDINPUT(0, SCAN_ENTER, KEYEVENTF_SCANCODE | KEYEVENTF_KEYUP, 0, 0)))
    for event in (down, up):
        if user32.SendInput(1, ctypes.byref(event), ctypes.sizeof(INPUT)) != 1:
            raise ctypes.WinError(ctypes.get_last_error())
        time.sleep(0.05)


def client_size(hwnd: int) -> tuple[int, int]:
    _, _, width, height = win32gui.GetClientRect(hwnd)
    return width, height


def client_to_screen(hwnd: int, point: tuple[int, int]) -> tuple[int, int]:
    return win32gui.ClientToScreen(hwnd, point)


def move_mouse(x: int, y: int) -> None:
    user32.SetCursorPos(x, y)


def click(x: int, y: int) -> None:
    move_mouse(x, y)
    time.sleep(0.08)  # the game needs to register the hover before the press
    user32.mouse_event(0x0002, 0, 0, 0, 0)  # left down
    time.sleep(0.05)
    user32.mouse_event(0x0004, 0, 0, 0, 0)  # left up


def capture(hwnd: int) -> np.ndarray:
    """Returns the client area as BGR. Only what's actually visible on screen is captured."""
    left, top = win32gui.ClientToScreen(hwnd, (0, 0))
    _, _, width, height = win32gui.GetClientRect(hwnd)
    with mss.mss() as sct:
        shot = sct.grab({"left": left, "top": top, "width": width, "height": height})
    return np.asarray(shot)[:, :, :3].copy()
