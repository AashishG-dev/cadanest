"""
SolidWorks-Style Unified Title Bar & Navigation Bar for CADANEST.
Combines Brand Identity, Inline Menus, Document Breadcrumbs, Quick Tools,
and Frameless Window Controls into a single high-performance 36px header.
Uses crisp QPainter vector icons for guaranteed rendering on all platforms.
"""

from PySide6.QtWidgets import (
    QWidget, QHBoxLayout, QLabel, QToolButton, QPushButton,
    QFrame, QMenu, QSizePolicy
)
from PySide6.QtGui import (
    QAction, QIcon, QFont, QColor, QPainter, QPen, QBrush, QPixmap, QPolygonF
)
from PySide6.QtCore import Qt, Signal, QSize, QPoint, QPointF


def make_title_vector_icon(icon_type: str) -> QIcon:
    """Generate crisp vector CAD icons for title bar actions."""
    def _draw(color_hex):
        pix = QPixmap(18, 18)
        pix.fill(Qt.transparent)
        p = QPainter(pix)
        p.setRenderHint(QPainter.Antialiasing)
        col = QColor(color_hex)
        pen = QPen(col, 1.4)
        pen.setCapStyle(Qt.RoundCap)
        pen.setJoinStyle(Qt.RoundJoin)
        p.setPen(pen)

        if icon_type == "logs":
            # Crisp document sheet with text lines
            p.drawRoundedRect(3, 2, 12, 14, 1.5, 1.5)
            p.drawLine(6, 6, 12, 6)
            p.drawLine(6, 9, 12, 9)
            p.drawLine(6, 12, 10, 12)
        elif icon_type == "prefs":
            # Sleek adjustment sliders / engineering preferences
            p.drawLine(5, 3, 5, 15)
            p.drawLine(9, 3, 9, 15)
            p.drawLine(13, 3, 13, 15)
            p.fillRect(3, 6, 4, 3, col)
            p.fillRect(7, 10, 4, 3, col)
            p.fillRect(11, 5, 4, 3, col)
        elif icon_type == "cube":
            # Isometric 3D part cube
            p.drawLine(9, 3, 15, 6)
            p.drawLine(15, 6, 9, 10)
            p.drawLine(9, 10, 3, 6)
            p.drawLine(3, 6, 9, 3)
            p.drawLine(3, 6, 3, 12)
            p.drawLine(15, 6, 15, 12)
            p.drawLine(9, 10, 9, 16)
            p.drawLine(3, 12, 9, 16)
            p.drawLine(15, 12, 9, 16)
        elif icon_type == "bolt":
            # Cyan CAD bolt
            brush = QBrush(col)
            p.setBrush(brush)
            p.setPen(QPen(col, 0.8))
            poly = QPolygonF([
                QPointF(10, 2),
                QPointF(4, 9),
                QPointF(9, 9),
                QPointF(7, 16),
                QPointF(14, 8),
                QPointF(9, 8)
            ])
            p.drawPolygon(poly)

        p.end()
        return pix

    icon = QIcon(_draw("#94A3B8"))
    icon.addPixmap(_draw("#38BDF8"), QIcon.Active, QIcon.On)
    icon.addPixmap(_draw("#38BDF8"), QIcon.Normal, QIcon.On)
    return icon


class SolidWorksTitleBar(QWidget):
    """
    Unified 36px top navigation header inspired by SolidWorks.
    Houses Brand Logo, Inline Menu Buttons, Document/Part Breadcrumb,
    Quick Utilities, and Custom Windows Window Controls.
    """
    part_jump_requested = Signal(dict)
    preferences_requested = Signal()
    logs_requested = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedHeight(36)
        self.setObjectName("swTitleBar")

        self._doc_name = ""
        self._active_part = None
        self._all_parts = []

        self._init_ui()

    def _init_ui(self):
        layout = QHBoxLayout(self)
        layout.setContentsMargins(10, 0, 0, 0)
        layout.setSpacing(6)

        # ── 1. Brand Identity ───────────────────────────────────────────────
        self.lbl_logo_icon = QLabel()
        bolt_pix = make_title_vector_icon("bolt").pixmap(16, 16)
        self.lbl_logo_icon.setPixmap(bolt_pix)
        self.lbl_logo_icon.setFixedSize(18, 18)
        layout.addWidget(self.lbl_logo_icon)

        self.lbl_logo = QLabel("CADANEST")
        self.lbl_logo.setObjectName("swLogo")
        self.lbl_logo.setStyleSheet("""
            QLabel#swLogo {
                color: #38BDF8;
                font-weight: 800;
                font-size: 12px;
                letter-spacing: 0.8px;
                font-family: 'Segoe UI', -apple-system, sans-serif;
            }
        """)
        layout.addWidget(self.lbl_logo)

        # Divider
        div1 = QFrame()
        div1.setFrameShape(QFrame.VLine)
        div1.setFixedHeight(16)
        div1.setStyleSheet("color: #1E2638;")
        layout.addWidget(div1)

        # ── 2. Inline Menu Buttons ──────────────────────────────────────────
        self.btn_file = self._create_menu_button("File")
        self.btn_edit = self._create_menu_button("Edit")
        self.btn_view = self._create_menu_button("View")
        self.btn_tools = self._create_menu_button("Tools")
        self.btn_advanced = self._create_menu_button("Advanced")

        layout.addWidget(self.btn_file)
        layout.addWidget(self.btn_edit)
        layout.addWidget(self.btn_view)
        layout.addWidget(self.btn_tools)
        layout.addWidget(self.btn_advanced)

        # Expandable spacer to center
        layout.addStretch(1)

        # ── 3. Center Breadcrumb Document Context ───────────────────────────
        self.btn_breadcrumb = QPushButton("No Model Loaded")
        self.btn_breadcrumb.setIcon(make_title_vector_icon("cube"))
        self.btn_breadcrumb.setIconSize(QSize(14, 14))
        self.btn_breadcrumb.setObjectName("swBreadcrumb")
        self.btn_breadcrumb.setCursor(Qt.PointingHandCursor)
        self.btn_breadcrumb.setStyleSheet("""
            QPushButton#swBreadcrumb {
                background-color: #141A29;
                color: #94A3B8;
                font-size: 11px;
                font-weight: 600;
                padding: 4px 14px;
                border: 1px solid #232B3E;
                border-radius: 6px;
                max-width: 480px;
            }
            QPushButton#swBreadcrumb:hover {
                background-color: #1A2235;
                color: #38BDF8;
                border-color: #0284C7;
            }
        """)
        self.btn_breadcrumb.clicked.connect(self._on_breadcrumb_clicked)
        layout.addWidget(self.btn_breadcrumb)

        # Expandable spacer to right
        layout.addStretch(1)

        # ── 4. Quick Action Utilities (Vector Icons) ────────────────────────
        self.btn_logs = QPushButton()
        self.btn_logs.setIcon(make_title_vector_icon("logs"))
        self.btn_logs.setIconSize(QSize(16, 16))
        self.btn_logs.setToolTip("Real-Time System & Geometry Logs (Ctrl+L)")
        self.btn_logs.setFixedSize(28, 28)
        self.btn_logs.setObjectName("swToolBtn")
        self.btn_logs.clicked.connect(self.logs_requested.emit)
        layout.addWidget(self.btn_logs)

        self.btn_prefs = QPushButton()
        self.btn_prefs.setIcon(make_title_vector_icon("prefs"))
        self.btn_prefs.setIconSize(QSize(16, 16))
        self.btn_prefs.setToolTip("Preferences & Settings")
        self.btn_prefs.setFixedSize(28, 28)
        self.btn_prefs.setObjectName("swToolBtn")
        self.btn_prefs.clicked.connect(self.preferences_requested.emit)
        layout.addWidget(self.btn_prefs)

        # Divider
        div2 = QFrame()
        div2.setFrameShape(QFrame.VLine)
        div2.setFixedHeight(16)
        div2.setStyleSheet("color: #1E2638;")
        layout.addWidget(div2)

        # ── 5. Frameless Windows Control Buttons ────────────────────────────
        self.btn_min = QPushButton("─")
        self.btn_min.setToolTip("Minimize")
        self.btn_min.setFixedSize(40, 36)
        self.btn_min.setObjectName("swWinMin")
        self.btn_min.clicked.connect(self._on_minimize_clicked)
        layout.addWidget(self.btn_min)

        self.btn_max = QPushButton("□")
        self.btn_max.setToolTip("Maximize")
        self.btn_max.setFixedSize(40, 36)
        self.btn_max.setObjectName("swWinMax")
        self.btn_max.clicked.connect(self._on_maximize_clicked)
        layout.addWidget(self.btn_max)

        self.btn_close = QPushButton("✕")
        self.btn_close.setToolTip("Close")
        self.btn_close.setFixedSize(40, 36)
        self.btn_close.setObjectName("swWinClose")
        self.btn_close.clicked.connect(self._on_close_clicked)
        layout.addWidget(self.btn_close)

    def _create_menu_button(self, title: str) -> QToolButton:
        btn = QToolButton(self)
        btn.setText(title)
        btn.setPopupMode(QToolButton.InstantPopup)
        btn.setObjectName("swMenuBtn")
        btn.setStyleSheet("""
            QToolButton#swMenuBtn {
                background: transparent;
                color: #94A3B8;
                font-size: 11px;
                font-weight: 600;
                padding: 4px 8px;
                border: none;
                border-radius: 4px;
            }
            QToolButton#swMenuBtn:hover {
                background-color: #1A2234;
                color: #F1F5F9;
            }
            QToolButton#swMenuBtn::menu-indicator {
                image: none;
                width: 0px;
            }
        """)
        return btn

    def set_document(self, doc_name: str, parts: list = None):
        """Update breadcrumb when a CAD model/assembly is loaded."""
        self._doc_name = doc_name
        self._all_parts = parts or []
        self._update_breadcrumb_text()

    def set_active_part(self, part_data: dict, all_parts: list = None):
        """Update breadcrumb when an active part is selected."""
        self._active_part = part_data
        if all_parts is not None:
            self._all_parts = all_parts
        self._update_breadcrumb_text()

    def clear_document(self):
        """Reset breadcrumb to default idle state."""
        self._doc_name = ""
        self._active_part = None
        self._all_parts = []
        self.btn_breadcrumb.setText("No Model Loaded")
        self.btn_breadcrumb.setIcon(make_title_vector_icon("cube"))
        self.btn_breadcrumb.setStyleSheet("""
            QPushButton#swBreadcrumb {
                background-color: #141A29;
                color: #94A3B8;
                font-size: 11px;
                font-weight: 600;
                padding: 4px 14px;
                border: 1px solid #232B3E;
                border-radius: 6px;
            }
        """)

    def _update_breadcrumb_text(self):
        if not self._doc_name:
            self.btn_breadcrumb.setText("No Model Loaded")
            return

        doc_base = self._doc_name.split("/")[-1].split("\\")[-1]
        if not self._active_part:
            count = len(self._all_parts)
            self.btn_breadcrumb.setText(f"{doc_base} ({count} Parts) ▾")
        else:
            part_name = self._active_part.get("name", "Part")
            th = self._active_part.get("thickness", 0.0)
            mat = self._active_part.get("material", "Steel")
            th_str = f"{th:.1f}mm" if th > 0 else ""
            meta_str = f" ({th_str} {mat})".strip() if th_str or mat else ""
            self.btn_breadcrumb.setText(f"{doc_base}  ›  {part_name}{meta_str} ▾")

        self.btn_breadcrumb.setStyleSheet("""
            QPushButton#swBreadcrumb {
                background-color: #141A29;
                color: #E2E8F0;
                font-size: 11px;
                font-weight: 600;
                padding: 4px 14px;
                border: 1px solid #0284C7;
                border-radius: 6px;
            }
            QPushButton#swBreadcrumb:hover {
                background-color: #1A2235;
                color: #38BDF8;
                border-color: #38BDF8;
            }
        """)

    def _on_breadcrumb_clicked(self):
        """Show dropdown list of parts to quick-switch."""
        if not self._all_parts:
            return

        menu = QMenu(self)
        menu.setStyleSheet("""
            QMenu {
                background-color: #141A29;
                color: #E2E8F0;
                border: 1px solid #232B3E;
                padding: 4px;
                font-size: 11px;
            }
            QMenu::item {
                padding: 5px 20px;
                border-radius: 4px;
            }
            QMenu::item:selected {
                background-color: #0284C7;
                color: #FFFFFF;
            }
        """)

        # Add assembly root action
        act_asm = menu.addAction(f"All Assembly Parts ({len(self._all_parts)})")
        act_asm.setIcon(make_title_vector_icon("cube"))
        act_asm.triggered.connect(lambda: self.part_jump_requested.emit({}))

        menu.addSeparator()

        for p in self._all_parts[:30]:
            name = p.get("name", "Part")
            th = p.get("thickness", 0.0)
            act = menu.addAction(f"{name}  [{th:.1f}mm]")
            act.setIcon(make_title_vector_icon("cube"))
            act.triggered.connect(lambda checked=False, part=p: self.part_jump_requested.emit(part))

        if len(self._all_parts) > 30:
            menu.addSeparator()
            act_more = menu.addAction(f"... and {len(self._all_parts) - 30} more parts (see Parts Panel)")
            act_more.setEnabled(False)

        menu.exec(self.btn_breadcrumb.mapToGlobal(QPoint(0, self.btn_breadcrumb.height() + 2)))

    def update_maximize_state(self, is_maximized: bool):
        """Toggle maximize / restore button glyph."""
        if is_maximized:
            self.btn_max.setText("❐")
            self.btn_max.setToolTip("Restore")
        else:
            self.btn_max.setText("□")
            self.btn_max.setToolTip("Maximize")

    def _on_minimize_clicked(self):
        win = self.window()
        if win:
            win.showMinimized()

    def _on_maximize_clicked(self):
        win = self.window()
        if win:
            if win.isMaximized():
                win.showNormal()
                self.update_maximize_state(False)
            else:
                win.showMaximized()
                self.update_maximize_state(True)

    def _on_close_clicked(self):
        win = self.window()
        if win:
            win.close()

    # ── Window Dragging & Double-Click Maximize ──────────────────────────────
    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            wh = self.window().windowHandle()
            if wh:
                wh.startSystemMove()
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseDoubleClickEvent(self, event):
        if event.button() == Qt.LeftButton:
            self._on_maximize_clicked()
            event.accept()
            return
        super().mouseDoubleClickEvent(event)
