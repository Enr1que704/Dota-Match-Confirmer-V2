"""Renders the settings window offscreen and exercises hero selection. Usage: gui_smoke.py OUT.png"""
import os
import sys

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

from dota_afk.config import Settings
from dota_afk.gui import Window

application = QApplication([])
window = Window(Settings(position=2, hero_ids=[86, 2]), {86: "Rubick", 2: "Axe", 1: "Anti-Mage"})
window.resize(480, 420)
assert window.selected_heroes() == [86, 2]
window.hero_boxes[2].setCurrentText("anti-mage")
assert window.selected_heroes() == [86, 2, 1], window.selected_heroes()
window.hero_boxes[2].setCurrentText("not a hero")
assert window.selected_heroes() == [86, 2]
window.hero_boxes[2].setCurrentText("Anti-Mage")
window.show()
application.processEvents()
assert window.grab().save(sys.argv[1])
print("gui ok")
