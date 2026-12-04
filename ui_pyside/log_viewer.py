"""
CADANEST Real-Time System & Geometry Log Viewer
Non-modal real-time diagnostic console displaying logs from:
- OpenCASCADE B-Rep importer and face topology analyzer
- Sheet metal unfolder, K-factor engines, and bend calculations
- 2D Nesting engine, BLF optimizer, and continuous solvers
- DXF / SVG export pipelines and UI worker threads
"""

import logging
from typing import Optional
from datetime import datetime
from PySide6.QtCore import Qt, Signal, QObject
from PySide6.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QLabel, QLineEdit,
    QPushButton, QPlainTextEdit, QCheckBox, QComboBox,
    QFileDialog, QMessageBox, QFrame
)
from PySide6.QtGui import QTextCursor, QFont, QColor


class LogSignalEmitter(QObject):
    log_record_emitted = Signal(dict)


class QtLogHandler(logging.Handler):
    """
    Custom logging.Handler that emits log records as Qt signals.
    Thread-safe across all background worker threads.
    """

    def __init__(self, maxlen=3000):
        super().__init__()
        self.emitter = LogSignalEmitter()
        self.setFormatter(logging.Formatter('%(message)s'))
        from collections import deque
        self.records = deque(maxlen=maxlen)

    @property
    def log_record_emitted(self):
        return self.emitter.log_record_emitted

    def emit(self, record):
        try:
            msg = self.format(record)
            now_str = datetime.fromtimestamp(record.created).strftime("%H:%M:%S.%f")[:-3]
            data = {
                "timestamp": now_str,
                "level": record.levelname,
                "module": record.name.split('.')[-1],
                "message": msg,
                "raw_level": record.levelno
            }
            self.records.append(data)
            self.emitter.log_record_emitted.emit(data)
        except Exception:
            self.handleError(record)


# Global singleton handler instance
GLOBAL_QT_LOG_HANDLER = None
_LOGGING_INITIALIZED = False


def log_event(level: str, module_or_message: str, message: Optional[str] = None):
    """Direct helper to post an event to the real-time log viewer."""
    if message is None:
        module = "app"
        msg = module_or_message
    else:
        module = module_or_message
        msg = message

    handler = get_qt_log_handler()
    now_str = datetime.now().strftime("%H:%M:%S.%f")[:-3]
    lvl_num = {
        "DEBUG": logging.DEBUG,
        "INFO": logging.INFO,
        "WARNING": logging.WARNING,
        "ERROR": logging.ERROR
    }.get(level.upper(), logging.INFO)
    data = {
        "timestamp": now_str,
        "level": level.upper(),
        "module": module,
        "message": str(msg),
        "raw_level": lvl_num
    }
    handler.records.append(data)
    handler.emitter.log_record_emitted.emit(data)


class StdoutStderrRedirector:
    """
    Intercepts sys.stdout and sys.stderr, writing to the original stream
    while parsing lines and emitting them to CADANEST Real-Time Logger.
    """
    def __init__(self, original_stream, level="INFO", module="console"):
        self.original_stream = original_stream
        self.level = level
        self.module = module
        self._buffer = ""

    def write(self, text):
        if self.original_stream:
            try:
                self.original_stream.write(text)
                self.original_stream.flush()
            except Exception:
                pass
        if not text:
            return
        self._buffer += text
        while "\n" in self._buffer:
            line, self._buffer = self._buffer.split("\n", 1)
            line = line.strip("\r")
            if line:
                log_event(self.level, self.module, line)

    def flush(self):
        if self.original_stream:
            try:
                self.original_stream.flush()
            except Exception:
                pass
        if self._buffer.strip():
            line = self._buffer.strip()
            self._buffer = ""
            log_event(self.level, self.module, line)


def get_qt_log_handler() -> QtLogHandler:
    global GLOBAL_QT_LOG_HANDLER
    if GLOBAL_QT_LOG_HANDLER is None:
        GLOBAL_QT_LOG_HANDLER = QtLogHandler()
        GLOBAL_QT_LOG_HANDLER.setLevel(logging.DEBUG)
        root = logging.getLogger()
        root.setLevel(logging.DEBUG)
        root.addHandler(GLOBAL_QT_LOG_HANDLER)
        logging.getLogger("backend").setLevel(logging.DEBUG)
        logging.getLogger("cadanest").setLevel(logging.DEBUG)
    return GLOBAL_QT_LOG_HANDLER


def setup_realtime_logging():
    """Initializes Qt log handler and redirects stdout/stderr into diagnostic console."""
    global _LOGGING_INITIALIZED
    if _LOGGING_INITIALIZED:
        return
    _LOGGING_INITIALIZED = True

    import sys
    get_qt_log_handler()

    # Intercept stdout and stderr
    if not isinstance(sys.stdout, StdoutStderrRedirector):
        sys.stdout = StdoutStderrRedirector(sys.stdout, level="INFO", module="stdout")
    if not isinstance(sys.stderr, StdoutStderrRedirector):
        sys.stderr = StdoutStderrRedirector(sys.stderr, level="ERROR", module="stderr")

    log_event("INFO", "system", "CADANEST Real-Time Diagnostic Logger initialized.")


class LogViewerDialog(QDialog):
    """
    Non-modal real-time log viewer dialog with filtering, search, and export.
    """

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("CADANEST — Real-Time System & Geometry Logs")
        self.resize(920, 560)
        self.setMinimumSize(600, 360)

        self._all_logs = []  # Stores full log dicts
        self._max_logs = 5000
        self._current_filter_level = "ALL"
        self._search_text = ""

        self._init_ui()
        self._connect_handler()

    def _init_ui(self):
        self.setStyleSheet("""
            QDialog {
                background-color: #0B0E17;
                color: #CBD5E1;
            }
            QLabel {
                color: #94A3B8;
                font-size: 11px;
                font-weight: 600;
            }
            QLineEdit {
                background-color: #141926;
                border: 1px solid #1E293B;
                border-radius: 4px;
                padding: 4px 8px;
                color: #F8FAFC;
                font-size: 11px;
            }
            QLineEdit:focus {
                border-color: #0284C7;
            }
            QComboBox {
                background-color: #141926;
                border: 1px solid #1E293B;
                border-radius: 4px;
                padding: 3px 8px;
                color: #F8FAFC;
                font-size: 11px;
            }
            QPushButton {
                background-color: #1E293B;
                border: 1px solid #334155;
                border-radius: 4px;
                color: #CBD5E1;
                padding: 4px 10px;
                font-size: 11px;
                font-weight: 600;
            }
            QPushButton:hover {
                background-color: #334155;
                color: #FFFFFF;
                border-color: #38BDF8;
            }
            QCheckBox {
                color: #94A3B8;
                font-size: 11px;
            }
            QCheckBox:checked {
                color: #38BDF8;
            }
        """)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(10, 10, 10, 10)
        layout.setSpacing(8)

        # ── Top Toolbar: Filters, Search, Auto-Scroll ───────────
        tb = QHBoxLayout()
        tb.setSpacing(8)

        tb.addWidget(QLabel("Level:"))
        self.combo_level = QComboBox()
        self.combo_level.addItems(["ALL", "DEBUG", "INFO", "WARNING", "ERROR"])
        self.combo_level.currentIndexChanged.connect(self._on_level_filter_changed)
        tb.addWidget(self.combo_level)

        tb.addWidget(QLabel("Search:"))
        self.txt_search = QLineEdit()
        self.txt_search.setPlaceholderText("Filter messages or modules...")
        self.txt_search.textChanged.connect(self._on_search_changed)
        tb.addWidget(self.txt_search, 1)

        self.chk_autoscroll = QCheckBox("Auto-Scroll")
        self.chk_autoscroll.setChecked(True)
        tb.addWidget(self.chk_autoscroll)

        self.btn_clear = QPushButton("🗑 Clear")
        self.btn_clear.clicked.connect(self.clear_logs)
        tb.addWidget(self.btn_clear)

        self.btn_copy = QPushButton("📋 Copy All")
        self.btn_copy.clicked.connect(self.copy_to_clipboard)
        tb.addWidget(self.btn_copy)

        self.btn_export = QPushButton("💾 Save Log...")
        self.btn_export.clicked.connect(self.export_log_file)
        tb.addWidget(self.btn_export)

        layout.addLayout(tb)

        # ── Log Output Box ──────────────────────────────────────
        self.log_edit = QPlainTextEdit()
        self.log_edit.setReadOnly(True)
        self.log_edit.setMaximumBlockCount(self._max_logs)
        font = QFont("Cascadia Code", 10)
        if not font.exactMatch():
            font = QFont("Consolas", 10)
        self.log_edit.setFont(font)
        self.log_edit.setStyleSheet("""
            QPlainTextEdit {
                background-color: #07090F;
                color: #E2E8F0;
                border: 1px solid #1E2433;
                border-radius: 4px;
                padding: 6px;
                selection-background-color: #0284C7;
                selection-color: #FFFFFF;
            }
        """)
        layout.addWidget(self.log_edit, 1)

        # ── Bottom Status Bar ───────────────────────────────────
        bb = QHBoxLayout()
        self.lbl_stats = QLabel("0 log entries | Buffer: Ready")
        self.lbl_stats.setStyleSheet("color: #64748B; font-size: 10px;")
        bb.addWidget(self.lbl_stats)

        bb.addStretch(1)

        btn_close = QPushButton("Close")
        btn_close.clicked.connect(self.hide)
        bb.addWidget(btn_close)

        layout.addLayout(bb)

    def _connect_handler(self):
        handler = get_qt_log_handler()
        for entry in handler.records:
            self._all_logs.append(entry)
            if self._matches_filter(entry):
                self._append_entry_to_view(entry)
        if self._all_logs:
            self.lbl_stats.setText(f"{len(self._all_logs)} log entries | Real-time logging active")
        handler.log_record_emitted.connect(self._on_log_received)

    def _on_log_received(self, entry: dict):
        self._all_logs.append(entry)
        if len(self._all_logs) > self._max_logs:
            self._all_logs.pop(0)

        if self._matches_filter(entry):
            self._append_entry_to_view(entry)

        self.lbl_stats.setText(f"{len(self._all_logs)} log entries | Real-time logging active")

    def _matches_filter(self, entry: dict) -> bool:
        lvl = entry.get("level", "INFO")
        if self._current_filter_level != "ALL" and lvl != self._current_filter_level:
            return False

        if self._search_text:
            text = f"{entry.get('module', '')} {entry.get('message', '')}".lower()
            if self._search_text not in text:
                return False

        return True

    def _append_entry_to_view(self, entry: dict):
        lvl = entry.get("level", "INFO")
        ts = entry.get("timestamp", "")
        mod = entry.get("module", "root")
        msg = entry.get("message", "")

        # Color codes
        if lvl == "ERROR":
            color = "#EF4444"
        elif lvl == "WARNING":
            color = "#F59E0B"
        elif lvl == "DEBUG":
            color = "#64748B"
        else:
            color = "#38BDF8"

        line = f"[{ts}] [{lvl:<5}] [{mod}]: {msg}"
        self.log_edit.appendPlainText(line)

        if self.chk_autoscroll.isChecked():
            self.log_edit.moveCursor(QTextCursor.End)

    def _rebuild_view(self):
        self.log_edit.clear()
        matching = [e for e in self._all_logs if self._matches_filter(e)]
        for entry in matching:
            self._append_entry_to_view(entry)

    def _on_level_filter_changed(self, idx: int):
        self._current_filter_level = self.combo_level.currentText()
        self._rebuild_view()

    def _on_search_changed(self, text: str):
        self._search_text = text.strip().lower()
        self._rebuild_view()

    def clear_logs(self):
        self._all_logs.clear()
        self.log_edit.clear()
        self.lbl_stats.setText("0 log entries | Cleared")

    def copy_to_clipboard(self):
        text = self.log_edit.toPlainText()
        if text:
            from PySide6.QtWidgets import QApplication
            QApplication.clipboard().setText(text)
            self.lbl_stats.setText(f"Copied {len(text.splitlines())} log lines to clipboard.")

    def export_log_file(self):
        filepath, _ = QFileDialog.getSaveFileName(
            self, "Save CADANEST Logs", "cadanest_diagnostic.log", "Log Files (*.log);;Text Files (*.txt);;All Files (*.*)"
        )
        if filepath:
            try:
                with open(filepath, "w", encoding="utf-8") as f:
                    f.write(self.log_edit.toPlainText())
                QMessageBox.information(self, "Export Successful", f"Logs saved to {filepath}")
            except Exception as e:
                QMessageBox.critical(self, "Export Failed", f"Failed to write log file: {e}")
