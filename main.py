"""
DF Signal Finder – Entry point.
"""

import sys
import logging
import os

# Ensure app directory is in path
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from PyQt5.QtWidgets import QApplication
from PyQt5.QtGui import QPalette, QColor, QFont
from PyQt5.QtCore import Qt


def apply_dark_theme(app: QApplication):
    app.setStyle("Fusion")
    pal = QPalette()

    dark   = QColor(25, 25, 25)
    dark2  = QColor(35, 35, 35)
    dark3  = QColor(50, 50, 50)
    mid    = QColor(80, 80, 80)
    light  = QColor(200, 200, 200)
    white  = QColor(220, 220, 220)
    accent = QColor(0, 150, 210)
    hi_bg  = QColor(0, 100, 160)

    pal.setColor(QPalette.Window,          dark)
    pal.setColor(QPalette.WindowText,      white)
    pal.setColor(QPalette.Base,            dark2)
    pal.setColor(QPalette.AlternateBase,   dark3)
    pal.setColor(QPalette.ToolTipBase,     dark3)
    pal.setColor(QPalette.ToolTipText,     white)
    pal.setColor(QPalette.Text,            white)
    pal.setColor(QPalette.Button,          dark3)
    pal.setColor(QPalette.ButtonText,      white)
    pal.setColor(QPalette.BrightText,      Qt.red)
    pal.setColor(QPalette.Link,            accent)
    pal.setColor(QPalette.Highlight,       hi_bg)
    pal.setColor(QPalette.HighlightedText, Qt.white)
    pal.setColor(QPalette.Disabled, QPalette.Text,       mid)
    pal.setColor(QPalette.Disabled, QPalette.ButtonText, mid)
    pal.setColor(QPalette.Disabled, QPalette.WindowText, mid)

    app.setPalette(pal)

    app.setStyleSheet("""
        QGroupBox {
            border: 1px solid #333;
            border-radius: 4px;
            margin-top: 8px;
            padding-top: 4px;
            font-weight: bold;
            color: #aaa;
        }
        QGroupBox::title {
            subcontrol-origin: margin;
            left: 8px;
            padding: 0 4px;
        }
        QToolBar {
            border-bottom: 1px solid #333;
            background: #111;
        }
        QStatusBar {
            background: #111;
            border-top: 1px solid #333;
            color: #888;
        }
        QPushButton {
            border: 1px solid #444;
            border-radius: 3px;
            padding: 3px 8px;
            background: #2a2a2a;
        }
        QPushButton:hover {
            background: #383838;
        }
        QPushButton:pressed {
            background: #1a1a1a;
        }
        QPushButton:checked {
            background: #1a4d1a;
            border-color: #2d7a2d;
        }
        QDoubleSpinBox, QSpinBox, QLineEdit, QComboBox {
            background: #1a1a1a;
            border: 1px solid #444;
            border-radius: 2px;
            padding: 2px 4px;
            color: #ddd;
        }
        QTabWidget::pane {
            border: 1px solid #333;
        }
        QTabBar::tab {
            background: #222;
            border: 1px solid #333;
            padding: 4px 12px;
        }
        QTabBar::tab:selected {
            background: #2a2a2a;
            border-bottom: none;
        }
        QProgressBar {
            border: 1px solid #444;
            border-radius: 3px;
            background: #111;
            text-align: center;
            color: white;
        }
        QProgressBar::chunk {
            background: qlineargradient(x1:0, y1:0, x2:1, y2:0,
                stop:0 #1a6620, stop:1 #22aa33);
            border-radius: 2px;
        }
        QDockWidget::title {
            background: #181818;
            border: 1px solid #333;
            padding: 3px;
        }
        QSplitter::handle {
            background: #333;
            width: 3px;
            height: 3px;
        }
    """)


def main():
    # Basic logging before UI sets up its own handler
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s  %(levelname)-8s  %(name)s – %(message)s",
        datefmt="%H:%M:%S",
    )

    app = QApplication(sys.argv)
    app.setApplicationName("DF Signal Finder")
    app.setOrganizationName("RadioDF")
    app.setFont(QFont("Segoe UI", 9))

    apply_dark_theme(app)

    from ui.main_window import MainWindow
    win = MainWindow()
    win.show()

    sys.exit(app.exec_())


if __name__ == "__main__":
    main()
