"""
CADANEST Modern Dark Theme (PySide6 / Qt6)
Tailored for professional CAD / CAM / Sheet Metal workstations.
"""

DARK_THEME_QSS = """
/* Global Window & Typography */
QMainWindow, QDialog, QWidget {
    background-color: #0E1017;
    color: #E2E8F0;
    font-family: "Segoe UI", -apple-system, BlinkMacSystemFont, Roboto, sans-serif;
    font-size: 12px;
}

/* Splitters */
QSplitter::handle {
    background-color: #1E2333;
}
QSplitter::handle:horizontal {
    width: 3px;
}
QSplitter::handle:vertical {
    height: 3px;
}
QSplitter::handle:hover {
    background-color: #0084FF;
}

/* Scrollbars */
QScrollBar:vertical {
    background: #11131B;
    width: 8px;
    margin: 0;
    border-radius: 4px;
}
QScrollBar::handle:vertical {
    background: #2D3449;
    min-height: 20px;
    border-radius: 4px;
}
QScrollBar::handle:vertical:hover {
    background: #0084FF;
}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {
    height: 0px;
}
QScrollBar:horizontal {
    background: #11131B;
    height: 8px;
    margin: 0;
    border-radius: 4px;
}
QScrollBar::handle:horizontal {
    background: #2D3449;
    min-width: 20px;
    border-radius: 4px;
}
QScrollBar::handle:horizontal:hover {
    background: #0084FF;
}
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {
    width: 0px;
}

/* Menu Bar & Menus */
QMenuBar {
    background-color: #141722;
    color: #CBD5E1;
    border-bottom: 1px solid #202636;
    padding: 2px 6px;
    font-weight: 500;
}
QMenuBar::item {
    background: transparent;
    padding: 6px 10px;
    border-radius: 4px;
}
QMenuBar::item:selected {
    background-color: #1E2436;
    color: #FFFFFF;
}
QMenu {
    background-color: #141722;
    color: #CBD5E1;
    border: 1px solid #2A324B;
    padding: 4px;
    border-radius: 6px;
}
QMenu::item {
    padding: 6px 24px 6px 12px;
    border-radius: 4px;
}
QMenu::item:selected {
    background-color: #0084FF;
    color: #FFFFFF;
}
QMenu::separator {
    height: 1px;
    background-color: #23293D;
    margin: 4px 6px;
}

/* Buttons */
QPushButton {
    background-color: #1A2030;
    color: #F1F5F9;
    border: 1px solid #28324B;
    border-radius: 6px;
    padding: 6px 14px;
    font-weight: 600;
    font-size: 12px;
}
QPushButton:hover {
    background-color: #242E46;
    border-color: #3B496C;
}
QPushButton:pressed {
    background-color: #151A27;
}
QPushButton:disabled {
    background-color: #12151F;
    color: #55607A;
    border-color: #1C2233;
}

/* Primary Accent Buttons */
QPushButton#primaryBtn {
    background-color: #0084FF;
    color: #FFFFFF;
    border: 1px solid #0070D6;
}
QPushButton#primaryBtn:hover {
    background-color: #1A92FF;
    border-color: #33A1FF;
}
QPushButton#primaryBtn:pressed {
    background-color: #006AC7;
}

/* Success Action Buttons */
QPushButton#successBtn {
    background-color: #059669;
    color: #FFFFFF;
    border: 1px solid #047857;
}
QPushButton#successBtn:hover {
    background-color: #10B981;
}

/* Tool Buttons / Ribbon Buttons */
QToolButton {
    background-color: transparent;
    color: #CBD5E1;
    border: 1px solid transparent;
    border-radius: 5px;
    padding: 5px;
    font-weight: 500;
}
QToolButton:hover {
    background-color: #1D2436;
    border-color: #2D3954;
    color: #FFFFFF;
}
QToolButton:checked {
    background-color: #172B4D;
    border-color: #0084FF;
    color: #38BDF8;
}

/* Tables & Lists */
QTableWidget, QTreeWidget, QListWidget {
    background-color: #121520;
    color: #E2E8F0;
    border: 1px solid #1E2538;
    border-radius: 6px;
    gridline-color: #191E2E;
    selection-background-color: #1E3050;
    selection-color: #38BDF8;
    outline: none;
}
QTableWidget::item, QTreeWidget::item, QListWidget::item {
    padding: 6px 8px;
    border-bottom: 1px solid #161A28;
}
QTableWidget::item:selected, QTreeWidget::item:selected, QListWidget::item:selected {
    background-color: #17253D;
    color: #60A5FA;
    border-left: 2px solid #0084FF;
}
QHeaderView::section {
    background-color: #161A28;
    color: #94A3B8;
    font-weight: 700;
    font-size: 11px;
    text-transform: uppercase;
    letter-spacing: 0.5px;
    padding: 6px 8px;
    border: none;
    border-bottom: 1px solid #232B40;
    border-right: 1px solid #1A1F30;
}

/* Tabs - Modern Clean Floating Pills (No stretching grey bar) */
QTabWidget {
    background-color: #0E121D;
}
QTabWidget::pane {
    border: none;
    background-color: #0E121D;
    top: 0px;
}
QTabBar {
    background-color: transparent;
    border: none;
    margin: 6px 12px;
    qproperty-drawBase: 0;
}
QTabBar::tab {
    background-color: transparent;
    color: #94A3B8;
    padding: 6px 16px;
    font-family: 'Segoe UI', -apple-system, sans-serif;
    font-weight: 600;
    font-size: 11px;
    border-radius: 6px;
    border: none;
    margin-right: 4px;
}
QTabBar::tab:selected {
    background-color: #0284C7;
    color: #FFFFFF;
    font-weight: 700;
    border: 1px solid #38BDF8;
}
QTabBar::tab:hover:!selected {
    background-color: #161D2E;
    color: #F1F5F9;
}

/* SolidWorks Unified Title Bar */
QWidget#swTitleBar {
    background-color: #0E121D;
    border-bottom: 1px solid #1E2538;
}
QPushButton#swToolBtn {
    background-color: transparent;
    color: #94A3B8;
    font-size: 13px;
    border: 1px solid transparent;
    border-radius: 4px;
}
QPushButton#swToolBtn:hover {
    background-color: #1A2234;
    color: #38BDF8;
    border: 1px solid #232B3E;
}
QPushButton#swWinMin, QPushButton#swWinMax {
    background-color: transparent;
    color: #94A3B8;
    border: none;
    font-size: 12px;
    font-weight: 500;
}
QPushButton#swWinMin:hover, QPushButton#swWinMax:hover {
    background-color: #1A2234;
    color: #FFFFFF;
}
QPushButton#swWinClose {
    background-color: transparent;
    color: #94A3B8;
    border: none;
    font-size: 12px;
    font-weight: 500;
}
QPushButton#swWinClose:hover {
    background-color: #DC2626;
    color: #FFFFFF;
}

/* Inputs & Combos */
QLineEdit, QSpinBox, QDoubleSpinBox, QComboBox {
    background-color: #131622;
    color: #F1F5F9;
    border: 1px solid #232B40;
    border-radius: 5px;
    padding: 5px 8px;
}
QLineEdit:focus, QSpinBox:focus, QDoubleSpinBox:focus, QComboBox:focus {
    border-color: #0084FF;
    background-color: #161B2B;
}
QComboBox::drop-down {
    border: none;
    width: 20px;
}
QComboBox QAbstractItemView {
    background-color: #141722;
    color: #E2E8F0;
    border: 1px solid #2D3954;
    selection-background-color: #0084FF;
    selection-color: #FFFFFF;
}

/* Sliders */
QSlider::groove:horizontal {
    height: 4px;
    background: #202638;
    border-radius: 2px;
}
QSlider::sub-page:horizontal {
    background: #0084FF;
    border-radius: 2px;
}
QSlider::handle:horizontal {
    background: #FFFFFF;
    border: 2px solid #0084FF;
    width: 14px;
    margin-top: -5px;
    margin-bottom: -5px;
    border-radius: 7px;
}

/* Status Bar */
QStatusBar {
    background-color: #121520;
    color: #94A3B8;
    border-top: 1px solid #1E2538;
    font-size: 11px;
}
QStatusBar QLabel {
    color: #94A3B8;
}

/* Progress Bar */
QProgressBar {
    background-color: #1A1F30;
    border: 1px solid #2D3954;
    border-radius: 4px;
    text-align: center;
    color: #FFFFFF;
    font-size: 10px;
    font-weight: bold;
}
QProgressBar::chunk {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #0084FF, stop:1 #00E1D9);
    border-radius: 3px;
}

/* Group Boxes / Cards */
QGroupBox {
    border: 1px solid #1E2538;
    border-radius: 6px;
    margin-top: 14px;
    padding-top: 12px;
    font-weight: 700;
    color: #94A3B8;
}
QGroupBox::title {
    subcontrol-origin: margin;
    subcontrol-position: top left;
    left: 10px;
    padding: 0 4px;
    background-color: #0E1017;
}
"""
