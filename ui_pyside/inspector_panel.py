"""
CADANEST Dynamic Inspector & Configuration Panel
Switches dynamically based on active tab:
- Tab 0 (3D View): Part Properties, 3D Inspection, Sheet Metal Parameters & Unfold
- Tab 1 (Flat 2D): Flat Pattern Metrics, Bend Specifications, 2D Exports
- Tab 2 (Nesting): Sheet Presets, Spacing/Margins, Rotations, Auto-Nesting Solver & Exports
Full scrollable, resizable, and collapsible design with zero UI clipping.
"""

import math
from PySide6.QtCore import Qt, Signal, QSize, QPointF, QObject, QEvent, QTimer
from PySide6.QtGui import (
    QColor, QPen, QBrush, QPolygonF, QIcon, QPixmap, QPainter, QFont
)
from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel,
    QGroupBox, QDoubleSpinBox, QSpinBox, QSlider, QComboBox,
    QPushButton, QFormLayout, QCheckBox, QFrame,
    QStackedWidget, QScrollArea, QToolButton, QProgressBar,
    QGraphicsDropShadowEffect, QAbstractSpinBox, QSizePolicy
)
from backend.config import load_user_bend_style, save_user_bend_style


class WheelScrollForwarder(QObject):
    """
    Event filter installed on interactive controls (SpinBox, ComboBox, Slider).
    Prevents mouse wheel hovering from accidentally altering values.
    Instead, forwards the wheel event directly to the parent QScrollArea vertical scrollbar.
    """
    def __init__(self, scroll_area: QScrollArea, parent=None):
        super().__init__(parent)
        self.scroll_area = scroll_area

    def eventFilter(self, obj, event):
        if event.type() == QEvent.Wheel:
            if self.scroll_area and self.scroll_area.verticalScrollBar():
                self.scroll_area.verticalScrollBar().wheelEvent(event)
            return True
        return super().eventFilter(obj, event)


class VerticalOnlyScrollArea(QScrollArea):
    """QScrollArea strictly constrained to vertical scrolling; prevents horizontal shift on focus/clicks."""
    def __init__(self, parent=None):
        super().__init__(parent)
        self.horizontalScrollBar().valueChanged.connect(self._lock_horizontal)

    def _lock_horizontal(self, val):
        if val != 0:
            self.horizontalScrollBar().setValue(0)

    def scrollContentsBy(self, dx, dy):
        super().scrollContentsBy(0, dy)

    def ensureVisible(self, x, y, xmargin=50, ymargin=50):
        super().ensureVisible(0, y, 0, ymargin)


def make_taskpane_icon(kind: str) -> QIcon:
    """Generates crisp vector CAD icons for SolidWorks-style Task Pane tab buttons."""
    pix = QPixmap(28, 28)
    pix.fill(Qt.transparent)
    p = QPainter(pix)
    p.setRenderHint(QPainter.Antialiasing, True)

    if kind == "part_3d":
        # 3D isometric part / solid cube with shaded faces
        top = QPolygonF([QPointF(14, 4), QPointF(24, 9), QPointF(14, 14), QPointF(4, 9)])
        p.setPen(QPen(QColor("#7DD3FC"), 1.2))
        p.setBrush(QBrush(QColor("#0284C7")))
        p.drawPolygon(top)
        left = QPolygonF([QPointF(4, 9), QPointF(14, 14), QPointF(14, 24), QPointF(4, 19)])
        p.setPen(QPen(QColor("#38BDF8"), 1.2))
        p.setBrush(QBrush(QColor("#0369A1")))
        p.drawPolygon(left)
        right = QPolygonF([QPointF(14, 14), QPointF(24, 9), QPointF(24, 19), QPointF(14, 24)])
        p.setPen(QPen(QColor("#0284C7"), 1.2))
        p.setBrush(QBrush(QColor("#075985")))
        p.drawPolygon(right)

    elif kind == "flat_bends":
        # Unfolded sheet metal blank with dashed bend line
        p.setPen(QPen(QColor("#34D399"), 1.3))
        p.setBrush(QBrush(QColor(16, 185, 129, 45)))
        p.drawRoundedRect(4, 4, 20, 20, 2, 2)
        dashed_pen = QPen(QColor("#FBBF24"), 1.3, Qt.DashLine)
        p.setPen(dashed_pen)
        p.drawLine(4, 14, 24, 14)
        p.setPen(QPen(QColor("#F59E0B"), 1.2))
        p.drawLine(12, 11, 14, 14)
        p.drawLine(14, 14, 16, 11)

    elif kind == "nesting":
        # Nesting sheet with multiple tightly packed interlocking blanks
        p.setPen(QPen(QColor("#475569"), 1.2))
        p.setBrush(QBrush(QColor(15, 23, 42, 200)))
        p.drawRect(3, 3, 22, 22)
        # Blank 1 (cyan L-shape)
        p.setPen(QPen(QColor("#38BDF8"), 1.0))
        p.setBrush(QBrush(QColor(56, 189, 248, 170)))
        p.drawPolygon(QPolygonF([QPointF(5, 5), QPointF(15, 5), QPointF(15, 9), QPointF(10, 9), QPointF(10, 15), QPointF(5, 15)]))
        # Blank 2 (amber block)
        p.setPen(QPen(QColor("#F59E0B"), 1.0))
        p.setBrush(QBrush(QColor(245, 158, 11, 170)))
        p.drawPolygon(QPolygonF([QPointF(17, 5), QPointF(23, 5), QPointF(23, 16), QPointF(17, 16)]))
        # Blank 3 (emerald block)
        p.setPen(QPen(QColor("#10B981"), 1.0))
        p.setBrush(QBrush(QColor(16, 185, 129, 170)))
        p.drawPolygon(QPolygonF([QPointF(5, 17), QPointF(15, 17), QPointF(15, 23), QPointF(5, 23)]))

    elif kind == "export":
        # Sheet export tray and download arrow
        p.setPen(QPen(QColor("#38BDF8"), 1.3))
        p.drawLine(5, 18, 5, 23)
        p.drawLine(5, 23, 23, 23)
        p.drawLine(23, 23, 23, 18)
        p.drawLine(14, 5, 14, 17)
        p.drawLine(10, 13, 14, 17)
        p.drawLine(18, 13, 14, 17)

    p.end()
    return QIcon(pix)


COMMON_MATERIALS = [
    "Mild Steel",
    "SS304",
    "SS316",
    "AL6061",
    "AL5052",
    "CRCA Sheet",
    "GI",
    "Copper",
    "Brass"
]


class InspectorPanel(QWidget):
    """
    Dynamic contextual inspector panel adapting to 3D, Flatten, and Nesting workflows.
    """

    unfold_clicked = Signal(float)              # Emits k_factor
    nest_clicked = Signal(dict)                 # Emits quick nesting settings dict
    continuous_nest_start = Signal(dict)        # Emits settings dict to start while-true continuous solver
    continuous_nest_stop = Signal()             # Emits to stop continuous solver
    export_clicked = Signal(str)                # Emits export format ("dxf" or "svg")
    part_updated = Signal(dict)                 # Emits updated part properties
    collapse_requested = Signal()               # Emits when user clicks collapse/close
    collapse_toggled = Signal(bool)             # Emits True when collapsed, False when expanded
    export_sheet_dxf_clicked = Signal()
    export_all_dxf_clicked = Signal()
    export_csv_clicked = Signal()
    copy_bends_clicked = Signal()
    bend_style_changed = Signal(dict)           # Emits bend line styling parameters dict
    export_scope_dialog_requested = Signal()    # Emits when user clicks export in taskpane

    def __init__(self, parent=None):
        super().__init__(parent)
        self._current_part = None
        self._updating = False
        self.is_collapsed = True
        self.is_pinned = False
        self.active_tab_index = 0
        self.setObjectName("inspector_popup")
        self._init_ui()

    def _init_ui(self):
        # ── 1. Floating Rail (Docked at upper-right, height: 148px only, zero black bar below!) ──
        self.task_pane_strip = QWidget(self.parent())
        self.task_pane_strip.setObjectName("task_pane_rail")
        self.task_pane_strip.setFixedSize(36, 148)
        self.task_pane_strip.setStyleSheet("""
            QWidget#task_pane_rail {
                background-color: rgba(15, 23, 42, 0.94);
                border: 1px solid #1E293B;
                border-right: none;
                border-top-left-radius: 6px;
                border-bottom-left-radius: 6px;
            }
            QToolButton {
                background: #111827;
                border: 1px solid #1F293D;
                border-radius: 4px;
                padding: 2px;
            }
            QToolButton:hover {
                background: #1E293B;
                border-color: #38BDF8;
            }
            QToolButton:checked {
                background: #0284C7;
                border-color: #38BDF8;
            }
        """)
        rail_layout = QVBoxLayout(self.task_pane_strip)
        rail_layout.setContentsMargins(2, 6, 2, 6)
        rail_layout.setSpacing(4)

        # Button 0: 3D Part Config & Parameters
        self.btn_tab_3d = QToolButton()
        self.btn_tab_3d.setIcon(make_taskpane_icon("part_3d"))
        self.btn_tab_3d.setIconSize(QSize(22, 22))
        self.btn_tab_3d.setFixedSize(30, 30)
        self.btn_tab_3d.setCheckable(True)
        self.btn_tab_3d.setToolTip("Part & 3D Parameters (Ctrl+I)")
        self.btn_tab_3d.clicked.connect(lambda: self._on_rail_tab_clicked(0))
        rail_layout.addWidget(self.btn_tab_3d, 0, Qt.AlignHCenter)

        # Button 1: Flat Pattern & Bends
        self.btn_tab_flat = QToolButton()
        self.btn_tab_flat.setIcon(make_taskpane_icon("flat_bends"))
        self.btn_tab_flat.setIconSize(QSize(22, 22))
        self.btn_tab_flat.setFixedSize(30, 30)
        self.btn_tab_flat.setCheckable(True)
        self.btn_tab_flat.setToolTip("Flat Pattern & Bend Specifications")
        self.btn_tab_flat.clicked.connect(lambda: self._on_rail_tab_clicked(1))
        rail_layout.addWidget(self.btn_tab_flat, 0, Qt.AlignHCenter)

        # Button 2: Nesting Engine & Solver
        self.btn_tab_nesting = QToolButton()
        self.btn_tab_nesting.setIcon(make_taskpane_icon("nesting"))
        self.btn_tab_nesting.setIconSize(QSize(22, 22))
        self.btn_tab_nesting.setFixedSize(30, 30)
        self.btn_tab_nesting.setCheckable(True)
        self.btn_tab_nesting.setToolTip("Nesting Engine & Optimization")
        self.btn_tab_nesting.clicked.connect(lambda: self._on_rail_tab_clicked(2))
        rail_layout.addWidget(self.btn_tab_nesting, 0, Qt.AlignHCenter)

        # Button 3: Export Scope
        self.btn_tab_export = QToolButton()
        self.btn_tab_export.setIcon(make_taskpane_icon("export"))
        self.btn_tab_export.setIconSize(QSize(22, 22))
        self.btn_tab_export.setFixedSize(30, 30)
        self.btn_tab_export.setToolTip("Shop-Floor Production Export Dialog")
        self.btn_tab_export.clicked.connect(self.export_scope_dialog_requested.emit)
        rail_layout.addWidget(self.btn_tab_export, 0, Qt.AlignHCenter)

        # ── 2. Self is the Floating Popup Drawer ─────────────────────────────
        self.setFixedWidth(350)
        self.setStyleSheet("""
            QWidget#inspector_popup {
                background-color: #0E121E;
                border: 1px solid #1E293B;
                border-radius: 6px;
            }
        """)
        shadow = QGraphicsDropShadowEffect(self)
        shadow.setBlurRadius(24)
        shadow.setColor(QColor(0, 0, 0, 160))
        shadow.setOffset(-4, 4)
        self.setGraphicsEffect(shadow)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        # Top Panel Title Bar & Collapse Toggle (SolidWorks style)
        self.title_bar = QWidget()
        self.title_bar.setFixedHeight(34)
        self.title_bar.setStyleSheet("""
            QWidget {
                background-color: #0E121E;
                border-bottom: 1px solid #1E2333;
                border-top-left-radius: 6px;
                border-top-right-radius: 6px;
            }
        """)
        tb_layout = QHBoxLayout(self.title_bar)
        tb_layout.setContentsMargins(8, 4, 8, 4)
        tb_layout.setSpacing(6)

        self.btn_collapse = QToolButton()
        self.btn_collapse.setText("⮞")
        self.btn_collapse.setToolTip("Close Popup Panel (Ctrl+I)")
        self.btn_collapse.setStyleSheet("""
            QToolButton {
                color: #94A3B8;
                background: #141724;
                border: 1px solid #1E293B;
                font-weight: bold;
                font-size: 11px;
                padding: 2px 6px;
                border-radius: 4px;
            }
            QToolButton:hover {
                color: #FFFFFF;
                background: #0284C7;
                border-color: #38BDF8;
            }
        """)
        self.btn_collapse.clicked.connect(lambda: self.set_collapsed(True))
        tb_layout.addWidget(self.btn_collapse)

        self.lbl_panel_icon = QLabel("📦")
        tb_layout.addWidget(self.lbl_panel_icon)

        self.lbl_panel_title = QLabel("3D & PART CONFIG")
        self.lbl_panel_title.setStyleSheet("font-weight: 700; color: #38BDF8; font-size: 11px; letter-spacing: 0.5px;")
        tb_layout.addWidget(self.lbl_panel_title)

        tb_layout.addStretch(1)

        self.btn_pin = QToolButton()
        self.btn_pin.setText("📍")
        self.btn_pin.setCheckable(True)
        self.btn_pin.setChecked(False)
        self.btn_pin.setToolTip("Pin Popup (Stay Open)")
        self.btn_pin.setStyleSheet("""
            QToolButton {
                color: #94A3B8;
                background: transparent;
                border: 1px solid transparent;
                font-size: 11px;
                padding: 2px 4px;
                border-radius: 3px;
            }
            QToolButton:hover {
                background: #1E293B;
                border-color: #38BDF8;
            }
            QToolButton:checked {
                color: #38BDF8;
                background: #162032;
                border-color: #0284C7;
            }
        """)
        self.btn_pin.toggled.connect(self._on_pin_toggled)
        tb_layout.addWidget(self.btn_pin)

        layout.addWidget(self.title_bar, 0)

        # Dynamic Stacked Widget
        self.stack = QStackedWidget()

        # Page 0: 3D Viewport & Flattening Controls
        self.page_3d = self._build_page_3d()
        self.stack.addWidget(self.page_3d)

        # Page 1: 2D Flat Pattern & Bends
        self.page_flat = self._build_page_flat()
        self.stack.addWidget(self.page_flat)

        # Page 2: Nesting Configuration & Solver
        self.page_nesting = self._build_page_nesting()
        self.stack.addWidget(self.page_nesting)

        layout.addWidget(self.stack, 1)

        # Load and apply user's saved bend style preferences
        self.set_bend_style_config(load_user_bend_style())

        self.hide()

    def reposition(self):
        """Anchors floating rail and popup relative to parent (center_tabs)."""
        p = self.parent()
        if not p:
            return
        tab_h = 0
        if hasattr(p, "tabBar") and p.tabBar().isVisible():
            tab_h = p.tabBar().height()

        rx = p.width() - 36
        ry = tab_h + 8
        self.task_pane_strip.move(rx, ry)
        self.task_pane_strip.raise_()

        pop_w = min(460, max(390, int(p.width() * 0.28)))
        pop_h = max(200, p.height() - ry - 8)
        self.setGeometry(rx - pop_w - 2, ry, pop_w, pop_h)
        if not self.is_collapsed:
            self.raise_()
            self.task_pane_strip.raise_()

    def _on_rail_tab_clicked(self, tab_index: int):
        """SolidWorks flyout behavior: clicking active tab closes; clicking inactive switches & opens."""
        if self.is_collapsed:
            self.set_active_tab(tab_index)
            self.set_collapsed(False)
        else:
            if self.active_tab_index == tab_index:
                self.set_collapsed(True)
            else:
                self.set_active_tab(tab_index)

    def _on_pin_toggled(self, checked: bool):
        self.is_pinned = checked
        self.btn_pin.setText("📌" if checked else "📍")

    def set_collapsed(self, collapsed: bool):
        """Toggles between expanded flyout popup and compact floating rail (zero black bar)."""
        new_state = bool(collapsed)
        if self.is_collapsed == new_state:
            return
        self.is_collapsed = new_state
        if self.is_collapsed:
            self.hide()
            self.btn_tab_3d.setChecked(False)
            self.btn_tab_flat.setChecked(False)
            self.btn_tab_nesting.setChecked(False)
        else:
            self.reposition()
            self.show()
            self.raise_()
            self.task_pane_strip.raise_()
            self.set_active_tab(self.active_tab_index)
        self.collapse_toggled.emit(self.is_collapsed)

    def toggle_collapsed(self):
        """Toggles current collapsed state."""
        self.set_collapsed(not self.is_collapsed)

    def open_panel(self, tab_index: int = 1):
        """Expands and displays the inspector panel on the requested tab."""
        self.set_active_tab(tab_index)
        if self.is_collapsed:
            self.set_collapsed(False)
        else:
            self.reposition()
            self.show()
            self.raise_()
            if hasattr(self, "task_pane_strip"):
                self.task_pane_strip.raise_()

    def _wrap_in_scroll(self, content_widget: QWidget) -> QScrollArea:
        """Wraps any panel page in a smooth scroll area so inputs are never cut off."""
        scroll = VerticalOnlyScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        content_widget.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        scroll.setStyleSheet("""
            QScrollArea {
                background-color: transparent;
                border: none;
            }
            QScrollBar:vertical {
                background: #0B0E17;
                width: 6px;
                border-radius: 3px;
                margin-right: 2px;
            }
            QScrollBar::handle:vertical {
                background: #334155;
                border-radius: 3px;
                min-height: 20px;
            }
            QScrollBar::handle:vertical:hover {
                background: #38BDF8;
            }
        """)
        scroll.setWidget(content_widget)

        # Allow comboboxes to adapt flexibly without forcing layout beyond viewport
        for combo in content_widget.findChildren(QComboBox):
            combo.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
            combo.setMinimumContentsLength(8)

        # Forward mouse wheel on inputs to scroll area so values don't change on hover
        forwarder = WheelScrollForwarder(scroll, content_widget)
        for cls in (QAbstractSpinBox, QComboBox, QSlider):
            for ctrl in content_widget.findChildren(cls):
                ctrl.installEventFilter(forwarder)

        return scroll

    # ─────────────────────────────────────────────────────────
    # PAGE 0: 3D B-Rep View & Part Properties
    # ─────────────────────────────────────────────────────────
    def _build_page_3d(self) -> QWidget:
        container = QWidget()
        layout = QVBoxLayout(container)
        layout.setContentsMargins(8, 8, 14, 8)
        layout.setSpacing(10)

        # 1. Part Properties Card (Only Quantity is editable)
        grp_props = QGroupBox("PART PROPERTIES")
        layout_props = QFormLayout(grp_props)
        layout_props.setContentsMargins(8, 10, 10, 8)
        layout_props.setSpacing(7)

        self.lbl_part_name = QLabel("None")
        self.lbl_part_name.setStyleSheet("font-weight: bold; color: #38BDF8; font-size: 11px;")
        self.lbl_part_name.setWordWrap(True)
        layout_props.addRow("Name:", self.lbl_part_name)

        self.lbl_bbox = QLabel("0.0 × 0.0 × 0.0 mm")
        layout_props.addRow("Dimensions:", self.lbl_bbox)

        self.lbl_material = QLabel("Mild Steel")
        self.lbl_material.setStyleSheet("color: #CBD5E1; font-weight: 500;")
        layout_props.addRow("Material:", self.lbl_material)

        self.lbl_thickness = QLabel("2.00 mm")
        self.lbl_thickness.setStyleSheet("color: #CBD5E1; font-weight: 500;")
        layout_props.addRow("Thickness:", self.lbl_thickness)

        self.spin_quantity = QSpinBox()
        self.spin_quantity.setRange(1, 10000)
        self.spin_quantity.setValue(1)
        self.spin_quantity.valueChanged.connect(self._on_quantity_changed)
        layout_props.addRow("Quantity:", self.spin_quantity)

        self.lbl_bends = QLabel("0 bends")
        layout_props.addRow("Bends:", self.lbl_bends)

        self.lbl_weight = QLabel("0.000 kg")
        layout_props.addRow("Est. Weight:", self.lbl_weight)

        layout.addWidget(grp_props)
        layout.addStretch(1)
        return self._wrap_in_scroll(container)

    # ─────────────────────────────────────────────────────────
    # PAGE 1: 2D Flat Pattern & Bends
    # ─────────────────────────────────────────────────────────
    def _build_page_flat(self) -> QWidget:
        container = QWidget()
        layout = QVBoxLayout(container)
        layout.setContentsMargins(8, 8, 14, 8)
        layout.setSpacing(10)

        # 1. Flat Geometry Metrics
        grp_geo = QGroupBox("FLAT PATTERN METRICS")
        layout_geo = QFormLayout(grp_geo)
        layout_geo.setContentsMargins(8, 10, 10, 8)
        layout_geo.setSpacing(7)

        self.lbl_flat_dims = QLabel("—")
        self.lbl_flat_dims.setStyleSheet("font-weight: bold; color: #38BDF8;")
        layout_geo.addRow("Flat Size:", self.lbl_flat_dims)

        self.lbl_flat_area = QLabel("—")
        layout_geo.addRow("Blank Area:", self.lbl_flat_area)

        self.lbl_flat_cut_len = QLabel("—")
        layout_geo.addRow("Cut Perimeter:", self.lbl_flat_cut_len)

        self.lbl_flat_holes = QLabel("—")
        layout_geo.addRow("Cutout Loops:", self.lbl_flat_holes)

        self.lbl_flat_bends = QLabel("—")
        layout_geo.addRow("Bend Lines:", self.lbl_flat_bends)

        layout.addWidget(grp_geo)

        # 2. Bend Specification Details
        grp_bends = QGroupBox("BEND SPECIFICATIONS")
        layout_bends = QVBoxLayout(grp_bends)
        layout_bends.setContentsMargins(10, 12, 10, 10)
        layout_bends.setSpacing(8)

        self.lbl_bend_k = QLabel("Active K-Factor: 0.33 (Neutral Axis)")
        self.lbl_bend_k.setStyleSheet("color: #10B981; font-weight: 600;")
        layout_bends.addWidget(self.lbl_bend_k)

        self.lbl_bend_thk = QLabel("Sheet Thickness: 2.00 mm")
        self.lbl_bend_thk.setStyleSheet("color: #CBD5E1;")
        layout_bends.addWidget(self.lbl_bend_thk)

        btn_copy = QPushButton("📋 Copy Bend Sequence Table")
        btn_copy.clicked.connect(self.copy_bends_clicked.emit)
        layout_bends.addWidget(btn_copy)

        layout.addWidget(grp_bends)

        # 3. Bend Line Configuration & Styles
        grp_bend_style = QGroupBox("BEND LINE STYLES & NOTATION")
        layout_bs = QVBoxLayout(grp_bend_style)
        layout_bs.setContentsMargins(10, 12, 10, 10)
        layout_bs.setSpacing(8)

        # Style Toggle Buttons (DOTTED-DASH vs TICKS)
        style_btn_layout = QHBoxLayout()
        style_btn_layout.setSpacing(4)
        self.btn_style_dashed = QPushButton("DOTTED-DASH")
        self.btn_style_dashed.setCheckable(True)
        self.btn_style_dashed.setChecked(True)
        self.btn_style_dashed.setStyleSheet("""
            QPushButton {
                background: #1E293B; color: #94A3B8; font-weight: 700; font-size: 10px; padding: 6px 4px; border-radius: 4px; border: 1px solid #334155;
            }
            QPushButton:checked {
                background: #0284C7; color: #FFFFFF; border-color: #38BDF8;
            }
        """)
        self.btn_style_ticks = QPushButton("TICKS / NOTCHES")
        self.btn_style_ticks.setCheckable(True)
        self.btn_style_ticks.setStyleSheet("""
            QPushButton {
                background: #1E293B; color: #94A3B8; font-weight: 700; font-size: 10px; padding: 6px 4px; border-radius: 4px; border: 1px solid #334155;
            }
            QPushButton:checked {
                background: #0284C7; color: #FFFFFF; border-color: #38BDF8;
            }
        """)

        def _on_dashed_toggle():
            self.btn_style_dashed.setChecked(True)
            self.btn_style_ticks.setChecked(False)
            self.widget_tick_opts.setVisible(False)
            self._on_bend_style_input_changed()

        def _on_ticks_toggle():
            self.btn_style_dashed.setChecked(False)
            self.btn_style_ticks.setChecked(True)
            self.widget_tick_opts.setVisible(True)
            self._on_bend_style_input_changed()

        self.btn_style_dashed.clicked.connect(_on_dashed_toggle)
        self.btn_style_ticks.clicked.connect(_on_ticks_toggle)
        style_btn_layout.addWidget(self.btn_style_dashed)
        style_btn_layout.addWidget(self.btn_style_ticks)
        layout_bs.addLayout(style_btn_layout)

        # Tick-specific options container (Visible only when TICKS is checked)
        self.widget_tick_opts = QWidget()
        layout_tick_form = QFormLayout(self.widget_tick_opts)
        layout_tick_form.setContentsMargins(4, 4, 4, 4)
        layout_tick_form.setSpacing(6)

        self.combo_bend_strategy = QComboBox()
        self.combo_bend_strategy.addItems([
            "Boundary Ends (Edge Notches)",
            "Interior Centered (Center Mark)"
        ])
        self.combo_bend_strategy.currentIndexChanged.connect(self._on_bend_strategy_changed)
        layout_tick_form.addRow("Etch Strategy:", self.combo_bend_strategy)

        # Tick Length with Slider + SpinBox
        len_container = QWidget()
        len_layout = QHBoxLayout(len_container)
        len_layout.setContentsMargins(0, 0, 0, 0)
        len_layout.setSpacing(4)
        self.slider_tick_len = QSlider(Qt.Horizontal)
        self.slider_tick_len.setRange(10, 250)
        self.slider_tick_len.setValue(50)
        self.spin_tick_len = QDoubleSpinBox()
        self.spin_tick_len.setRange(1.0, 25.0)
        self.spin_tick_len.setValue(5.0)
        self.spin_tick_len.setSingleStep(0.5)
        self.spin_tick_len.setSuffix(" mm")
        self.slider_tick_len.valueChanged.connect(lambda v: self.spin_tick_len.setValue(v / 10.0))
        self.spin_tick_len.valueChanged.connect(lambda v: self.slider_tick_len.setValue(int(v * 10)))
        self.spin_tick_len.valueChanged.connect(self._on_bend_style_input_changed)
        len_layout.addWidget(self.slider_tick_len, 1)
        len_layout.addWidget(self.spin_tick_len, 0)
        layout_tick_form.addRow("Tick Length:", len_container)

        # Boundary Gap / Offset with Slider + SpinBox
        self.gap_container = QWidget()
        gap_layout = QHBoxLayout(self.gap_container)
        gap_layout.setContentsMargins(0, 0, 0, 0)
        gap_layout.setSpacing(4)
        self.slider_boundary_offset = QSlider(Qt.Horizontal)
        self.slider_boundary_offset.setRange(0, 200)
        self.slider_boundary_offset.setValue(20)
        self.spin_boundary_offset = QDoubleSpinBox()
        self.spin_boundary_offset.setRange(0.0, 20.0)
        self.spin_boundary_offset.setValue(2.0)
        self.spin_boundary_offset.setSingleStep(0.5)
        self.spin_boundary_offset.setSuffix(" mm")
        self.slider_boundary_offset.valueChanged.connect(lambda v: self.spin_boundary_offset.setValue(v / 10.0))
        self.spin_boundary_offset.valueChanged.connect(lambda v: self.slider_boundary_offset.setValue(int(v * 10)))
        self.spin_boundary_offset.valueChanged.connect(self._on_bend_style_input_changed)
        gap_layout.addWidget(self.slider_boundary_offset, 1)
        gap_layout.addWidget(self.spin_boundary_offset, 0)
        self.lbl_boundary_gap = QLabel("Boundary Gap:")
        layout_tick_form.addRow(self.lbl_boundary_gap, self.gap_container)

        self.widget_tick_opts.setVisible(False)
        layout_bs.addWidget(self.widget_tick_opts)

        # Checkbox: Include Bend Lines in Output & View
        self.chk_include_bends = QCheckBox("Include Bend Lines in Output & View")
        self.chk_include_bends.setChecked(True)
        self.chk_include_bends.setStyleSheet("color: #CBD5E1; font-size: 11px;")
        self.chk_include_bends.toggled.connect(self._on_bend_style_input_changed)
        layout_bs.addWidget(self.chk_include_bends)

        # Prominent Apply Bend Style Button
        self.btn_apply_bend_style = QPushButton("⚡ Apply Bend Style")
        self.btn_apply_bend_style.setObjectName("primaryBtn")
        self.btn_apply_bend_style.setStyleSheet("background: #0284C7; color: white; font-weight: 700; font-size: 11px; padding: 7px; border-radius: 4px; margin-top: 4px;")
        self.btn_apply_bend_style.clicked.connect(self._on_apply_bend_style_clicked)
        layout_bs.addWidget(self.btn_apply_bend_style)

        layout.addWidget(grp_bend_style)

        # 4. Export Actions
        grp_exp = QGroupBox("EXPORT DRAWINGS")
        layout_exp = QVBoxLayout(grp_exp)
        layout_exp.setContentsMargins(10, 12, 10, 10)
        layout_exp.setSpacing(8)

        btn_dxf = QPushButton("⚡ Export AutoCAD DXF (*.dxf)")
        btn_dxf.setObjectName("primaryBtn")
        btn_dxf.clicked.connect(lambda: self.export_clicked.emit("dxf"))
        layout_exp.addWidget(btn_dxf)

        btn_svg = QPushButton("⚡ Export Vector SVG (*.svg)")
        btn_svg.clicked.connect(lambda: self.export_clicked.emit("svg"))
        layout_exp.addWidget(btn_svg)

        layout.addWidget(grp_exp)

        layout.addStretch(1)
        return self._wrap_in_scroll(container)

    # ─────────────────────────────────────────────────────────
    # PAGE 2: Nesting Configuration & Solver
    # ─────────────────────────────────────────────────────────
    def _build_page_nesting(self) -> QWidget:
        container = QWidget()
        layout = QVBoxLayout(container)
        layout.setContentsMargins(8, 8, 14, 8)
        layout.setSpacing(10)

        # 1. Workflow Mode & Job Target
        grp_job = QGroupBox("NESTING WORKFLOW & JOB TARGET")
        layout_job = QVBoxLayout(grp_job)
        layout_job.setContentsMargins(8, 10, 10, 8)
        layout_job.setSpacing(7)

        # Mode Toggles (AUTO-FILL vs CUSTOM/FIXED)
        mode_btn_layout = QHBoxLayout()
        mode_btn_layout.setSpacing(4)
        self.btn_mode_autofill = QPushButton("AUTO-FILL SHEET")
        self.btn_mode_autofill.setCheckable(True)
        self.btn_mode_autofill.setChecked(True)
        self.btn_mode_autofill.setStyleSheet("""
            QPushButton {
                background: #1E293B; color: #94A3B8; font-weight: 700; font-size: 10px; padding: 6px 4px; border-radius: 4px; border: 1px solid #334155;
            }
            QPushButton:checked {
                background: #0284C7; color: #FFFFFF; border-color: #38BDF8;
            }
        """)
        self.btn_mode_custom = QPushButton("CUSTOM / FIXED")
        self.btn_mode_custom.setCheckable(True)
        self.btn_mode_custom.setStyleSheet("""
            QPushButton {
                background: #1E293B; color: #94A3B8; font-weight: 700; font-size: 10px; padding: 6px 4px; border-radius: 4px; border: 1px solid #334155;
            }
            QPushButton:checked {
                background: #0284C7; color: #FFFFFF; border-color: #38BDF8;
            }
        """)

        def _on_autofill_toggle():
            self.btn_mode_autofill.setChecked(True)
            self.btn_mode_custom.setChecked(False)
            self.lbl_mode_desc.setText("Auto-Fill active: Solver maximizes sets to fit sheet stock.")

        def _on_custom_toggle():
            self.btn_mode_autofill.setChecked(False)
            self.btn_mode_custom.setChecked(True)
            self.lbl_mode_desc.setText("Custom active: Solver nests exact quantities configured in parts table.")

        self.btn_mode_autofill.clicked.connect(_on_autofill_toggle)
        self.btn_mode_custom.clicked.connect(_on_custom_toggle)
        mode_btn_layout.addWidget(self.btn_mode_autofill)
        mode_btn_layout.addWidget(self.btn_mode_custom)
        layout_job.addLayout(mode_btn_layout)

        self.lbl_mode_desc = QLabel("Auto-Fill active: Solver maximizes sets to fit sheet stock.")
        self.lbl_mode_desc.setStyleSheet("color: #64748B; font-size: 10px; font-style: italic;")
        layout_job.addWidget(self.lbl_mode_desc)

        f_job = QFormLayout()
        f_job.setContentsMargins(0, 4, 0, 0)
        f_job.setSpacing(6)

        self.combo_nest_job = QComboBox()
        self.combo_nest_job.addItem("All Loaded Parts (Unfiltered)", ("ALL", None))
        f_job.addRow("Target Group:", self.combo_nest_job)

        self.spin_sets_multiplier = QSpinBox()
        self.spin_sets_multiplier.setRange(1, 1000)
        self.spin_sets_multiplier.setValue(1)
        self.spin_sets_multiplier.setSuffix(" × Sets")
        f_job.addRow("Production Sets:", self.spin_sets_multiplier)
        layout_job.addLayout(f_job)

        layout.addWidget(grp_job)

        # 2. Raw Sheet & Remnant Specification
        grp_sheet = QGroupBox("RAW SHEET & REMNANTS")
        layout_sheet = QFormLayout(grp_sheet)
        layout_sheet.setContentsMargins(8, 10, 10, 8)
        layout_sheet.setSpacing(7)

        self.combo_presets = QComboBox()
        self.combo_presets.addItems([
            "2500 × 1250 mm (Standard 8×4)",
            "3000 × 1500 mm (Standard 10×5)",
            "2000 × 1000 mm (Compact)",
            "1200 × 1200 mm (Square)",
            "1219 × 2438 mm (4' × 8')",
            "1524 × 3048 mm (5' × 10')",
            "Custom Size..."
        ])
        self.combo_presets.currentIndexChanged.connect(self._on_preset_changed)
        layout_sheet.addRow("Sheet Preset:", self.combo_presets)

        self.spin_sheet_w = QDoubleSpinBox()
        self.spin_sheet_w.setRange(100.0, 10000.0)
        self.spin_sheet_w.setValue(2500.0)
        self.spin_sheet_w.setSuffix(" mm")
        layout_sheet.addRow("Width (X):", self.spin_sheet_w)

        self.spin_sheet_h = QDoubleSpinBox()
        self.spin_sheet_h.setRange(100.0, 10000.0)
        self.spin_sheet_h.setValue(1250.0)
        self.spin_sheet_h.setSuffix(" mm")
        layout_sheet.addRow("Height (Y):", self.spin_sheet_h)

        layout_sheet.setFieldGrowthPolicy(QFormLayout.AllNonFixedFieldsGrow)

        self.combo_capacity_strategy = QComboBox()
        self.combo_capacity_strategy.addItems([
            "+ Sheet Count (Spillover)",
            "+ Sheet Size (Expand)"
        ])
        layout_sheet.addRow("Capacity Exceeded:", self.combo_capacity_strategy)

        self.chk_remnant = QCheckBox("Enable Remnant Sheet / L-Cutout")
        self.chk_remnant.setStyleSheet("color: #CBD5E1; font-size: 11px;")
        layout_sheet.addRow("", self.chk_remnant)

        self.spin_remnant_cut_w = QDoubleSpinBox()
        self.spin_remnant_cut_w.setRange(0.0, 10000.0)
        self.spin_remnant_cut_w.setValue(0.0)
        self.spin_remnant_cut_w.setSuffix(" mm")
        self.spin_remnant_cut_w.setEnabled(False)
        layout_sheet.addRow("Remnant Cutout W:", self.spin_remnant_cut_w)

        self.spin_remnant_cut_h = QDoubleSpinBox()
        self.spin_remnant_cut_h.setRange(0.0, 10000.0)
        self.spin_remnant_cut_h.setValue(0.0)
        self.spin_remnant_cut_h.setSuffix(" mm")
        self.spin_remnant_cut_h.setEnabled(False)
        layout_sheet.addRow("Remnant Cutout H:", self.spin_remnant_cut_h)

        self.chk_remnant.toggled.connect(self.spin_remnant_cut_w.setEnabled)
        self.chk_remnant.toggled.connect(self.spin_remnant_cut_h.setEnabled)

        layout.addWidget(grp_sheet)

        # 3. Cutting & Layout Rules
        grp_rules = QGroupBox("CUTTING & LAYOUT RULES")
        layout_rules = QFormLayout(grp_rules)
        layout_rules.setContentsMargins(10, 12, 10, 10)
        layout_rules.setSpacing(8)
        layout_rules.setFieldGrowthPolicy(QFormLayout.AllNonFixedFieldsGrow)

        self.spin_spacing = QDoubleSpinBox()
        self.spin_spacing.setRange(0.0, 100.0)
        self.spin_spacing.setValue(5.0)
        self.spin_spacing.setSuffix(" mm")
        layout_rules.addRow("Part Spacing:", self.spin_spacing)

        self.spin_margin = QDoubleSpinBox()
        self.spin_margin.setRange(0.0, 100.0)
        self.spin_margin.setValue(5.0)
        self.spin_margin.setSuffix(" mm")
        layout_rules.addRow("Sheet Margin:", self.spin_margin)

        self.combo_rotations = QComboBox()
        self.combo_rotations.addItems([
            "90° Orthogonal",
            "180° Steps Only (Grain Aligned)",
            "0° Fixed Grain (No Rotation)",
            "Free Diagonal (45° Increments)"
        ])
        layout_rules.addRow("Part Rotation:", self.combo_rotations)

        self.chk_part_in_part = QCheckBox("Enable Part-in-Part Hole Nesting")
        self.chk_part_in_part.setChecked(True)
        self.chk_part_in_part.setStyleSheet("color: #38BDF8; font-size: 11px; font-weight: 600;")
        layout_rules.addRow("", self.chk_part_in_part)

        self.chk_grain = QCheckBox("Strict Grain Direction Restriction")
        self.chk_grain.setStyleSheet("color: #94A3B8; font-size: 11px;")
        layout_rules.addRow("", self.chk_grain)

        layout.addWidget(grp_rules)

        # 4. Auto-Nesting Solver Controls
        grp_solver = QGroupBox("AUTO-NESTING SOLVER")
        layout_solver = QVBoxLayout(grp_solver)
        layout_solver.setContentsMargins(10, 12, 10, 10)
        layout_solver.setSpacing(8)

        btn_row = QHBoxLayout()
        btn_row.setSpacing(6)

        self.btn_quick_nest = QPushButton("⚡ Quick Nest")
        self.btn_quick_nest.setObjectName("primaryBtn")
        self.btn_quick_nest.setStyleSheet("padding: 8px; font-weight: 700; font-size: 11px;")
        self.btn_quick_nest.clicked.connect(self._on_quick_nest_clicked)
        btn_row.addWidget(self.btn_quick_nest)

        self.btn_continuous_nest = QPushButton("▶ Continuous Nest")
        self.btn_continuous_nest.setObjectName("successBtn")
        self.btn_continuous_nest.setStyleSheet("padding: 8px; font-weight: 700; font-size: 11px; background: #059669; color: white;")
        self.btn_continuous_nest.clicked.connect(self._on_continuous_nest_clicked)
        btn_row.addWidget(self.btn_continuous_nest)

        layout_solver.addLayout(btn_row)

        self.btn_stop_nest = QPushButton("⏹ Stop Continuous Optimization")
        self.btn_stop_nest.setStyleSheet("background: #DC2626; color: white; font-weight: 700; font-size: 11px; padding: 8px; border-radius: 4px;")
        self.btn_stop_nest.setVisible(False)
        self.btn_stop_nest.clicked.connect(self._on_stop_nest_clicked)
        layout_solver.addWidget(self.btn_stop_nest)

        # Status & Progress Card
        status_card = QWidget()
        status_card.setStyleSheet("background-color: #0F172A; border: 1px solid #1E293B; border-radius: 4px; padding: 6px;")
        sc_layout = QVBoxLayout(status_card)
        sc_layout.setContentsMargins(8, 6, 8, 6)
        sc_layout.setSpacing(4)

        self.lbl_solver_status = QLabel("Ready to nest")
        self.lbl_solver_status.setStyleSheet("color: #94A3B8; font-size: 11px; font-weight: 600;")
        sc_layout.addWidget(self.lbl_solver_status)

        self.lbl_solver_stats = QLabel("Pass: 0  |  Best Util: —")
        self.lbl_solver_stats.setStyleSheet("color: #38BDF8; font-size: 11px; font-weight: 700;")
        sc_layout.addWidget(self.lbl_solver_stats)

        self.pbar_solver = QProgressBar()
        self.pbar_solver.setRange(0, 100)
        self.pbar_solver.setValue(0)
        self.pbar_solver.setTextVisible(False)
        self.pbar_solver.setFixedHeight(6)
        self.pbar_solver.setStyleSheet("""
            QProgressBar {
                background: #1E293B;
                border-radius: 3px;
            }
            QProgressBar::chunk {
                background: #0284C7;
                border-radius: 3px;
            }
        """)
        sc_layout.addWidget(self.pbar_solver)

        layout_solver.addWidget(status_card)
        layout.addWidget(grp_solver)

        # 5. Production Summary & Export
        grp_nest_exp = QGroupBox("PRODUCTION EXPORT")
        layout_nest_exp = QVBoxLayout(grp_nest_exp)
        layout_nest_exp.setContentsMargins(10, 12, 10, 10)
        layout_nest_exp.setSpacing(8)

        self.lbl_nest_util_stat = QLabel("Overall Efficiency: —")
        self.lbl_nest_util_stat.setStyleSheet("font-weight: bold; color: #10B981;")
        layout_nest_exp.addWidget(self.lbl_nest_util_stat)

        self.lbl_nest_sheets_stat = QLabel("Sheets Required: —")
        self.lbl_nest_sheets_stat.setStyleSheet("color: #CBD5E1;")
        layout_nest_exp.addWidget(self.lbl_nest_sheets_stat)

        btn_sheet_dxf = QPushButton("💾 Export Current Sheet DXF")
        btn_sheet_dxf.clicked.connect(self.export_sheet_dxf_clicked.emit)
        layout_nest_exp.addWidget(btn_sheet_dxf)

        btn_all_dxf = QPushButton("📦 Export All Sheets DXF")
        btn_all_dxf.clicked.connect(self.export_all_dxf_clicked.emit)
        layout_nest_exp.addWidget(btn_all_dxf)

        btn_csv = QPushButton("📊 Export Cut List CSV")
        btn_csv.clicked.connect(self.export_csv_clicked.emit)
        layout_nest_exp.addWidget(btn_csv)

        layout.addWidget(grp_nest_exp)

        layout.addStretch(1)
        return self._wrap_in_scroll(container)

    # ─────────────────────────────────────────────────────────
    # Public Controller Methods
    # ─────────────────────────────────────────────────────────
    def set_active_tab(self, tab_index: int):
        """Switches the inspector panel page and syncs the Task Pane rail icons."""
        titles = [
            ("📦", "3D & PART CONFIG"),
            ("📐", "FLAT PATTERN & BENDS"),
            ("🚀", "NESTING CONFIG & SOLVER")
        ]
        if 0 <= tab_index < len(titles):
            self.active_tab_index = tab_index
            icon, title = titles[tab_index]
            self.lbl_panel_icon.setText(icon)
            self.lbl_panel_title.setText(title)
            self.stack.setCurrentIndex(tab_index)
            if not self.is_collapsed:
                self.btn_tab_3d.setChecked(tab_index == 0)
                self.btn_tab_flat.setChecked(tab_index == 1)
                self.btn_tab_nesting.setChecked(tab_index == 2)

    def set_part(self, part_data: dict):
        """Updates inspector widgets across all pages for the active part."""
        self._updating = True
        self._current_part = part_data
        if not part_data:
            self.lbl_part_name.setText("None")
            self.lbl_bbox.setText("0.0 × 0.0 × 0.0 mm")
            self.lbl_material.setText("—")
            self.lbl_thickness.setText("—")
            self.spin_quantity.setValue(1)
            self.lbl_bends.setText("0 bends")
            self.lbl_weight.setText("0.000 kg")
            self.lbl_flat_dims.setText("—")
            self.lbl_flat_area.setText("—")
            self.lbl_flat_cut_len.setText("—")
            self.lbl_flat_holes.setText("—")
            self.lbl_flat_bends.setText("—")
            self._updating = False
            return

        # 3D Properties
        self.lbl_part_name.setText(part_data.get("name", "Unknown"))
        bounds = part_data.get("bounds", (0.0, 0.0, 0.0))
        self.lbl_bbox.setText(f"{bounds[0]:.1f} × {bounds[1]:.1f} × {bounds[2]:.1f} mm")

        mat = part_data.get("material", "Mild Steel")
        self.lbl_material.setText(str(mat))

        thk = part_data.get("thickness", 2.0)
        self.lbl_thickness.setText(f"{thk:.2f} mm")

        qty = part_data.get("quantity", 1)
        self.spin_quantity.setValue(qty)

        bends = part_data.get("bend_count", 0)
        self.lbl_bends.setText(f"{bends} bends")
        self.lbl_weight.setText(f"{part_data.get('weight_kg', 0.0):.3f} kg")

        # 2D Flat Pattern Metrics (if part has flat pattern)
        fp = part_data.get("flat_pattern")
        polys = fp.get("boundary_polygons") if fp else None
        if not polys and fp and fp.get("boundary_polygon"):
            polys = [fp["boundary_polygon"]]

        if polys:
            all_pts = [pt for poly in polys for pt in poly]
            xs = [pt[0] for pt in all_pts]
            ys = [pt[1] for pt in all_pts]
            w = max(xs) - min(xs) if xs else 0.0
            h = max(ys) - min(ys) if ys else 0.0
            self.lbl_flat_dims.setText(f"{w:.1f} × {h:.1f} mm")

            from shapely.geometry import Polygon as SPoly
            tot_area = 0.0
            tot_len = 0.0
            for poly in polys:
                try:
                    sp = SPoly(poly)
                    tot_area += sp.area
                    tot_len += sp.length
                except Exception:
                    tot_area += w * h
                    tot_len += 2 * (w + h)

            self.lbl_flat_area.setText(f"{tot_area / 1e6:.3f} m²")
            self.lbl_flat_cut_len.setText(f"{tot_len:.1f} mm")
            self.lbl_flat_holes.setText(f"{len(fp.get('holes', []))} cutouts")
            self.lbl_flat_bends.setText(f"{len(fp.get('bend_lines', []))} bends")
            self.lbl_bend_k.setText(f"Active K-Factor: {fp.get('k_factor', 0.33):.2f}")
            self.lbl_bend_thk.setText(f"Sheet Thickness: {thk:.2f} mm")
        else:
            self.lbl_flat_dims.setText("Unfold required")
            self.lbl_flat_area.setText("—")
            self.lbl_flat_cut_len.setText("—")
            self.lbl_flat_holes.setText("—")
            self.lbl_flat_bends.setText(f"{bends} detected")

        self._updating = False

    def set_nesting_summary(self, nest_res: dict):
        """Updates nesting summary stats when solver finishes."""
        if not nest_res:
            self.lbl_nest_util_stat.setText("Overall Efficiency: —")
            self.lbl_nest_sheets_stat.setText("Sheets Required: —")
            return

        util = nest_res.get("overall_utilization", 0.0) * 100
        sheets_count = nest_res.get("total_sheets", len(nest_res.get("sheets", [])))
        parts_count = nest_res.get("total_parts_nested", 0)

        self.lbl_nest_util_stat.setText(f"Overall Efficiency: {util:.1f}%")
        self.lbl_nest_sheets_stat.setText(f"Sheets: {sheets_count}  |  Placed: {parts_count} parts")
        self.pbar_solver.setValue(100)

    def update_job_options(self, parts: list):
        """Populates the job group dropdown with distinct (Material, Thickness) pairs."""
        self.combo_nest_job.blockSignals(True)
        self.combo_nest_job.clear()

        if not parts:
            self.combo_nest_job.addItem("No Parts Loaded", ("ALL", None))
            self.combo_nest_job.blockSignals(False)
            return

        valid_parts = [p for p in parts if not p.get("is_assembly")]
        total_qty = sum(p.get("quantity", 1) for p in valid_parts)
        self.combo_nest_job.addItem(f"All Loaded Parts ({len(valid_parts)} parts, {total_qty} total)", ("ALL", None))

        groups = {}
        for p in valid_parts:
            mat = p.get("material", "Mild Steel")
            thk = float(p.get("thickness", 2.0))
            key = (mat, round(thk, 2))
            groups.setdefault(key, []).append(p)

        for (mat, thk), grp in sorted(groups.items(), key=lambda x: (x[0][0], x[0][1])):
            grp_qty = sum(p.get("quantity", 1) for p in grp)
            self.combo_nest_job.addItem(f"{mat} — {thk:.2f} mm ({len(grp)} parts, {grp_qty} total)", (mat, thk))

        self.combo_nest_job.blockSignals(False)

    def get_bend_style_config(self) -> dict:
        """Returns the current bend line styling configuration dict."""
        is_ticks = hasattr(self, "btn_style_ticks") and self.btn_style_ticks.isChecked()
        strat_txt = self.combo_bend_strategy.currentText() if hasattr(self, "combo_bend_strategy") else "boundary"
        return {
            "style": "ticks" if is_ticks else "dashed",
            "strategy": "interior" if "interior" in strat_txt.lower() else "boundary",
            "tick_length": self.spin_tick_len.value() if hasattr(self, "spin_tick_len") else 5.0,
            "boundary_offset": self.spin_boundary_offset.value() if hasattr(self, "spin_boundary_offset") else 2.0,
            "show_annotations": False,
            "include_bend_lines": self.chk_include_bends.isChecked() if hasattr(self, "chk_include_bends") else True
        }

    def set_bend_style_config(self, cfg: dict):
        """Sets inspector widgets to match a bend style configuration dict."""
        if not cfg or not isinstance(cfg, dict):
            return
        style = str(cfg.get("style", "dashed")).lower()
        if "tick" in style:
            if hasattr(self, "btn_style_dashed"):
                self.btn_style_dashed.setChecked(False)
            if hasattr(self, "btn_style_ticks"):
                self.btn_style_ticks.setChecked(True)
            if hasattr(self, "widget_tick_opts"):
                self.widget_tick_opts.setVisible(True)
        else:
            if hasattr(self, "btn_style_dashed"):
                self.btn_style_dashed.setChecked(True)
            if hasattr(self, "btn_style_ticks"):
                self.btn_style_ticks.setChecked(False)
            if hasattr(self, "widget_tick_opts"):
                self.widget_tick_opts.setVisible(False)

        strategy = str(cfg.get("strategy", "boundary")).lower()
        if hasattr(self, "combo_bend_strategy"):
            self.combo_bend_strategy.blockSignals(True)
            if "interior" in strategy:
                self.combo_bend_strategy.setCurrentIndex(1)
            else:
                self.combo_bend_strategy.setCurrentIndex(0)
            self.combo_bend_strategy.blockSignals(False)
            is_boundary = "boundary" in self.combo_bend_strategy.currentText().lower()
            if hasattr(self, "gap_container"):
                self.gap_container.setVisible(is_boundary)
            if hasattr(self, "lbl_boundary_gap"):
                self.lbl_boundary_gap.setVisible(is_boundary)

        tick_len = float(cfg.get("tick_length", cfg.get("length", 5.0)))
        if hasattr(self, "spin_tick_len"):
            self.spin_tick_len.blockSignals(True)
            self.spin_tick_len.setValue(tick_len)
            self.spin_tick_len.blockSignals(False)
        if hasattr(self, "slider_tick_len"):
            self.slider_tick_len.blockSignals(True)
            self.slider_tick_len.setValue(int(tick_len * 10))
            self.slider_tick_len.blockSignals(False)

        gap = float(cfg.get("boundary_offset", cfg.get("offset", 2.0)))
        if hasattr(self, "spin_boundary_offset"):
            self.spin_boundary_offset.blockSignals(True)
            self.spin_boundary_offset.setValue(gap)
            self.spin_boundary_offset.blockSignals(False)
        if hasattr(self, "slider_boundary_offset"):
            self.slider_boundary_offset.blockSignals(True)
            self.slider_boundary_offset.setValue(int(gap * 10))
            self.slider_boundary_offset.blockSignals(False)

        if "include_bend_lines" in cfg and hasattr(self, "chk_include_bends"):
            self.chk_include_bends.blockSignals(True)
            self.chk_include_bends.setChecked(bool(cfg.get("include_bend_lines")))
            self.chk_include_bends.blockSignals(False)

    def set_solver_running(self, running: bool):
        """Toggles inspector solver UI controls when continuous solver is active."""
        self.btn_quick_nest.setEnabled(not running)
        self.btn_continuous_nest.setEnabled(not running)
        self.btn_stop_nest.setEnabled(running)
        self.btn_stop_nest.setVisible(running)
        if running:
            self.lbl_solver_status.setText("Continuous optimizer running...")
            self.pbar_solver.setRange(0, 0)
        else:
            self.lbl_solver_status.setText("Optimization finished or idle.")
            self.pbar_solver.setRange(0, 100)
            self.pbar_solver.setValue(100)

    def update_optimization_progress(self, iteration: int, msg: str, best_util: float = 0.0, total_sheets: int = 1):
        """Updates solver progress indicators during continuous optimization."""
        self.lbl_solver_status.setText(msg)
        if best_util > 0.0:
            self.lbl_solver_stats.setText(f"Pass: {iteration}  |  Best: {best_util*100:.1f}%  |  Sheets: {total_sheets}")

    # ─────────────────────────────────────────────────────────
    # Event Handlers
    # ─────────────────────────────────────────────────────────
    def _on_bend_style_input_changed(self):
        self.bend_style_changed.emit(self.get_bend_style_config())

    def _on_apply_bend_style_clicked(self):
        """Saves current bend style notation to disk, gives UI feedback, and emits change."""
        cfg = self.get_bend_style_config()
        save_user_bend_style(cfg)
        self.bend_style_changed.emit(cfg)
        if hasattr(self, "btn_apply_bend_style"):
            self.btn_apply_bend_style.setText("✓ Applied & Saved Notation!")
            self.btn_apply_bend_style.setStyleSheet("background: #059669; color: white; font-weight: 700; font-size: 11px; padding: 7px; border-radius: 4px; margin-top: 4px;")
            QTimer.singleShot(1500, self._reset_apply_bend_btn)

    def _reset_apply_bend_btn(self):
        if hasattr(self, "btn_apply_bend_style"):
            self.btn_apply_bend_style.setText("⚡ Apply Bend Style")
            self.btn_apply_bend_style.setStyleSheet("background: #0284C7; color: white; font-weight: 700; font-size: 11px; padding: 7px; border-radius: 4px; margin-top: 4px;")

    def _on_bend_strategy_changed(self, idx: int):
        is_boundary = "boundary" in self.combo_bend_strategy.currentText().lower()
        if hasattr(self, "gap_container"):
            self.gap_container.setVisible(is_boundary)
        if hasattr(self, "lbl_boundary_gap"):
            self.lbl_boundary_gap.setVisible(is_boundary)
        self._on_bend_style_input_changed()

    def _on_material_changed(self, mat: str):
        if not self._updating and self._current_part:
            self._current_part["material"] = mat
            self.part_updated.emit(self._current_part)

    def _on_thickness_changed(self, val: float):
        if not self._updating and self._current_part:
            self._current_part["thickness"] = val
            self.part_updated.emit(self._current_part)

    def _on_quantity_changed(self, val: int):
        if not self._updating and self._current_part:
            self._current_part["quantity"] = val
            self.part_updated.emit(self._current_part)

    def _on_k_slider_changed(self, val: int):
        k = val / 100.0
        self.lbl_k_val.setText(f"{k:.2f}")

    def _on_preset_changed(self, index: int):
        presets = [
            (2500.0, 1250.0),
            (3000.0, 1500.0),
            (2000.0, 1000.0),
            (1200.0, 1200.0),
            (1219.0, 2438.0),
            (1524.0, 3048.0),
        ]
        if index < len(presets):
            w, h = presets[index]
            self.spin_sheet_w.setValue(w)
            self.spin_sheet_h.setValue(h)

    def _on_unfold_clicked(self):
        k = self.slider_k.value() / 100.0
        self.unfold_clicked.emit(k)

    def _build_nest_settings(self) -> dict:
        job_data = self.combo_nest_job.currentData()
        mat_filter = job_data[0] if job_data else "ALL"
        thk_filter = job_data[1] if job_data else None
        is_auto_fill = hasattr(self, "btn_mode_autofill") and self.btn_mode_autofill.isChecked()

        return {
            "sheet_width": self.spin_sheet_w.value(),
            "sheet_height": self.spin_sheet_h.value(),
            "spacing": self.spin_spacing.value(),
            "margin": self.spin_margin.value(),
            "rotations_mode": self.combo_rotations.currentText(),
            "rotation_option": self.combo_rotations.currentText(),
            "restrict_grain": self.chk_grain.isChecked(),
            "sets_multiplier": self.spin_sets_multiplier.value(),
            "material_filter": mat_filter,
            "thickness_filter": thk_filter,
            "capacity_strategy": self.combo_capacity_strategy.currentText(),
            "use_remnant": self.chk_remnant.isChecked(),
            "remnant_cut_w": self.spin_remnant_cut_w.value() if self.chk_remnant.isChecked() else 0.0,
            "remnant_cut_h": self.spin_remnant_cut_h.value() if self.chk_remnant.isChecked() else 0.0,
            "nesting_mode": "auto" if is_auto_fill else "fixed",
            "allow_part_in_part": self.chk_part_in_part.isChecked() if hasattr(self, "chk_part_in_part") else True,
        }

    def get_nesting_settings(self) -> dict:
        """Returns the current nesting configuration dictionary."""
        return self._build_nest_settings()

    def _on_quick_nest_clicked(self):
        settings = self._build_nest_settings()
        self.nest_clicked.emit(settings)

    def _on_continuous_nest_clicked(self):
        settings = self._build_nest_settings()
        self.continuous_nest_start.emit(settings)

    def _on_stop_nest_clicked(self):
        self.continuous_nest_stop.emit()
