"""Settings window with position, top 3 heroes, Telegram details and start/stop."""
from __future__ import annotations

import logging
import threading

from PySide6.QtCore import QObject, Qt, Signal
from PySide6.QtWidgets import (QApplication, QCheckBox, QComboBox, QCompleter, QFormLayout, QLineEdit,
                               QMessageBox, QPlainTextEdit, QPushButton, QVBoxLayout, QWidget)

from . import app
from .config import Settings
from .matchups import load_heroes

POSITIONS = {1: "Pos 1 (Carry)", 2: "Pos 2 (Mid)", 3: "Pos 3 (Offlane)",
             4: "Pos 4 (Soft support)", 5: "Pos 5 (Hard support)"}


class LogSignal(QObject):
    line = Signal(str)


class QtLogHandler(logging.Handler):
    def __init__(self):
        super().__init__()
        self.signal = LogSignal()

    def emit(self, record):
        self.signal.line.emit(self.format(record))


class Window(QWidget):
    worker_done = Signal()

    def __init__(self, settings: Settings, heroes: dict[int, str]):
        super().__init__()
        self.settings, self.stop_event, self.worker = settings, threading.Event(), None
        self.setWindowTitle("Dota AFK Draft Assistant")
        self.setMinimumWidth(460)
        layout, form = QVBoxLayout(self), QFormLayout()
        layout.addLayout(form)

        self.position_box = QComboBox()
        for value, label in POSITIONS.items():
            self.position_box.addItem(label, value)
        self.position_box.setCurrentIndex(self.position_box.findData(settings.position))
        form.addRow("Desired position", self.position_box)

        self.hero_boxes = []
        ordered = sorted(heroes.items(), key=lambda item: item[1])
        for slot in range(3):
            box = QComboBox()
            box.setEditable(True)
            box.setInsertPolicy(QComboBox.NoInsert)
            box.addItem("", 0)
            for hero_id, name in ordered:
                box.addItem(name, hero_id)
            box.completer().setCompletionMode(QCompleter.PopupCompletion)
            box.completer().setFilterMode(Qt.MatchContains)
            if slot < len(settings.hero_ids):
                box.setCurrentIndex(box.findData(settings.hero_ids[slot]))
            form.addRow(f"Hero {slot + 1}", box)
            self.hero_boxes.append(box)

        self.token_edit = QLineEdit(settings.telegram_token)
        self.token_edit.setEchoMode(QLineEdit.Password)
        self.chat_edit = QLineEdit(settings.telegram_chat_id)
        form.addRow("Telegram bot token", self.token_edit)
        form.addRow("Telegram chat ID", self.chat_edit)
        self.dry_run_box = QCheckBox("Dry run: send alerts and advice, but never press Enter or click")
        self.dry_run_box.setChecked(settings.dry_run)
        form.addRow(self.dry_run_box)
        self.turbo_box = QCheckBox("Turbo: everyone picks at once instead of 2-2-1")
        self.turbo_box.setChecked(settings.turbo)
        form.addRow(self.turbo_box)

        self.start_button = QPushButton("Start")
        self.start_button.clicked.connect(self.toggle)
        layout.addWidget(self.start_button)
        self.log_view = QPlainTextEdit(readOnly=True)
        layout.addWidget(self.log_view)

        self.log_handler = QtLogHandler()
        self.log_handler.setFormatter(logging.Formatter("%(asctime)s  %(message)s", "%H:%M:%S"))
        self.log_handler.signal.line.connect(self.log_view.appendPlainText)
        logging.getLogger().addHandler(self.log_handler)
        self.worker_done.connect(self._stopped)

    def selected_heroes(self) -> list[int]:
        chosen: list[int] = []
        for box in self.hero_boxes:
            index = box.findText(box.currentText().strip(), Qt.MatchFixedString)
            hero_id = box.itemData(index) if index >= 0 else 0
            if hero_id and hero_id not in chosen:
                chosen.append(hero_id)
        return chosen

    def toggle(self) -> None:
        if self.worker and self.worker.is_alive():
            self.stop_event.set()
            self.start_button.setEnabled(False)
            return
        chosen = self.selected_heroes()
        if len(chosen) != 3:
            QMessageBox.warning(self, "Pick 3 heroes", "Choose 3 different heroes first.")
            return
        s = self.settings
        s.position, s.hero_ids = self.position_box.currentData(), chosen
        s.telegram_token, s.telegram_chat_id = self.token_edit.text().strip(), self.chat_edit.text().strip()
        s.dry_run = self.dry_run_box.isChecked()
        s.turbo = self.turbo_box.isChecked()
        s.save()
        self.stop_event.clear()
        self.start_button.setText("Stop")
        self.worker = threading.Thread(target=self._work, daemon=True)
        self.worker.start()

    def _work(self) -> None:
        try:
            app.run(self.settings, self.stop_event)
        except Exception as exc:
            logging.getLogger(__name__).error("Stopped: %s", exc)
        finally:
            self.worker_done.emit()

    def _stopped(self) -> None:
        self.start_button.setEnabled(True)
        self.start_button.setText("Start")

    def closeEvent(self, event):
        self.stop_event.set()
        super().closeEvent(event)


def main() -> int:
    application = QApplication([])
    try:
        heroes = load_heroes()
    except Exception:
        QMessageBox.critical(None, "No hero data", "Couldn't reach OpenDota and there's no saved hero list.")
        return 1
    window = Window(Settings.load(), heroes)
    window.show()
    return application.exec()
