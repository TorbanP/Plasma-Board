#!/usr/bin/env python3
"""
ArcRunner Manual Viewer — opens ArcRunner_Manual.pdf in an on-top PyQt5
QWebEngineView window (matching QtPlasmaC's built-in user-manual popup)
with big touchscreen-friendly Zoom and Close buttons.
"""
import os
import subprocess
import sys

CFG_DIR = os.path.dirname(os.path.abspath(__file__))
PDF_PATH = os.path.join(CFG_DIR, "ArcRunner_Manual.pdf")

if not os.path.exists(PDF_PATH):
    sys.exit(1)

try:
    from PyQt5.QtCore import Qt, QUrl
    from PyQt5.QtWidgets import (
        QApplication,
        QHBoxLayout,
        QLabel,
        QMainWindow,
        QPushButton,
        QVBoxLayout,
        QWidget,
    )
    from PyQt5.QtWebEngineWidgets import QWebEngineSettings, QWebEngineView
except Exception:
    # Fallback if QtWebEngineWidgets is unavailable
    subprocess.Popen(
        ["xdg-open", PDF_PATH],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=True,
    )
    sys.exit(0)


class ManualWindow(QMainWindow):
    def __init__(self, pdf_path):
        super().__init__()
        self.setWindowTitle("ArcRunner Manual")
        self.setWindowFlags(self.windowFlags() | Qt.WindowStaysOnTopHint)

        # Size to ~90% of screen and center
        screen = QApplication.primaryScreen().availableGeometry()
        w = int(screen.width() * 0.90)
        h = int(screen.height() * 0.90)
        self.resize(w, h)
        self.move(
            screen.x() + (screen.width() - w) // 2,
            screen.y() + (screen.height() - h) // 2,
        )

        self.setStyleSheet(
            """
            QMainWindow, QWidget#bar {
                background-color: #050906;
                color: #5cff8d;
                font-family: "IBM Plex Sans", sans-serif;
            }
            QLabel#title {
                color: #5cff8d;
                font-family: "Oxanium", "IBM Plex Sans", sans-serif;
                font-size: 16pt;
                font-weight: 600;
                padding-left: 8px;
            }
            QPushButton {
                background-color: #0b140d;
                color: #5cff8d;
                border: 2px solid #2ee06b;
                border-radius: 4px;
                padding: 8px 18px;
                font-size: 12pt;
                font-weight: 600;
                min-height: 36px;
            }
            QPushButton:pressed {
                background-color: #2ee06b;
                color: #050906;
            }
            QPushButton#closeBtn {
                border-color: #ff4d4d;
                color: #ff8080;
                min-width: 110px;
            }
            QPushButton#closeBtn:pressed {
                background-color: #ff4d4d;
                color: #050906;
            }
            """
        )

        root = QWidget()
        layout = QVBoxLayout(root)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        bar = QWidget()
        bar.setObjectName("bar")
        bar_layout = QHBoxLayout(bar)
        bar_layout.setContentsMargins(10, 8, 10, 8)
        bar_layout.setSpacing(10)

        title = QLabel("ARCRUNNER MANUAL")
        title.setObjectName("title")
        bar_layout.addWidget(title)
        bar_layout.addStretch(1)

        self.view = QWebEngineView()
        settings = self.view.settings()
        settings.setAttribute(QWebEngineSettings.PluginsEnabled, True)
        if hasattr(QWebEngineSettings, "PdfViewerEnabled"):
            settings.setAttribute(QWebEngineSettings.PdfViewerEnabled, True)

        btn_close = QPushButton("CLOSE")
        btn_close.setObjectName("closeBtn")
        btn_close.clicked.connect(self.close)

        bar_layout.addWidget(btn_close)

        layout.addWidget(bar)
        layout.addWidget(self.view, 1)
        self.setCentralWidget(root)

        self.view.load(QUrl.fromLocalFile(pdf_path))


def main():
    app = QApplication(sys.argv)
    win = ManualWindow(PDF_PATH)
    win.show()
    win.raise_()
    win.activateWindow()
    sys.exit(app.exec_())


if __name__ == "__main__":
    main()
