"""
CADANEST Main Desktop Application Window (PySide6 / Qt6)
Integrates:
- Native 3D OpenCASCADE Viewport with 6-Axis Snap Views & Separator Grid
- 2D Flat Pattern Canvas with Layer Controls & Rotate 90°
- Dedicated Bend Sequence & Allowance Parameters Table
- Assembly Parts Hierarchy & Background Batch Flattening
- Advanced Multi-Sheet Nesting Dashboard with Utilization Meters & Batch DXF/CSV Exports
- Dynamic Tab-Contextual Inspector & Configuration Panel with Quick Hide/Show Toggle
"""

import os
import csv
import math
from PySide6.QtCore import Qt, QTimer, QSize, QPropertyAnimation, QVariantAnimation, QEasingCurve, QEvent
from PySide6.QtGui import QIcon, QAction, QColor, QFont, QPainter, QPen, QBrush, QPixmap
from PySide6.QtWidgets import (
    QApplication, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout,
    QSplitter, QTabWidget, QTabBar, QFileDialog, QMessageBox,
    QProgressBar, QLabel, QComboBox, QToolButton, QPushButton,
    QTableWidget, QTableWidgetItem, QHeaderView, QAbstractItemView,
    QFrame, QSizePolicy, QGraphicsOpacityEffect, QCheckBox, QDoubleSpinBox,
    QDialog, QRadioButton, QGroupBox, QScrollArea, QMenu,
    QStylePainter, QStyleOptionTab, QStyle
)

from ui_pyside.theme import DARK_THEME_QSS
from ui_pyside.solidworks_titlebar import SolidWorksTitleBar
from ui_pyside.viewer_3d import CADViewer3D
from ui_pyside.viewer_2d import CADViewer2D
from ui_pyside.parts_panel import PartsPanel, TabBarPathFinderWidget
from ui_pyside.inspector_panel import InspectorPanel
from ui_pyside.log_viewer import LogViewerDialog, get_qt_log_handler, setup_realtime_logging, log_event
from ui_pyside.job_queues_panel import JobQueuesPanel
from ui_pyside.workers import (
    CADImportWorker, UnfolderWorker, NestingWorker, BatchUnfolderWorker,
    ContinuousNestingWorker
)

from backend.export.dxf import DxfExporter
from backend.export.svg import SvgExporter
from backend.export.flat_pattern_model import ExportPackage
from backend.sheetmetal.unfolder import SheetMetalUnfolder
from backend.sheetmetal.flat_pattern import BendLine
from backend.config import load_user_bend_style, save_user_bend_style
def make_tab_vector_icon(icon_type: str) -> QIcon:
    """Generate crisp vector CAD icons for top navigation tabs."""
    def _draw(color_hex):
        pix = QPixmap(20, 20)
        pix.fill(Qt.transparent)
        p = QPainter(pix)
        p.setRenderHint(QPainter.Antialiasing)
        col = QColor(color_hex)
        pen = QPen(col, 1.5)
        pen.setCapStyle(Qt.RoundCap)
        pen.setJoinStyle(Qt.RoundJoin)
        p.setPen(pen)

        if icon_type == "3d":
            # Isometric 3D cube
            p.drawLine(10, 3, 17, 7)
            p.drawLine(17, 7, 10, 11)
            p.drawLine(10, 11, 3, 7)
            p.drawLine(3, 7, 10, 3)
            p.drawLine(3, 7, 3, 14)
            p.drawLine(17, 7, 17, 14)
            p.drawLine(10, 11, 10, 18)
            p.drawLine(3, 14, 10, 18)
            p.drawLine(17, 14, 10, 18)
        elif icon_type == "flat":
            # Sheet metal unfolding outline with bend lines
            p.drawRoundedRect(3, 3, 14, 14, 2, 2)
            pen_dash = QPen(col, 1.2, Qt.DashLine)
            p.setPen(pen_dash)
            p.drawLine(8, 3, 8, 17)
            p.drawLine(12, 3, 12, 17)
        elif icon_type == "queues":
            # Staging clipboard / stacked batches
            p.drawRoundedRect(3, 4, 14, 3, 1, 1)
            p.drawRoundedRect(3, 9, 14, 3, 1, 1)
            p.drawRoundedRect(3, 14, 14, 3, 1, 1)
        elif icon_type == "nest":
            # Nested sheet layout
            p.drawRoundedRect(2, 2, 16, 16, 2, 2)
            p.fillRect(5, 5, 5, 4, col)
            p.fillRect(11, 5, 4, 6, col)
            p.fillRect(5, 11, 4, 4, col)
            p.fillRect(11, 12, 4, 3, col)
        p.end()
        return pix

    icon = QIcon(_draw("#38BDF8"))
    icon.addPixmap(_draw("#94A3B8"), QIcon.Normal, QIcon.Off)
    icon.addPixmap(_draw("#FFFFFF"), QIcon.Normal, QIcon.On)
    return icon


class ExportScopeDialog(QDialog):
    """
    Shop-Floor Production Export Scope Dialog:
    Allows operator to choose between Current Active Sheet Only vs All Sheets
    (partitioned into material/thickness subdirectories), and formats (DXF, CSV).
    """
    def __init__(self, current_sheet_idx: int = 1, total_sheets: int = 1, batches: list = None, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Export Nesting Layouts")
        self.setFixedWidth(460)
        self.setStyleSheet("""
            QDialog { background-color: #0E121D; color: #E2E8F0; }
            QLabel { color: #CBD5E1; font-size: 11px; }
            QRadioButton { color: #E2E8F0; font-size: 11px; font-weight: 600; spacing: 8px; }
            QRadioButton::indicator { width: 14px; height: 14px; border-radius: 7px; border: 1px solid #475569; background: #161B26; }
            QRadioButton::indicator:checked { background: #0284C7; border-color: #38BDF8; }
            QCheckBox { color: #CBD5E1; font-size: 11px; spacing: 6px; }
            QCheckBox::indicator { width: 14px; height: 14px; border-radius: 3px; border: 1px solid #475569; background: #161B26; }
            QCheckBox::indicator:checked { background: #0284C7; border-color: #38BDF8; }
            QPushButton { font-weight: 700; font-size: 11px; padding: 6px 14px; border-radius: 4px; }
        """)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 16, 18, 16)
        layout.setSpacing(12)

        title_lbl = QLabel("📦 Export Production Layouts")
        title_lbl.setStyleSheet("color: #38BDF8; font-weight: 800; font-size: 13px;")
        layout.addWidget(title_lbl)

        # Scope group
        scope_box = QGroupBox("Export Scope")
        scope_box.setStyleSheet("QGroupBox { font-weight: 700; font-size: 11px; color: #94A3B8; border: 1px solid #1E293B; border-radius: 6px; margin-top: 8px; padding-top: 10px; }")
        s_layout = QVBoxLayout(scope_box)
        s_layout.setSpacing(8)

        self.radio_current = QRadioButton(f"Current Active Sheet Only (Sheet #{current_sheet_idx})")
        self.radio_all = QRadioButton(f"All Sheets in Batch ({total_sheets} sheet{'s' if total_sheets != 1 else ''})")
        if total_sheets > 1:
            self.radio_all.setChecked(True)
        else:
            self.radio_current.setChecked(True)
        s_layout.addWidget(self.radio_current)
        s_layout.addWidget(self.radio_all)

        if batches and len(batches) > 1:
            lbl_binfo = QLabel(f"ℹ Multi-gauge job: automatically partitioned into {len(batches)} material subfolders.")
            lbl_binfo.setStyleSheet("color: #10B981; font-size: 10px; font-weight: 600; margin-left: 20px;")
            s_layout.addWidget(lbl_binfo)

        layout.addWidget(scope_box)

        # Format group
        opt_box = QGroupBox("Output Formats")
        opt_box.setStyleSheet("QGroupBox { font-weight: 700; font-size: 11px; color: #94A3B8; border: 1px solid #1E293B; border-radius: 6px; margin-top: 8px; padding-top: 10px; }")
        o_layout = QVBoxLayout(opt_box)
        o_layout.setSpacing(6)

        self.chk_dxf = QCheckBox("AutoCAD DXF (Includes CUT_OUTER, HOLES, and REMNANT_CUT layers)")
        self.chk_dxf.setChecked(True)
        self.chk_csv = QCheckBox("Bill of Materials & Cut List CSV")
        self.chk_csv.setChecked(True)
        o_layout.addWidget(self.chk_dxf)
        o_layout.addWidget(self.chk_csv)
        layout.addWidget(opt_box)

        layout.addStretch(1)

        btn_layout = QHBoxLayout()
        btn_layout.setSpacing(10)
        btn_cancel = QPushButton("Cancel")
        btn_cancel.setStyleSheet("background: #1E293B; color: #94A3B8; border: 1px solid #334155;")
        btn_cancel.clicked.connect(self.reject)
        btn_layout.addWidget(btn_cancel)

        btn_export = QPushButton("⚡ Export Now")
        btn_export.setStyleSheet("background: #0284C7; color: white; border: 1px solid #38BDF8;")
        btn_export.clicked.connect(self.accept)
        btn_layout.addWidget(btn_export)

        layout.addLayout(btn_layout)

    def is_all_sheets(self) -> bool:
        return self.radio_all.isChecked()

    def export_dxf(self) -> bool:
        return self.chk_dxf.isChecked()

    def export_csv(self) -> bool:
        return self.chk_csv.isChecked()


class CadanestTabBar(QTabBar):
    """Custom QTabBar that paints tabs cleanly without drawing any default baseline."""
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setDrawBase(False)

    def paintEvent(self, event):
        p = QStylePainter(self)
        for index in range(self.count()):
            opt = QStyleOptionTab()
            self.initStyleOption(opt, index)
            p.drawControl(QStyle.CE_TabBarTab, opt)


class CadanestTabWidget(QTabWidget):
    """QTabWidget subclass for CADANEST workstation center viewports."""
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setTabBar(CadanestTabBar(self))
        self.setDocumentMode(True)
        self._disable_draw_base()

    def setDocumentMode(self, set_doc: bool):
        super().setDocumentMode(set_doc)
        self._disable_draw_base()

    def _disable_draw_base(self):
        tb = self.tabBar()
        if tb:
            tb.setDrawBase(False)

    def paintEvent(self, event):
        # Suppress QTabWidget default pane/base outline frame
        pass


class CADANESTMainWindow(QMainWindow):
    """
    Main CADANEST Workstation Window.
    """

    def __init__(self):
        super().__init__()
        self.setWindowTitle("CADANEST — Intelligent Sheet Metal CAD & Nesting Suite")
        self.setWindowFlags(Qt.Window | Qt.FramelessWindowHint)
        self.setMouseTracking(True)
        self.resize(1650, 980)
        self.setMinimumSize(960, 600)
        self.setStyleSheet(DARK_THEME_QSS)

        self._active_worker = None
        self._nesting_results = None
        self._current_3d_mode = "selected"  # "selected", "assembled", "grid"
        self._tab_anim = None
        self._splitter_anim = None
        self._parts_splitter_anim = None
        self.log_viewer = None
        self._current_loaded_filename = ""

        # Start capturing logs and terminal output early
        setup_realtime_logging()

        self.title_bar = SolidWorksTitleBar(self)
        self._init_ui()
        self._init_menu()
        self._init_status_bar()

    def changeEvent(self, event):
        if event.type() == QEvent.WindowStateChange:
            if hasattr(self, "title_bar"):
                self.title_bar.update_maximize_state(self.isMaximized())
        super().changeEvent(event)

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            edge = self._get_resize_edge(event.pos())
            if edge != 0 and self.windowHandle():
                self.windowHandle().startSystemResize(edge)
                event.accept()
                return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        edge = self._get_resize_edge(event.pos())
        self._update_cursor_for_edge(edge)
        super().mouseMoveEvent(event)

    def _get_resize_edge(self, pos):
        if self.isMaximized():
            return 0
        margin = 6
        x, y = pos.x(), pos.y()
        w, h = self.width(), self.height()
        edge = 0
        if x < margin:
            edge |= Qt.LeftEdge
        elif x > w - margin:
            edge |= Qt.RightEdge
        if y < margin:
            edge |= Qt.TopEdge
        elif y > h - margin:
            edge |= Qt.BottomEdge
        return edge

    def _update_cursor_for_edge(self, edge):
        if edge in (Qt.LeftEdge, Qt.RightEdge):
            self.setCursor(Qt.SizeHorCursor)
        elif edge in (Qt.TopEdge, Qt.BottomEdge):
            self.setCursor(Qt.SizeVerCursor)
        elif edge in (Qt.LeftEdge | Qt.TopEdge, Qt.RightEdge | Qt.BottomEdge):
            self.setCursor(Qt.SizeFDiagCursor)
        elif edge in (Qt.RightEdge | Qt.TopEdge, Qt.LeftEdge | Qt.BottomEdge):
            self.setCursor(Qt.SizeBDiagCursor)
        else:
            self.unsetCursor()

    def _init_menu(self):
        # Hide default Qt menubar in favor of SolidWorksTitleBar
        self.menuBar().setVisible(False)

        # File Menu
        file_menu = QMenu(self)
        file_menu.setStyleSheet(DARK_THEME_QSS)

        act_open = QAction("📂 &Open CAD Model...", self)
        act_open.setShortcut("Ctrl+O")
        act_open.triggered.connect(self.prompt_import_file)
        file_menu.addAction(act_open)
        self.addAction(act_open)

        file_menu.addSeparator()

        act_export_dxf = QAction("Export Flat DXF...", self)
        act_export_dxf.triggered.connect(lambda: self.export_current_pattern("dxf"))
        file_menu.addAction(act_export_dxf)

        act_export_svg = QAction("Export Flat SVG...", self)
        act_export_svg.triggered.connect(lambda: self.export_current_pattern("svg"))
        file_menu.addAction(act_export_svg)

        file_menu.addSeparator()

        act_exit = QAction("E&xit", self)
        act_exit.setShortcut("Alt+F4")
        act_exit.triggered.connect(self.close)
        file_menu.addAction(act_exit)

        self.title_bar.btn_file.setMenu(file_menu)

        # Edit Menu
        edit_menu = QMenu(self)
        edit_menu.setStyleSheet(DARK_THEME_QSS)

        act_reset_splitters = QAction("⟳ Reset Splitter Layouts", self)
        act_reset_splitters.setShortcut("Ctrl+R")
        act_reset_splitters.triggered.connect(self.reset_splitter_layouts)
        edit_menu.addAction(act_reset_splitters)
        self.addAction(act_reset_splitters)

        self.title_bar.btn_edit.setMenu(edit_menu)

        # View Menu
        view_menu = QMenu(self)
        view_menu.setStyleSheet(DARK_THEME_QSS)

        act_view_iso = QAction("Isometric View", self)
        act_view_iso.triggered.connect(lambda: self.viewer_3d.view_isometric())
        view_menu.addAction(act_view_iso)

        act_view_fit = QAction("Fit All", self)
        act_view_fit.setShortcut("F")
        act_view_fit.triggered.connect(lambda: self.viewer_3d.fit_all())
        view_menu.addAction(act_view_fit)
        self.addAction(act_view_fit)

        view_menu.addSeparator()

        act_toggle_parts = QAction("📁 Toggle Parts Hierarchy Panel", self)
        act_toggle_parts.setShortcut("Ctrl+B")
        act_toggle_parts.triggered.connect(self.toggle_parts_panel)
        view_menu.addAction(act_toggle_parts)
        self.addAction(act_toggle_parts)

        act_toggle_inspector = QAction("⚙ Toggle Properties & Inspector Panel", self)
        act_toggle_inspector.setShortcut("Ctrl+I")
        act_toggle_inspector.triggered.connect(self.toggle_inspector_panel)
        view_menu.addAction(act_toggle_inspector)
        self.addAction(act_toggle_inspector)

        self.title_bar.btn_view.setMenu(view_menu)

        # Tools Menu
        tools_menu = QMenu(self)
        tools_menu.setStyleSheet(DARK_THEME_QSS)

        act_batch_unfold = QAction("⚡ Flatten All Sheet Metal Parts", self)
        act_batch_unfold.setShortcut("Ctrl+U")
        act_batch_unfold.triggered.connect(self._on_batch_unfold_requested)
        tools_menu.addAction(act_batch_unfold)
        self.addAction(act_batch_unfold)

        tools_menu.addSeparator()

        act_tab_3d = QAction("📦 3D Model Workspace", self)
        act_tab_3d.setShortcut("Ctrl+1")
        act_tab_3d.triggered.connect(lambda: self.center_tabs.setCurrentIndex(0))
        tools_menu.addAction(act_tab_3d)
        self.addAction(act_tab_3d)

        act_tab_flat = QAction("📐 Flat Pattern Workspace", self)
        act_tab_flat.setShortcut("Ctrl+2")
        act_tab_flat.triggered.connect(lambda: self.center_tabs.setCurrentIndex(1))
        tools_menu.addAction(act_tab_flat)
        self.addAction(act_tab_flat)

        act_tab_queues = QAction("📋 Job Queues Workspace", self)
        act_tab_queues.setShortcut("Ctrl+3")
        act_tab_queues.triggered.connect(lambda: self.center_tabs.setCurrentIndex(2))
        tools_menu.addAction(act_tab_queues)
        self.addAction(act_tab_queues)

        act_tab_nest = QAction("🚀 Nesting Layouts Workspace", self)
        act_tab_nest.setShortcut("Ctrl+4")
        act_tab_nest.triggered.connect(lambda: self.center_tabs.setCurrentIndex(3))
        tools_menu.addAction(act_tab_nest)
        self.addAction(act_tab_nest)

        self.title_bar.btn_tools.setMenu(tools_menu)

        # Advanced Menu
        adv_menu = QMenu(self)
        adv_menu.setStyleSheet(DARK_THEME_QSS)

        act_logs = QAction("📋 Real-Time System & Geometry Logs...", self)
        act_logs.setShortcut("Ctrl+L")
        act_logs.triggered.connect(self.show_log_viewer)
        adv_menu.addAction(act_logs)
        self.addAction(act_logs)

        self.title_bar.btn_advanced.setMenu(adv_menu)

        # Title bar signals
        self.title_bar.logs_requested.connect(self.show_log_viewer)
        self.title_bar.preferences_requested.connect(self.toggle_inspector_panel)
        self.title_bar.part_jump_requested.connect(self._on_titlebar_part_jump)

    def _on_titlebar_part_jump(self, part_data: dict):
        """Quick jump to part from SolidWorks title bar breadcrumb dropdown."""
        if not part_data:
            parts = self.parts_panel.get_parts()
            if parts:
                self.center_tabs.setCurrentWidget(self.viewer_3d)
                self.viewer_3d.set_view_mode("assembled", emit_signal=False)
                self._current_3d_mode = "assembled"
                self.parts_panel.select_assembly_part(block_signals=True)
                self._display_all_assembled_3d(parts)
            return
        self.parts_panel.select_part(part_data)

    def show_log_viewer(self):
        """Opens or activates the real-time non-modal log viewer dialog."""
        if self.log_viewer is None:
            self.log_viewer = LogViewerDialog(self)
        self.log_viewer.show()
        self.log_viewer.raise_()
        self.log_viewer.activateWindow()

    def reset_splitter_layouts(self):
        """Restores comfortable proportional splitter widths."""
        total = self.main_splitter.width()
        if total > 600:
            self.main_splitter.setSizes([int(total * 0.22), int(total * 0.56), int(total * 0.22)])
        else:
            self.main_splitter.setSizes([220, 500, 260])
        self.set_status("Splitter layout reset to default.", 100)

    def _init_ui(self):
        central_widget = QWidget(self)
        self.setCentralWidget(central_widget)
        root_layout = QVBoxLayout(central_widget)
        root_layout.setContentsMargins(0, 0, 0, 0)
        root_layout.setSpacing(0)

        # ── 0. Top SolidWorks Unified Title Bar ────────────────────────
        root_layout.addWidget(self.title_bar, 0)

        # Main Splitter (Left: Parts, Center: Viewports, Right: Inspector)
        self.main_splitter = QSplitter(Qt.Horizontal)
        self.main_splitter.setHandleWidth(0)
        self.main_splitter.setChildrenCollapsible(True)

        # ── 1. Left Panel (Parts Library & Assembly Hierarchy) ───
        self.parts_panel = PartsPanel(self)
        self.parts_panel.setMinimumWidth(280)
        self.parts_panel.part_selected.connect(self._on_part_selected)
        self.parts_panel.import_requested.connect(self.prompt_import_file)
        self.parts_panel.batch_unfold_requested.connect(self._on_batch_unfold_requested)
        self.parts_panel.collapse_toggled.connect(self._on_parts_collapse_toggled)
        self.parts_panel.part_visibility_toggled.connect(self._on_part_visibility_toggled)
        self.parts_panel.parts_changed.connect(self._on_parts_list_changed)
        self.main_splitter.addWidget(self.parts_panel)

        # ── 2. Center Tabs (3D View, 2D Flat, Queues, Nesting) ───
        self.center_tabs = CadanestTabWidget()
        self.center_tabs.setDocumentMode(True)
        self.center_tabs.setUsesScrollButtons(True)
        self.center_tabs.setElideMode(Qt.ElideRight)
        self.center_tabs.setIconSize(QSize(16, 16))
        if hasattr(self.center_tabs, "tabBar") and self.center_tabs.tabBar():
            self.center_tabs.tabBar().setDrawBase(False)
            self.center_tabs.tabBar().setExpanding(False)

        # 2a. Tab 1: 3D Viewport
        self.viewer_3d = CADViewer3D(self)
        self.viewer_3d.view_mode_changed.connect(self._on_3d_view_mode_changed)
        self.viewer_3d.part_clicked.connect(self._on_3d_viewport_part_clicked)
        self.viewer_3d.import_requested.connect(self.prompt_import_file)
        self.center_tabs.addTab(self.viewer_3d, make_tab_vector_icon("3d"), "3D Model")

        # 2b. Tab 2: 2D Flat Pattern Canvas (Full Screen Viewport)
        self.viewer_flat = CADViewer2D(self)
        self.center_tabs.addTab(self.viewer_flat, make_tab_vector_icon("flat"), "Flat Pattern")

        # 2c. Tab 3 (index 2): Job Queues — Pre-Nesting material/gauge groups
        self.job_queues_panel = JobQueuesPanel(self)
        self.job_queues_panel.nest_job_requested.connect(self._on_job_queue_nest_requested)
        self.job_queues_panel.nest_all_requested.connect(self._on_nest_all_queues)
        self.center_tabs.addTab(self.job_queues_panel, make_tab_vector_icon("queues"), "Job Queues")

        # 2d. Tab 4 (index 3): Nesting Canvas with 10-Second Setup Drawer + Top Dashboard + Bottom Toolbar
        nesting_container = QWidget()
        nesting_layout = QVBoxLayout(nesting_container)
        nesting_layout.setContentsMargins(0, 0, 0, 0)
        nesting_layout.setSpacing(0)

        # ── 1. Top Ribbon: Responsive 58px Scrollable Engineering Toolbar ─────
        self.nest_quick_setup = QScrollArea()
        self.nest_quick_setup.setFixedHeight(58)
        self.nest_quick_setup.setWidgetResizable(True)
        self.nest_quick_setup.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.nest_quick_setup.setHorizontalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        self.nest_quick_setup.setStyleSheet("""
            QScrollArea {
                background-color: #0E121D;
                border: none;
                border-bottom: 1px solid #1E2333;
            }
            QScrollBar:horizontal {
                border: none;
                background: #0B0E17;
                height: 6px;
                margin: 0px;
            }
            QScrollBar::handle:horizontal {
                background: #232936;
                min-width: 20px;
                border-radius: 3px;
            }
            QScrollBar::handle:horizontal:hover {
                background: #0284C7;
            }
            QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {
                width: 0px;
            }
        """)

        self.nest_ribbon_content = QWidget()
        self.nest_ribbon_content.setStyleSheet("background-color: #0E121D;")
        rb_layout = QHBoxLayout(self.nest_ribbon_content)
        rb_layout.setContentsMargins(8, 4, 8, 4)
        rb_layout.setSpacing(6)

        self.btn_back_to_queues = QPushButton("← Queues")
        self.btn_back_to_queues.setToolTip("Return to Material & Gauge Staging Ground (Tab 3)")
        self.btn_back_to_queues.setStyleSheet("""
            QPushButton {
                background: #161B26; color: #38BDF8; font-weight: 700; font-size: 11px;
                padding: 4px 10px; border-radius: 4px; border: 1px solid #232936;
            }
            QPushButton:hover {
                background: #0284C7; color: #FFFFFF; border-color: #38BDF8;
            }
        """)
        self.btn_back_to_queues.clicked.connect(lambda: self.center_tabs.setCurrentIndex(2))
        rb_layout.addWidget(self.btn_back_to_queues)

        # Interactive Job Queue Selector Dropdown for Strict Gauge Isolation
        self.combo_active_queue = QComboBox()
        self.combo_active_queue.setToolTip("Select Active Material & Gauge Queue to Nest (Strict Gauge Isolation)")
        self.combo_active_queue.setStyleSheet("""
            QComboBox {
                background: #111522; color: #38BDF8; font-size: 11px; font-weight: 700;
                padding: 2px 8px; border-radius: 4px; border: 1px solid #0284C7; min-width: 140px;
            }
            QComboBox::drop-down { border: none; }
            QComboBox QAbstractItemView { background: #161B26; color: #F1F5F9; selection-background-color: #0284C7; }
        """)
        self.combo_active_queue.currentIndexChanged.connect(self._on_active_queue_changed)
        rb_layout.addWidget(self.combo_active_queue)

        # Backward-compatibility hidden pill
        self.lbl_active_job_pill = QLabel("Job: Active Queue")
        self.lbl_active_job_pill.setVisible(False)
        rb_layout.addWidget(self.lbl_active_job_pill)

        sep1 = QFrame()
        sep1.setFrameShape(QFrame.VLine)
        sep1.setStyleSheet("color: #1E2333;")
        rb_layout.addWidget(sep1)

        self.combo_qs_sheet = QComboBox()
        self.combo_qs_sheet.addItems([
            "2500 × 1250 mm",
            "3000 × 1500 mm",
            "2000 × 1000 mm",
            "4' × 8' (1219 × 2438 mm)"
        ])
        self.combo_qs_sheet.setStyleSheet("background: #161B26; color: #F1F5F9; font-size: 11px; font-weight: 600; border: 1px solid #232936; border-radius: 4px; padding: 2px 6px;")
        rb_layout.addWidget(self.combo_qs_sheet)

        self.spin_qs_spacing = QDoubleSpinBox()
        self.spin_qs_spacing.setRange(1.0, 30.0)
        self.spin_qs_spacing.setValue(5.0)
        self.spin_qs_spacing.setPrefix("Gap: ")
        self.spin_qs_spacing.setSuffix("mm")
        self.spin_qs_spacing.setStyleSheet("background: #161B26; color: #CBD5E1; font-size: 10px; border: 1px solid #232936; border-radius: 4px;")
        rb_layout.addWidget(self.spin_qs_spacing)

        self.spin_qs_margin = QDoubleSpinBox()
        self.spin_qs_margin.setRange(1.0, 50.0)
        self.spin_qs_margin.setValue(5.0)
        self.spin_qs_margin.setPrefix("Margin: ")
        self.spin_qs_margin.setSuffix("mm")
        self.spin_qs_margin.setStyleSheet("background: #161B26; color: #CBD5E1; font-size: 10px; border: 1px solid #232936; border-radius: 4px;")
        rb_layout.addWidget(self.spin_qs_margin)

        self.btn_qs_kit = QPushButton("Kit / BOM")
        self.btn_qs_kit.setCheckable(True)
        self.btn_qs_kit.setChecked(True)
        self.btn_qs_kit.setStyleSheet("""
            QPushButton { background: #161B26; color: #94A3B8; font-weight: 700; font-size: 10px; padding: 4px 8px; border: 1px solid #232936; border-radius: 4px; }
            QPushButton:checked { background: #0284C7; color: #FFFFFF; border-color: #38BDF8; }
        """)
        self.btn_qs_autofill = QPushButton("Auto-Fill")
        self.btn_qs_autofill.setCheckable(True)
        self.btn_qs_autofill.setStyleSheet("""
            QPushButton { background: #161B26; color: #94A3B8; font-weight: 700; font-size: 10px; padding: 4px 8px; border: 1px solid #232936; border-radius: 4px; }
            QPushButton:checked { background: #0284C7; color: #FFFFFF; border-color: #38BDF8; }
        """)
        def _qs_kit():
            self.btn_qs_kit.setChecked(True)
            self.btn_qs_autofill.setChecked(False)
        def _qs_af():
            self.btn_qs_kit.setChecked(False)
            self.btn_qs_autofill.setChecked(True)
        self.btn_qs_kit.clicked.connect(_qs_kit)
        self.btn_qs_autofill.clicked.connect(_qs_af)
        rb_layout.addWidget(self.btn_qs_kit)
        rb_layout.addWidget(self.btn_qs_autofill)

        self.chk_qs_spill = QCheckBox("+Sheet")
        self.chk_qs_spill.setChecked(True)
        self.chk_qs_spill.setToolTip("Multi-sheet spillover")
        self.chk_qs_spill.setStyleSheet("color: #CBD5E1; font-size: 10px; font-weight: 600;")
        rb_layout.addWidget(self.chk_qs_spill)

        self.chk_qs_pip = QCheckBox("PIP")
        self.chk_qs_pip.setChecked(True)
        self.chk_qs_pip.setToolTip("Pack smaller blanks inside internal cutouts")
        self.chk_qs_pip.setStyleSheet("color: #38BDF8; font-size: 10px; font-weight: 600;")
        rb_layout.addWidget(self.chk_qs_pip)

        self.btn_start_auto_nest = QPushButton("⚡ Start Nest")
        self.btn_start_auto_nest.setStyleSheet("""
            QPushButton {
                background: #0284C7; color: #FFFFFF; font-weight: 800; font-size: 11px;
                padding: 5px 12px; border-radius: 4px; border: 1px solid #38BDF8;
            }
            QPushButton:hover {
                background: #0369A1;
            }
        """)
        self.btn_start_auto_nest.clicked.connect(self._start_auto_nest_from_quick_setup)
        rb_layout.addWidget(self.btn_start_auto_nest)

        sep2 = QFrame()
        sep2.setFrameShape(QFrame.VLine)
        sep2.setStyleSheet("color: #1E2333;")
        rb_layout.addWidget(sep2)

        self.btn_export_scope = QPushButton("💾 Export...")
        self.btn_export_scope.setToolTip("Open Shop-Floor Production Export Dialog (Current Sheet / All Sheets, DXF, CSV)")
        self.btn_export_scope.setStyleSheet("""
            QPushButton {
                background: #0284C7; color: white; font-weight: 700; font-size: 11px;
                padding: 4px 10px; border-radius: 4px; border: 1px solid #38BDF8;
            }
            QPushButton:hover {
                background: #0369A1;
            }
        """)
        self.btn_export_scope.clicked.connect(self._on_export_scope_dialog)
        rb_layout.addWidget(self.btn_export_scope)

        # Backward compatibility dummies for legacy callbacks
        self.btn_toggle_setup_drawer = QPushButton()
        self.btn_toggle_setup_drawer.setVisible(False)
        self.btn_exp_sheet_dxf = self.btn_export_scope
        self.btn_exp_all_dxf = self.btn_export_scope

        rb_layout.addStretch(1)

        self.lbl_util_badge = QLabel("0.0% UTIL")
        self.lbl_util_badge.setStyleSheet("""
            background-color: #1E293B; color: #94A3B8; font-weight: 800; font-size: 11px;
            padding: 3px 8px; border-radius: 4px; border: 1px solid #334155;
        """)
        rb_layout.addWidget(self.lbl_util_badge)

        self.lbl_nest_parts = QLabel("Parts: 0/0")
        self.lbl_nest_parts.setStyleSheet("color: #CBD5E1; font-weight: 600; font-size: 11px;")
        rb_layout.addWidget(self.lbl_nest_parts)

        self.lbl_nest_sheets = QLabel("0 Sheets")
        self.lbl_nest_sheets.setStyleSheet("color: #94A3B8; font-size: 11px; font-weight: 600;")
        rb_layout.addWidget(self.lbl_nest_sheets)

        self.lbl_nest_scrap = QLabel("Scrap: 0m²")
        self.lbl_nest_scrap.setStyleSheet("color: #94A3B8; font-size: 11px;")
        rb_layout.addWidget(self.lbl_nest_scrap)

        self.nest_quick_setup.setWidget(self.nest_ribbon_content)
        nesting_layout.addWidget(self.nest_quick_setup, 0)

        # ── 3. STEP 2: Live Solving & Progress HUD ────────────────────────────
        self.nest_solving_hud = QWidget()
        self.nest_solving_hud.setFixedHeight(44)
        self.nest_solving_hud.setStyleSheet("background-color: #0F1420; border-bottom: 1px solid #1E293B; padding: 2px;")
        hud_layout = QHBoxLayout(self.nest_solving_hud)
        hud_layout.setContentsMargins(12, 4, 12, 4)
        hud_layout.setSpacing(10)

        self.lbl_solving_status = QLabel("⚡ Packing blanks with multi-pass compaction solver...")
        self.lbl_solving_status.setStyleSheet("color: #38BDF8; font-weight: 700; font-size: 11px;")
        hud_layout.addWidget(self.lbl_solving_status, 1)

        self.pbar_solving = QProgressBar()
        self.pbar_solving.setRange(0, 100)
        self.pbar_solving.setValue(25)
        self.pbar_solving.setFixedHeight(12)
        self.pbar_solving.setFixedWidth(240)
        self.pbar_solving.setTextVisible(False)
        self.pbar_solving.setStyleSheet("""
            QProgressBar {
                background: #161B26; border: 1px solid #232936; border-radius: 6px;
            }
            QProgressBar::chunk {
                background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #0284C7, stop:1 #10B981);
                border-radius: 5px;
            }
        """)
        hud_layout.addWidget(self.pbar_solving)

        self.btn_solving_stop = QPushButton("⏹ Stop & Keep Best")
        self.btn_solving_stop.setStyleSheet("""
            QPushButton {
                background: #DC2626; color: #FFFFFF; font-weight: 700; font-size: 11px;
                padding: 5px 12px; border-radius: 4px; border: 1px solid #EF4444;
            }
            QPushButton:hover {
                background: #B91C1C;
            }
        """)
        self.btn_solving_stop.clicked.connect(self._on_continuous_nest_stop)
        hud_layout.addWidget(self.btn_solving_stop)

        nesting_layout.addWidget(self.nest_solving_hud, 0)
        self.nest_solving_hud.setVisible(False)

        # ── 4. STEP 3: Sheet Carousel Tab Bar ─────────────────────────────────
        self.sheet_carousel_bar = QWidget()
        self.sheet_carousel_bar.setFixedHeight(34)
        self.sheet_carousel_bar.setStyleSheet("background-color: #0B0E17; border-bottom: 1px solid #1E2333; padding: 2px;")
        sc_layout = QHBoxLayout(self.sheet_carousel_bar)
        sc_layout.setContentsMargins(8, 2, 8, 2)
        sc_layout.setSpacing(4)

        lbl_car_icon = QLabel("📑 SHEETS:")
        lbl_car_icon.setStyleSheet("color: #64748B; font-weight: 700; font-size: 10px; margin-right: 4px;")
        sc_layout.addWidget(lbl_car_icon)

        self.carousel_tabs_container = QWidget()
        self.carousel_tabs_layout = QHBoxLayout(self.carousel_tabs_container)
        self.carousel_tabs_layout.setContentsMargins(0, 0, 0, 0)
        self.carousel_tabs_layout.setSpacing(4)
        sc_layout.addWidget(self.carousel_tabs_container, 1)

        # Hidden fallback combo box for backwards compatibility with tests
        self.combo_sheets = QComboBox()
        self.combo_sheets.setVisible(False)
        self.combo_sheets.currentIndexChanged.connect(self._on_nesting_sheet_changed)
        sc_layout.addWidget(self.combo_sheets)

        nesting_layout.addWidget(self.sheet_carousel_bar, 0)

        self.viewer_nesting = CADViewer2D(self)
        self.viewer_nesting.placement_changed.connect(self._on_canvas_placement_changed)
        nesting_layout.addWidget(self.viewer_nesting, 1)

        # Nesting Bottom Action & Quick Control Bar
        nest_bottom_bar = QWidget()
        nest_bottom_bar.setStyleSheet("""
            QWidget { background-color: #10131E; border-top: 1px solid #1E2333; padding: 1px; }
            QPushButton { font-family: 'Segoe UI', sans-serif; font-size: 11px; font-weight: 700; padding: 4px 8px; border-radius: 4px; }
        """)
        nb_layout = QHBoxLayout(nest_bottom_bar)
        nb_layout.setContentsMargins(6, 3, 6, 3)
        nb_layout.setSpacing(5)

        self.btn_nest_quick = QPushButton("⚡ Quick Nest")
        self.btn_nest_quick.setToolTip("Run fast single-pass nesting optimizer")
        self.btn_nest_quick.setStyleSheet("QPushButton { background-color: #0284C7; color: #FFFFFF; border: 1px solid #38BDF8; } QPushButton:hover { background-color: #0369A1; }")
        self.btn_nest_quick.clicked.connect(lambda: self._on_nest_requested(self.inspector_panel.get_nesting_settings()))
        nb_layout.addWidget(self.btn_nest_quick)

        self.btn_nest_continuous = QPushButton("► Continuous")
        self.btn_nest_continuous.setToolTip("Run background continuous optimizer")
        self.btn_nest_continuous.setStyleSheet("QPushButton { background-color: #059669; color: #FFFFFF; border: 1px solid #10B981; } QPushButton:hover { background-color: #047857; }")
        self.btn_nest_continuous.clicked.connect(lambda: self._on_continuous_nest_start(self.inspector_panel.get_nesting_settings()))
        nb_layout.addWidget(self.btn_nest_continuous)

        self.btn_nest_stop = QPushButton("⏹ Stop")
        self.btn_nest_stop.setToolTip("Stop continuous nesting")
        self.btn_nest_stop.setStyleSheet("QPushButton { background-color: #DC2626; color: #FFFFFF; border: 1px solid #EF4444; } QPushButton:hover { background-color: #B91C1C; }")
        self.btn_nest_stop.setVisible(False)
        self.btn_nest_stop.clicked.connect(self._on_continuous_nest_stop)
        nb_layout.addWidget(self.btn_nest_stop)

        sep1 = QFrame()
        sep1.setFrameShape(QFrame.VLine)
        sep1.setStyleSheet("color: #1E293B;")
        nb_layout.addWidget(sep1)

        btn_nest_fit = QPushButton("⛶ Fit")
        btn_nest_fit.setStyleSheet("QPushButton { background-color: #1E293B; color: #CBD5E1; border: 1px solid #334155; } QPushButton:hover { background-color: #334155; color: #FFFFFF; }")
        btn_nest_fit.clicked.connect(self.viewer_nesting.fit_view)
        nb_layout.addWidget(btn_nest_fit)

        btn_nest_rotate = QPushButton("⟳ 90°")
        btn_nest_rotate.setStyleSheet("QPushButton { background-color: #1E293B; color: #CBD5E1; border: 1px solid #334155; } QPushButton:hover { background-color: #334155; color: #FFFFFF; }")
        btn_nest_rotate.clicked.connect(self.viewer_nesting.rotate_90)
        nb_layout.addWidget(btn_nest_rotate)
        nb_layout.addStretch(1)

        btn_nest_sheet_dxf = QPushButton("💾 Sheet DXF")
        btn_nest_sheet_dxf.setStyleSheet("QPushButton { background-color: #1E293B; color: #38BDF8; border: 1px solid #0284C7; } QPushButton:hover { background-color: #0284C7; color: #FFFFFF; }")
        btn_nest_sheet_dxf.clicked.connect(self.export_current_nested_sheet_dxf)
        nb_layout.addWidget(btn_nest_sheet_dxf)

        btn_nest_all_dxf = QPushButton("📦 All DXF")
        btn_nest_all_dxf.setStyleSheet("QPushButton { background-color: #1E293B; color: #CBD5E1; border: 1px solid #334155; } QPushButton:hover { background-color: #334155; color: #FFFFFF; }")
        btn_nest_all_dxf.clicked.connect(self.export_all_nested_sheets_dxf)
        nb_layout.addWidget(btn_nest_all_dxf)

        btn_nest_csv = QPushButton("📊 CSV")
        btn_nest_csv.setStyleSheet("QPushButton { background-color: #1E293B; color: #CBD5E1; border: 1px solid #334155; } QPushButton:hover { background-color: #334155; color: #FFFFFF; }")
        btn_nest_csv.clicked.connect(self.export_cut_list_csv)
        nb_layout.addWidget(btn_nest_csv)

        nesting_layout.addWidget(nest_bottom_bar, 0)
        self.center_tabs.addTab(nesting_container, make_tab_vector_icon("nest"), "Nesting Layouts")

        self.main_splitter.addWidget(self.center_tabs)

        # ── 3. Right Panel (Dynamic Contextual Inspector) ──────
        self.inspector_panel = InspectorPanel(self.center_tabs)
        self.inspector_panel.unfold_clicked.connect(self._on_unfold_requested)
        self.inspector_panel.nest_clicked.connect(self._on_nest_requested)
        self.inspector_panel.continuous_nest_start.connect(self._on_continuous_nest_start)
        self.inspector_panel.continuous_nest_stop.connect(self._on_continuous_nest_stop)
        self.inspector_panel.bend_style_changed.connect(self._on_bend_style_changed)
        self.inspector_panel.export_clicked.connect(self.export_current_pattern)
        self.inspector_panel.part_updated.connect(self._on_inspector_part_updated)
        self.inspector_panel.collapse_toggled.connect(self._on_inspector_collapse_toggled)
        self.inspector_panel.export_sheet_dxf_clicked.connect(self.export_current_nested_sheet_dxf)
        self.inspector_panel.export_all_dxf_clicked.connect(self.export_all_nested_sheets_dxf)
        self.inspector_panel.export_csv_clicked.connect(self.export_cut_list_csv)
        self.inspector_panel.copy_bends_clicked.connect(self._copy_bend_table_to_clipboard)
        self.inspector_panel.export_scope_dialog_requested.connect(self._on_export_scope_dialog)

        # ── Tab bar PathFinder corner widget when collapsed ──
        self.tab_pf_widget = TabBarPathFinderWidget(default_width=280)
        self.tab_pf_widget.dock_requested.connect(lambda: self.parts_panel.set_collapsed(False))
        self.parts_panel.parts_changed.connect(self._sync_tab_pf_info)
        self.center_tabs.setCornerWidget(self.tab_pf_widget, Qt.TopLeftCorner)
        self.tab_pf_widget.hide()

        # Connect dynamic tab switching after inspector panel is fully constructed
        self.center_tabs.currentChanged.connect(self._on_tab_changed)
        if hasattr(self.center_tabs, "tabBar") and self.center_tabs.tabBar():
            self.center_tabs.tabBar().tabBarClicked.connect(self._on_tab_bar_clicked)

        # Load and apply user's saved bend style preferences
        saved_bend_cfg = load_user_bend_style()
        self.inspector_panel.set_bend_style_config(saved_bend_cfg)
        self.viewer_flat.set_bend_style_config(
            style=saved_bend_cfg.get("style", "dashed"),
            strategy=saved_bend_cfg.get("strategy", "boundary"),
            tick_length=saved_bend_cfg.get("tick_length", 5.0),
            boundary_offset=saved_bend_cfg.get("boundary_offset", 2.0),
            show_annotations=saved_bend_cfg.get("show_annotations", False),
            include_bend_lines=saved_bend_cfg.get("include_bend_lines", True)
        )

        # Install event filter to keep floating rail and popup anchored on right edge
        self.center_tabs.installEventFilter(self)

        # Main splitter properties: left parts panel and full-width center tabs
        self.main_splitter.setCollapsible(0, False)
        self.main_splitter.setCollapsible(1, False)
        self.main_splitter.setStretchFactor(0, 0)
        self.main_splitter.setStretchFactor(1, 1)
        self.main_splitter.setSizes([280, 1000])
        root_layout.addWidget(self.main_splitter, 1)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if hasattr(self, "inspector_panel"):
            self.inspector_panel.reposition()

    def showEvent(self, event):
        super().showEvent(event)
        if hasattr(self, "inspector_panel"):
            self.inspector_panel.reposition()

    def eventFilter(self, watched, event):
        if hasattr(self, "center_tabs") and watched == self.center_tabs and event.type() in (QEvent.Resize, QEvent.LayoutRequest):
            if hasattr(self, "inspector_panel"):
                self.inspector_panel.reposition()
        return super().eventFilter(watched, event)

    def _init_status_bar(self):
        sb = self.statusBar()
        self.lbl_status = QLabel("Ready")
        self.lbl_status.setStyleSheet("color: #94A3B8; font-weight: 500; padding-left: 6px;")
        sb.addWidget(self.lbl_status, 1)

        self.progress_bar = QProgressBar()
        self.progress_bar.setFixedWidth(180)
        self.progress_bar.setFixedHeight(14)
        self.progress_bar.setVisible(False)
        sb.addPermanentWidget(self.progress_bar)

        self.lbl_units = QLabel("MMGS")
        self.lbl_units.setToolTip("Unit System: MMGS (millimeter, gram, second)")
        self.lbl_units.setStyleSheet("color: #94A3B8; font-size: 10px; font-weight: 700; padding: 1px 8px; border: 1px solid #1E293B; border-radius: 3px; background: #0E121E;")
        sb.addPermanentWidget(self.lbl_units)

        self.lbl_version = QLabel("CADANEST v2.0 (PySide6 Native)")
        self.lbl_version.setStyleSheet("color: #64748B; font-size: 10px; padding-right: 8px;")
        sb.addPermanentWidget(self.lbl_version)

    def toggle_parts_panel(self, force_visible=None):
        """Toggles the left parts hierarchy panel between expanded and collapsed upward."""
        if force_visible is not None:
            target_collapsed = not bool(force_visible)
        else:
            target_collapsed = not self.parts_panel.is_collapsed
        self.parts_panel.set_collapsed(target_collapsed)

    def _sync_tab_pf_info(self):
        if hasattr(self, "tab_pf_widget") and hasattr(self, "parts_panel"):
            self.tab_pf_widget.update_info(self.parts_panel.lbl_count.text())

    def _on_parts_collapse_toggled(self, is_collapsed: bool):
        """Called when parts panel collapses upward in-place or docks back."""
        self.main_splitter.setUpdatesEnabled(False)
        if is_collapsed:
            w = max(240, self.parts_panel.width())
            handle_w = self.main_splitter.handleWidth() if hasattr(self.main_splitter, "handleWidth") else 4
            self._saved_parts_panel_width = w
            self._sync_tab_pf_info()
            if hasattr(self, "tab_pf_widget"):
                self.tab_pf_widget.set_target_width(w + handle_w)
            self.parts_panel.hide()
            if hasattr(self, "tab_pf_widget"):
                self.tab_pf_widget.show()
        else:
            w = getattr(self, "_saved_parts_panel_width", 280)
            if hasattr(self, "tab_pf_widget"):
                self.tab_pf_widget.hide()
            self.parts_panel.show()
            self.main_splitter.setSizes([w, max(400, self.main_splitter.width() - w)])
        self.main_splitter.setUpdatesEnabled(True)
        self.main_splitter.update()
        if hasattr(self, "viewer_3d") and hasattr(self.viewer_3d, "display") and self.viewer_3d.display:
            try:
                self.viewer_3d.display.View.MustBeResized()
                self.viewer_3d.display.View.Redraw()
            except Exception:
                pass

    def _on_part_visibility_toggled(self, part_data: dict, visible: bool):
        """Live toggle of component visibility in OpenCASCADE 3D viewport."""
        if hasattr(self, "viewer_3d"):
            self.viewer_3d.set_part_visibility(part_data, visible)

    def toggle_inspector_panel(self, force_visible=None):
        """Toggles the right inspector popup panel."""
        if force_visible is not None:
            target_collapsed = not bool(force_visible)
        else:
            target_collapsed = not self.inspector_panel.is_collapsed

        self.inspector_panel.set_collapsed(target_collapsed)

    def _on_inspector_collapse_toggled(self, is_collapsed: bool):
        """Inspector panel is a floating popup overlay; splitter stays full-width."""
        pass

    def _on_tab_bar_clicked(self, index: int):
        """Ensures inspector panel opens when Flat Pattern tab is clicked, even if already on that tab."""
        if index == 1:
            self.inspector_panel.open_panel(tab_index=1)

    def _on_tab_changed(self, index: int):
        """Switches the right inspector panel page dynamically based on active tab with a smooth fade transition.
        Tab 0 (3D B-Rep)    → Inspector page 0
        Tab 1 (Flat 2D)     → Inspector page 1 (Auto-opens inspector window)
        Tab 2 (Job Queues)  → Inspector page 2 (nesting config, refresh job cards)
        Tab 3 (Nesting)     → Inspector page 2 (nesting config)
        """
        inspector_page = min(index, 2)
        if index == 1:
            # Auto-open right inspector popup for Flat Pattern & Bends
            self.inspector_panel.open_panel(tab_index=1)
        else:
            self.inspector_panel.set_active_tab(inspector_page)
            self.inspector_panel.reposition()

        curr_part = self.parts_panel.get_selected_part()
        if curr_part:
            self.inspector_panel.set_part(curr_part)
            if index == 1 and curr_part.get("flat_pattern"):
                fp = curr_part["flat_pattern"]
                self.viewer_flat.display_flat_pattern(
                    fp.get("boundary_polygons") or fp.get("boundary_polygon"),
                    fp.get("holes"),
                    fp.get("bend_lines"),
                    title=f"Flat Pattern — {curr_part['name']}"
                )

        if index in (2, 3) and self._nesting_results:
            self.inspector_panel.set_nesting_summary(self._nesting_results)
        if index == 2:
            # Switching to Job Queues tab: refresh cards with latest parts + sheet size
            self._refresh_job_queues()

        # Fluid cross-tab transition
        w = self.center_tabs.widget(index)
        if w:
            if self._tab_anim and self._tab_anim.state() == QPropertyAnimation.Running:
                self._tab_anim.stop()
            effect = QGraphicsOpacityEffect(w)
            w.setGraphicsEffect(effect)
            self._tab_anim = QPropertyAnimation(effect, b"opacity", self)
            self._tab_anim.setDuration(160)
            self._tab_anim.setStartValue(0.35)
            self._tab_anim.setEndValue(1.0)
            self._tab_anim.setEasingCurve(QEasingCurve.OutCubic)
            self._tab_anim.finished.connect(lambda: w.setGraphicsEffect(None))
            self._tab_anim.start()

    def set_status(self, text: str, progress: int = None):
        if isinstance(text, (int, float)) and isinstance(progress, str):
            progress, text = int(text), progress
        elif isinstance(text, (int, float)) and progress is None:
            progress, text = int(text), ""

        self.lbl_status.setText(str(text))
        if text:
            log_event("INFO", str(text))
        if progress is not None and isinstance(progress, int):
            self.progress_bar.setVisible(True)
            self.progress_bar.setValue(progress)
            if progress >= 100:
                QTimer.singleShot(1500, lambda: self.progress_bar.setVisible(False))
        elif progress is None:
            self.progress_bar.setVisible(False)

    def prompt_import_file(self):
        """Opens file dialog for CAD models and DXF drawings (supports multi-file batch selection)."""
        filepaths, _ = QFileDialog.getOpenFileNames(
            self,
            "Open CAD Model(s) or DXF Drawing(s)",
            "",
            "All Supported Files (*.stp *.step *.igs *.iges *.asm *.sldasm *.par *.psm *.dxf);;AutoCAD DXF (*.dxf);;STEP 3D (*.stp *.step);;Solid Edge (*.asm *.par *.psm);;All Files (*.*)"
        )
        if filepaths:
            self.import_files(filepaths)

    def import_files(self, filepaths):
        """Launches asynchronous CAD importer worker for single or multiple files."""
        if isinstance(filepaths, str):
            filepaths = [filepaths]
        if not filepaths:
            return
        QApplication.setOverrideCursor(Qt.WaitCursor)
        names = ", ".join(os.path.basename(f) for f in filepaths[:2])
        if len(filepaths) > 2:
            names += f" (+{len(filepaths) - 2} more)"
        self._current_loaded_filename = names
        self.set_status(f"Importing {names}...", 10)
        # Hide empty overlay immediately so it doesn't pop up during import
        if hasattr(self.viewer_3d, "empty_overlay"):
            self.viewer_3d.empty_overlay.hide()
        self._active_worker = CADImportWorker(filepaths, self)
        self._active_worker.progress.connect(self.set_status)
        self._active_worker.finished.connect(self._on_import_finished)
        self._active_worker.error.connect(self._on_worker_error)
        self._active_worker.start()

    def import_file(self, filepath: str):
        self.import_files([filepath])

    def _on_import_finished(self, parts: list):
        QApplication.restoreOverrideCursor()
        if not parts:
            QMessageBox.warning(self, "Import Warning", "No valid 3D solids found in the selected file(s).")
            self.set_status("Import finished — no parts found.")
            return

        # Invalidate 3D viewer assembly cache for fresh file
        self.viewer_3d.invalidate_assembly_cache()

        # Add parts in batch without intermediate signals to prevent viewport flashing
        self.parts_panel.blockSignals(True)
        for p in parts:
            self.parts_panel.add_part(p, refresh=False, emit_signal=False)

        # Sort hierarchy cleanly so assemblies and subcomponents are grouped (rebuilds tree once)
        self.parts_panel.sort_parts("hierarchy")
        self.parts_panel.blockSignals(False)

        # Update SolidWorks Title Bar breadcrumb
        if hasattr(self, "title_bar"):
            self.title_bar.set_document(
                getattr(self, "_current_loaded_filename", "CAD Model"),
                self.parts_panel.get_parts()
            )

        self.inspector_panel.update_job_options(self.parts_panel.get_parts())
        self._refresh_job_queues()
        self.set_status(f"Import complete: {len(parts)} parts loaded. Inspect 3D model, then click 'Flatten All Sheet Metal Parts' when ready.", 100)

        # Select appropriate part and switch to 3D Viewport
        if parts:
            self.center_tabs.setCurrentWidget(self.viewer_3d)
            has_assembly = any(p.get("is_assembly") or p.get("part_type") == "ASM" for p in parts)
            if has_assembly:
                self.viewer_3d.set_view_mode("assembled", emit_signal=False)
                self._current_3d_mode = "assembled"
                self.parts_panel.select_assembly_part(block_signals=True)
                self._display_all_assembled_3d(self.parts_panel.get_parts())
            else:
                self.viewer_3d.set_view_mode("selected", emit_signal=False)
                self._current_3d_mode = "selected"
                self.parts_panel.select_first_component_part()

    def _on_part_selected(self, row: int):
        parts = self.parts_panel.get_parts()
        if 0 <= row < len(parts):
            part = parts[row]
            if hasattr(self, "title_bar"):
                self.title_bar.set_active_part(part, parts)
            is_asm = bool(part.get("is_assembly") or part.get("part_type") == "ASM")

            if is_asm:
                if getattr(self, "_active_rendered_3d_mode", None) == "assembled":
                    self.inspector_panel.set_part(part)
                    return
                # User clicked an assembly row or ASM filter -> Go to 3D tab and assembled view
                self.center_tabs.setCurrentWidget(self.viewer_3d)
                self.viewer_3d.set_view_mode("assembled", emit_signal=False)
                self._current_3d_mode = "assembled"
                self._active_rendered_3d_mode = "assembled"
                self.viewer_3d.hide_separator_controls()
                self.viewer_3d.reset_separation()
                self._display_all_assembled_3d(parts)
                self.inspector_panel.set_part(part)
                self.viewer_flat.clear()
                return

            # Physical component part (PSM or PAR) selected
            self.inspector_panel.set_part(part)

            # If user was in assembled view, switch to single part view for the selected part
            if self._current_3d_mode == "assembled":
                self.viewer_3d.set_view_mode("selected", emit_signal=False)
                self._current_3d_mode = "selected"

            # Display in 3D Viewport depending on active 3D mode
            if self._current_3d_mode == "selected":
                self._active_rendered_3d_mode = "selected"
                self.viewer_3d.clear(show_overlay=False)
                if part.get("shape"):
                    part_col = part.get("color")
                    self.viewer_3d.display_shape(part["shape"], color=part_col, part_data=part)
                    self.viewer_3d.fit_all()
            elif self._current_3d_mode == "grid":
                self._active_rendered_3d_mode = "grid"
                self.viewer_3d.display_parts_grid(parts)

            # Update 2D Flat View
            if part.get("flat_pattern"):
                fp = part["flat_pattern"]
                self.viewer_flat.display_flat_pattern(
                    fp.get("boundary_polygons") or fp.get("boundary_polygon"),
                    fp.get("holes"),
                    fp.get("bend_lines"),
                    title=f"Flat Pattern — {part['name']}"
                )
            else:
                self.viewer_flat.clear()

    def _on_parts_list_changed(self):
        """Synchronizes 3D viewport, breadcrumbs, and inspector when parts/assemblies are removed."""
        parts = self.parts_panel.get_parts()

        # Update inspector queue options
        if hasattr(self, "inspector_panel"):
            self.inspector_panel.update_job_options(parts)

        # Invalidate 3D assembly cache
        if hasattr(self.viewer_3d, "invalidate_assembly_cache"):
            self.viewer_3d.invalidate_assembly_cache()

        if not parts:
            self.viewer_3d.clear()
            self.viewer_flat.clear()
            if hasattr(self, "title_bar"):
                self.title_bar.set_active_part(None, [])
            if hasattr(self, "inspector_panel"):
                self.inspector_panel.set_part(None)
            self.statusBar().showMessage("All parts removed from project.", 4000)
            return

        # Check if currently selected part is still in remaining parts
        selected = self.parts_panel.get_selected_part()
        if not selected or selected not in parts:
            has_assembly = any(p.get("is_assembly") or p.get("part_type") == "ASM" for p in parts)
            if has_assembly:
                self.parts_panel.select_assembly_part(block_signals=True)
                selected = self.parts_panel.get_selected_part()
            else:
                self.parts_panel.select_first_component_part()
                selected = self.parts_panel.get_selected_part()

        if hasattr(self, "title_bar") and selected:
            self.title_bar.set_active_part(selected, parts)
        if hasattr(self, "inspector_panel") and selected:
            self.inspector_panel.set_part(selected)

        # Refresh 3D viewport
        if self._current_3d_mode == "assembled":
            self._display_all_assembled_3d(parts)
        elif self._current_3d_mode == "grid":
            self.viewer_3d.display_parts_grid(parts)
        elif selected and selected.get("shape"):
            self.viewer_3d.clear(show_overlay=False)
            self.viewer_3d.display_shape(selected["shape"], color=selected.get("color"), part_data=selected)
            self.viewer_3d.fit_all()
        else:
            self.viewer_3d.clear(show_overlay=False)

        # Refresh 2D flat pattern view
        if selected and selected.get("flat_pattern"):
            fp = selected["flat_pattern"]
            self.viewer_flat.display_flat_pattern(
                fp.get("boundary_polygons") or fp.get("boundary_polygon"),
                fp.get("holes"),
                fp.get("bend_lines"),
                title=f"Flat Pattern — {selected.get('name', 'Part')}"
            )
        else:
            self.viewer_flat.clear()

        self.statusBar().showMessage(f"Project updated: {len(parts)} parts remaining.", 3000)

    def _on_3d_view_mode_changed(self, mode: str):
        parts = self.parts_panel.get_parts()
        if not parts:
            self._current_3d_mode = mode
            return

        if getattr(self, "_active_rendered_3d_mode", None) == mode:
            return

        self._active_rendered_3d_mode = mode
        self._current_3d_mode = mode

        if mode == "selected":
            self.viewer_3d.hide_separator_controls()
            self.viewer_3d.reset_separation()
            # When clicking "Part", auto-select the first real component part if assembly is selected
            selected_part = self.parts_panel.get_selected_part()
            if not selected_part or selected_part.get("is_assembly") or selected_part.get("part_type") == "ASM":
                self.parts_panel.select_first_component_part()
                selected_part = self.parts_panel.get_selected_part()

            part = selected_part or parts[0]
            self.viewer_3d.clear(show_overlay=False)
            if part.get("shape"):
                self.viewer_3d.display_shape(part["shape"], color=part.get("color"), part_data=part)
                self.viewer_3d.fit_all()
        elif mode == "assembled":
            self.viewer_3d.hide_separator_controls()
            self.viewer_3d.reset_separation()
            self.center_tabs.setCurrentWidget(self.viewer_3d)
            self.parts_panel.select_assembly_part(block_signals=True)
            asm_part = next((p for p in parts if p.get("is_assembly") or p.get("part_type") == "ASM"), None)
            if asm_part:
                self.inspector_panel.set_part(asm_part)
            self._display_all_assembled_3d(parts)
        elif mode == "grid":
            self.viewer_3d.display_parts_grid(parts)

    def _display_all_assembled_3d(self, parts: list):
        self.viewer_3d.display_assembled(parts)

    def _on_3d_viewport_part_clicked(self, part_or_idx):
        """Called when user clicks a part in 3D viewport or on hover tooltip badge.
        Opens that part in isolated Part view mode, selects that row in parts table,
        and updates the inspector & 2D flat view.
        """
        parts = self.parts_panel.get_parts()
        if isinstance(part_or_idx, dict):
            part = part_or_idx
            part_id = part.get("id")
            part_name = part.get("name")
            matched = next((p for p in parts if (part_id and p.get("id") == part_id) or (part_name and p.get("name") == part_name) or p is part), part)
            part = matched
        elif isinstance(part_or_idx, int) and 0 <= part_or_idx < len(parts):
            part = parts[part_or_idx]
        else:
            return

        # Switch 3D mode button to 'selected' (Part mode)
        self._current_3d_mode = "selected"
        self._active_rendered_3d_mode = "selected"
        self.viewer_3d.set_view_mode("selected", emit_signal=False)

        # Select row in parts table cleanly without signal feedback loop
        self.parts_panel.select_part(part, block_signals=True)

        # Ensure isolated 3D shape is displayed
        self.viewer_3d.clear(show_overlay=False)
        if part.get("shape"):
            self.viewer_3d.display_shape(part["shape"], color=part.get("color"), part_data=part)
            self.viewer_3d.fit_all()

        # Update inspector and 2D flat view
        self.inspector_panel.set_part(part)
        if part.get("flat_pattern"):
            fp = part["flat_pattern"]
            self.viewer_flat.display_flat_pattern(
                fp.get("boundary_polygons") or fp.get("boundary_polygon"),
                fp.get("holes"),
                fp.get("bend_lines"),
                title=f"Flat Pattern — {part['name']}"
            )
        else:
            self.viewer_flat.clear()

    def _populate_bend_table(self, bend_lines: list, part_name: str):
        pass

    def _clear_bend_table(self):
        pass

    def _copy_bend_table_to_clipboard(self):
        """Copies the bend sequence of active part to system clipboard as TSV."""
        part = self.parts_panel.get_selected_part()
        if not part or not part.get("flat_pattern"):
            QMessageBox.information(self, "Copy Bends", "No flat pattern data available.")
            return

        bends = part["flat_pattern"].get("bend_lines", [])
        if not bends:
            QMessageBox.information(self, "Copy Bends", f"No bend lines detected for {part.get('name', 'part')}.")
            return

        headers = ["#", "Direction", "Angle (°)", "Radius (mm)", "Length (mm)"]
        lines = ["\t".join(headers)]
        for i, b in enumerate(bends):
            direction = str(b.get("direction", "UP")).upper()
            angle = f"{b.get('angle', 90.0):.1f}°"
            radius = f"{b.get('radius', 2.0):.2f} mm"
            p1 = b.get("p1") or b.get("start")
            p2 = b.get("p2") or b.get("end")
            length = b.get("length", 0.0)
            if length == 0.0 and p1 and p2:
                length = math.hypot(p2[0] - p1[0], p2[1] - p1[1])
            lines.append(f"{i+1}\t{direction}\t{angle}\t{radius}\t{length:.1f} mm")

        tsv_content = "\n".join(lines)
        QApplication.clipboard().setText(tsv_content)
        self.set_status(f"Copied {len(bends)} bend lines to clipboard.", 100)

    def _on_unfold_requested(self, k_factor: float):
        part = self.parts_panel.get_selected_part()
        if not part or not part.get("shape"):
            QMessageBox.warning(self, "Unfold", "Please select a part to unfold.")
            return

        QApplication.setOverrideCursor(Qt.WaitCursor)
        self.set_status(f"Flattening {part['name']} (K={k_factor:.2f})...", 20)
        self._active_worker = UnfolderWorker(part["shape"], k_factor=k_factor, thickness=part.get("thickness"), parent=self)
        self._active_worker.progress.connect(self.set_status)
        self._active_worker.finished.connect(lambda res: self._on_unfold_finished(part, res))
        self._active_worker.error.connect(self._on_worker_error)
        self._active_worker.start()

    def _on_unfold_finished(self, part: dict, pattern: dict):
        QApplication.restoreOverrideCursor()
        part["flat_pattern"] = pattern
        part["bend_count"] = len(pattern.get("bend_lines", []))

        # Update parts panel table status badge to ✓ FLAT
        selected = self.parts_panel.table.selectedItems()
        if selected:
            row = selected[0].row()
            self.parts_panel.update_part_status(row, pattern)

        # Update 2D View, Bend Table and Inspector
        self.viewer_flat.display_flat_pattern(
            pattern.get("boundary_polygons") or pattern.get("boundary_polygon"),
            pattern.get("holes"),
            pattern.get("bend_lines"),
            title=f"Flat Pattern — {part['name']}"
        )
        self._populate_bend_table(pattern.get("bend_lines", []), part["name"])
        self.inspector_panel.set_part(part)

        self.center_tabs.setCurrentWidget(self.viewer_flat.parentWidget())
        self.set_status(f"Part {part['name']} flattened successfully.", 100)

    def _on_batch_unfold_requested(self):
        """Batch flattens all sheet metal parts in a background worker."""
        parts = self.parts_panel.get_parts()
        sheet_parts = [
            p for p in parts
            if not p.get("is_assembly") and p.get("is_sheet_metal", True) and not p.get("flat_pattern")
        ]

        if not sheet_parts:
            all_sm = [p for p in parts if not p.get("is_assembly") and p.get("is_sheet_metal", True)]
            if all_sm:
                QMessageBox.information(self, "Batch Flatten", f"All {len(all_sm)} sheet metal parts are already flattened!")
            else:
                QMessageBox.information(self, "Batch Flatten", "No unflattened sheet metal parts found to unfold.")
            return

        self._start_batch_unfold(sheet_parts)

    def _start_batch_unfold(self, sheet_parts: list, silent: bool = False):
        QApplication.setOverrideCursor(Qt.WaitCursor)
        self.set_status(f"Batch unfolding {len(sheet_parts)} sheet metal parts...", 5)
        self._active_worker = BatchUnfolderWorker(sheet_parts, self)
        self._active_worker.progress.connect(self.set_status)
        self._active_worker.part_flattened.connect(lambda idx, pat: self._on_batch_part_flattened(sheet_parts, idx, pat))
        self._active_worker.finished.connect(lambda succ, tot: self._on_batch_unfold_finished(sheet_parts, succ, tot, silent=silent))
        self._active_worker.error.connect(self._on_worker_error)
        self._active_worker.start()

    def _on_batch_part_flattened(self, sheet_parts: list, idx: int, pat: dict):
        if 0 <= idx < len(sheet_parts):
            part = sheet_parts[idx]
            part["flat_pattern"] = pat
            part["bend_count"] = len(pat.get("bend_lines", []))
            self.parts_panel.refresh_all_parts_display()

    def _on_batch_unfold_finished(self, sheet_parts: list, succ: int, tot: int, silent: bool = False):
        QApplication.restoreOverrideCursor()
        self.parts_panel.refresh_all_parts_display()
        self.inspector_panel.update_job_options(self.parts_panel.get_parts())
        self._refresh_job_queues()
        self.set_status(f"Batch unfold complete: {succ} of {tot} parts flattened successfully.", 100)

        # Apply active bend style config to viewer before displaying
        b_cfg = self.inspector_panel.get_bend_style_config()
        self.viewer_flat.set_bend_style_config(
            style=b_cfg.get("style", "dashed"),
            strategy=b_cfg.get("strategy", "boundary"),
            tick_length=b_cfg.get("tick_length", 5.0),
            boundary_offset=b_cfg.get("boundary_offset", 2.0),
            show_annotations=b_cfg.get("show_annotations", False),
            include_bend_lines=b_cfg.get("include_bend_lines", True)
        )

        # If currently selected part was flattened, refresh 2D view and inspector
        curr_part = self.parts_panel.get_selected_part()
        if not curr_part and sheet_parts:
            curr_part = sheet_parts[0]
            self.parts_panel.select_part(curr_part)

        if curr_part and curr_part.get("flat_pattern"):
            fp = curr_part["flat_pattern"]
            self.viewer_flat.display_flat_pattern(
                fp.get("boundary_polygons") or fp.get("boundary_polygon"),
                fp.get("holes"),
                fp.get("bend_lines"),
                title=f"Flat Pattern — {curr_part['name']}"
            )
            self._populate_bend_table(fp.get("bend_lines", []), curr_part["name"])
            self.inspector_panel.set_part(curr_part)

        if not silent:
            QMessageBox.information(
                self,
                "Batch Unfold Complete",
                f"Successfully flattened {succ} of {tot} sheet metal parts!"
            )

    def _on_inspector_part_updated(self, part_data: dict):
        """Synchronizes Inspector modifications with the parts library table."""
        self.parts_panel.refresh_all_parts_display()
        self.inspector_panel.update_job_options(self.parts_panel.get_parts())
        self._refresh_job_queues()

    def _refresh_job_queues(self):
        """Updates the Job Queues panel with the latest parts and current sheet size."""
        settings = self.inspector_panel.get_nesting_settings()
        self.job_queues_panel.update_parts(
            self.parts_panel.get_parts(),
            settings.get("sheet_width", 2500.0),
            settings.get("sheet_height", 1250.0)
        )
        if hasattr(self, "btn_back_to_queues") and hasattr(self.job_queues_panel, "_group_cards"):
            cnt = len(self.job_queues_panel._group_cards)
            suffix = f" ({cnt} queue{'s' if cnt != 1 else ''})" if cnt > 0 else ""
            self.btn_back_to_queues.setText(f"← Queues{suffix}")

        # Synchronize Tab 3 Ribbon's active queue dropdown for strict gauge isolation
        if hasattr(self, "combo_active_queue"):
            self.combo_active_queue.blockSignals(True)
            prev_data = self.combo_active_queue.currentData()
            self.combo_active_queue.clear()

            groups = {}
            for p in self.parts_panel.get_parts():
                if p.get("is_assembly") or not p.get("is_sheet_metal", True):
                    continue
                mat = p.get("material", "Mild Steel")
                thk = float(p.get("thickness", 2.0))
                key = (mat, thk)
                groups[key] = groups.get(key, 0) + int(p.get("quantity", 1))

            sel_idx = 0
            idx = 0
            for (mat, thk), qty in sorted(groups.items()):
                self.combo_active_queue.addItem(f"Job: {mat} {thk:.1f}mm ({qty} blanks)", (mat, thk))
                if prev_data and prev_data == (mat, thk):
                    sel_idx = idx
                idx += 1

            if self.combo_active_queue.count() == 0:
                self.combo_active_queue.addItem("Job: No Sheets Loaded", None)
            else:
                self.combo_active_queue.setCurrentIndex(sel_idx)
                c_data = self.combo_active_queue.currentData()
                if c_data:
                    self._active_nest_job_filter = {"material": c_data[0], "thickness": c_data[1]}
            self.combo_active_queue.blockSignals(False)

    def _on_active_queue_changed(self, index: int):
        data = self.combo_active_queue.currentData()
        if data and isinstance(data, (tuple, list)):
            mat, thk = data[0], data[1]
            self._active_nest_job_filter = {"material": mat, "thickness": thk}
        else:
            self._active_nest_job_filter = None

    def _on_job_queue_nest_requested(self, settings: dict):
        """Handles a 'Nest Job Run' click from the Job Queues panel."""
        mat = settings.get("material_filter")
        thk = settings.get("thickness_filter")
        sw = settings.get("sheet_width", 2500.0)
        sh = settings.get("sheet_height", 1250.0)

        # Record active job filter
        self._active_nest_job_filter = {"material": mat, "thickness": thk}

        # Synchronize combo_active_queue selection
        if hasattr(self, "combo_active_queue"):
            self.combo_active_queue.blockSignals(True)
            for i in range(self.combo_active_queue.count()):
                d = self.combo_active_queue.itemData(i)
                if d and d[0] == mat and (thk is None or abs(float(d[1] or 0) - float(thk or 0)) < 0.05):
                    self.combo_active_queue.setCurrentIndex(i)
                    break
            self.combo_active_queue.blockSignals(False)

        # Sync 10-Second Quick Setup inputs
        for i in range(self.combo_qs_sheet.count()):
            txt = self.combo_qs_sheet.itemText(i)
            if str(int(sw)) in txt and str(int(sh)) in txt:
                self.combo_qs_sheet.setCurrentIndex(i)
                break

        # Also sync inspector panel combo if present
        if mat and hasattr(self, "inspector_panel"):
            combo = getattr(self.inspector_panel, 'combo_nest_job', None)
            if combo:
                for i in range(combo.count()):
                    d = combo.itemData(i)
                    if d and d[0] == mat and (thk is None or abs(float(d[1] or 0) - float(thk or 0)) < 0.05):
                        combo.setCurrentIndex(i)
                        break

        # Switch to Nesting Results tab (index 3) and run
        self.center_tabs.setCurrentIndex(3)
        self.nest_quick_setup.setVisible(True)
        self.btn_toggle_setup_drawer.setChecked(True)
        self._start_auto_nest_from_quick_setup()

    def _on_nest_all_queues(self):
        """Triggered from '⚡ Nest All Queues' button in Job Queues panel header."""
        self._active_nest_job_filter = None
        if hasattr(self, "combo_active_queue"):
            self.combo_active_queue.blockSignals(True)
            if self.combo_active_queue.findText("Job: All Queues") == -1:
                self.combo_active_queue.insertItem(0, "Job: All Queues", None)
            self.combo_active_queue.setCurrentIndex(0)
            self.combo_active_queue.blockSignals(False)
        self.center_tabs.setCurrentIndex(3)
        self.nest_quick_setup.setVisible(True)
        self.btn_toggle_setup_drawer.setChecked(True)
        self._start_auto_nest_from_quick_setup()

    def _on_bend_style_changed(self, cfg: dict):
        """Applies bend styling rules (dotted-dash vs ticks, strategies, offsets) to 2D canvas."""
        self.viewer_flat.set_bend_style_config(
            style=cfg.get("style", "dashed"),
            strategy=cfg.get("strategy", "boundary"),
            tick_length=cfg.get("tick_length", 5.0),
            boundary_offset=cfg.get("boundary_offset", 2.0),
            show_annotations=cfg.get("show_annotations", False),
            include_bend_lines=cfg.get("include_bend_lines", True)
        )
        part = self.parts_panel.get_selected_part()
        if part and part.get("flat_pattern"):
            fp = part["flat_pattern"]
            self.viewer_flat.display_flat_pattern(
                fp.get("boundary_polygons") or fp.get("boundary_polygon"),
                fp.get("holes"),
                fp.get("bend_lines"),
                title=f"Flat Pattern — {part['name']}"
            )

    def _prepare_nest_items(self, settings: dict) -> list:
        parts = self.parts_panel.get_parts()
        if not parts:
            return []

        mat_filter = settings.get("material_filter")
        thk_filter = settings.get("thickness_filter")

        # Strict Gauge Isolation: If no filter was passed, infer from active queue
        if mat_filter is None and thk_filter is None:
            if hasattr(self, "_active_nest_job_filter") and self._active_nest_job_filter:
                mat_filter = self._active_nest_job_filter.get("material")
                thk_filter = self._active_nest_job_filter.get("thickness")
            elif hasattr(self, "combo_active_queue") and self.combo_active_queue.count() > 0:
                c_data = self.combo_active_queue.currentData()
                if c_data and isinstance(c_data, (tuple, list)):
                    mat_filter, thk_filter = c_data[0], c_data[1]

        sets_mult = max(1, int(settings.get("sets_multiplier", 1)))

        nest_items = []

        for p in parts:
            if p.get("is_assembly") or not p.get("is_sheet_metal", True):
                continue

            i_mat = p.get("material", "Mild Steel")
            try:
                i_thk = float(p.get("thickness", 2.0))
            except (ValueError, TypeError):
                i_thk = 2.0

            # Strict gauge & material isolation
            if mat_filter and mat_filter != "ALL" and str(i_mat).strip().lower() != str(mat_filter).strip().lower():
                continue
            if thk_filter is not None and abs(i_thk - float(thk_filter)) > 0.05:
                continue

            polys = []
            all_holes = []
            if p.get("flat_pattern"):
                fp = p["flat_pattern"]
                if fp.get("boundary_polygons"):
                    polys = fp["boundary_polygons"]
                elif fp.get("boundary_polygon"):
                    polys = [fp["boundary_polygon"]]
                all_holes = fp.get("holes", [])
            elif p.get("shape"):
                # Delegate unfolding to background worker thread to keep UI completely responsive!
                base_qty = max(1, int(p.get("quantity", 1)))
                total_qty = base_qty * sets_mult
                for q in range(total_qty):
                    nest_items.append({
                        "id": f"{p['name']}_{q+1}",
                        "name": p["name"],
                        "shape": p["shape"],
                        "polygon": None,
                        "holes": [],
                        "material": i_mat,
                        "thickness": i_thk,
                        "quantity": 1
                    })
                continue

            if polys:
                from shapely.geometry import Polygon as SPoly, Point as SPoint
                base_qty = max(1, int(p.get("quantity", 1)))
                total_qty = base_qty * sets_mult

                # Determine if this is truly a multi-body part (assembly) or
                # just a single-body STEP whose unfolder returned multiple rings.
                # For a single non-assembly part we pick the LARGEST polygon as the
                # representative blank — the smaller fragments are either separate
                # unfolded tabs or artefacts of the topological unfold.
                is_multi_body = p.get("is_assembly", False) or p.get("multi_body", False)

                if not is_multi_body and len(polys) > 1:
                    # Pick largest polygon by area
                    def poly_area(pts):
                        try:
                            return SPoly(pts).area if len(pts) >= 3 else 0.0
                        except Exception:
                            return 0.0
                    polys = [max(polys, key=poly_area)]

                for sub_idx, sub_poly in enumerate(polys):
                    if len(sub_poly) < 3:
                        continue
                    sub_sp = None
                    try:
                        sub_sp = SPoly(sub_poly)
                    except Exception:
                        pass

                    sub_holes = []
                    if sub_sp:
                        for h in all_holes:
                            if len(h) >= 3:
                                try:
                                    mid_pt = SPoint(sum(pt[0] for pt in h) / len(h), sum(pt[1] for pt in h) / len(h))
                                    if sub_sp.contains(mid_pt):
                                        sub_holes.append(h)
                                except Exception:
                                    pass
                    else:
                        sub_holes = all_holes if len(polys) == 1 else []

                    name_suffix = f" (Body {sub_idx+1})" if len(polys) > 1 else ""
                    part_label = f"{p['name']}{name_suffix}"
                    for q in range(total_qty):
                        nest_items.append({
                            "id": f"{part_label}_{q+1}",
                            "name": part_label,
                            "polygon": sub_poly,
                            "holes": sub_holes,
                            "material": i_mat,
                            "thickness": i_thk,
                            "quantity": 1
                        })

        return nest_items

    def _start_auto_nest_from_quick_setup(self):
        """Builds settings from the 10-Second Quick Setup Bar and starts high-yield nesting."""
        sheet_text = self.combo_qs_sheet.currentText()
        sw, sh = 2500.0, 1250.0
        if "3000" in sheet_text:
            sw, sh = 3000.0, 1500.0
        elif "2000" in sheet_text:
            sw, sh = 2000.0, 1000.0
        elif "1219" in sheet_text or "4'" in sheet_text:
            sw, sh = 2438.0, 1219.0
        elif "2500" in sheet_text:
            sw, sh = 2500.0, 1250.0
        elif "×" in sheet_text:
            try:
                parts = sheet_text.split("×")
                sw = float(parts[0].replace("mm", "").strip())
                sh = float(parts[1].replace("mm", "").strip())
            except Exception:
                sw, sh = 2500.0, 1250.0

        spacing = self.spin_qs_spacing.value()
        margin = self.spin_qs_margin.value()
        pip = self.chk_qs_pip.isChecked()
        spill = self.chk_qs_spill.isChecked()
        strat = "kit" if self.btn_qs_kit.isChecked() else "autofill"

        filter_mat = None
        filter_thk = None
        # Strict Gauge Isolation: Resolve active queue material & thickness
        if hasattr(self, "combo_active_queue") and self.combo_active_queue.count() > 0:
            c_data = self.combo_active_queue.currentData()
            if c_data and isinstance(c_data, (tuple, list)):
                filter_mat, filter_thk = c_data[0], c_data[1]
                self._active_nest_job_filter = {"material": filter_mat, "thickness": filter_thk}

        if filter_mat is None and hasattr(self, "_active_nest_job_filter") and self._active_nest_job_filter:
            filter_mat = self._active_nest_job_filter.get("material")
            filter_thk = self._active_nest_job_filter.get("thickness")

        settings = {
            "sheet_width": sw,
            "sheet_height": sh,
            "part_spacing": spacing,
            "sheet_margin": margin,
            "enable_part_in_part": pip,
            "allow_rotation": True,
            "allow_multi_sheet": spill,
            "max_sheets": 50 if spill else 1,
            "strategy": strat,
            "material_filter": filter_mat,
            "thickness_filter": filter_thk,
            "sets_multiplier": 1,
        }

        # Show solving HUD with descriptive context
        self.nest_solving_hud.setVisible(True)
        job_tag = f"{filter_mat} {filter_thk:.1f}mm" if (filter_mat and filter_thk is not None) else "Active Queue"
        self.lbl_solving_status.setText(f"⚡ Packing {job_tag} across {sw:.0f}×{sh:.0f}mm stock...")
        self.pbar_solving.setValue(25)

        self.center_tabs.setCurrentIndex(3)
        self._on_nest_requested(settings)

    def _on_nest_requested(self, settings: dict):
        nest_items = self._prepare_nest_items(settings)
        if not nest_items:
            self.nest_solving_hud.setVisible(False)
            QMessageBox.warning(self, "Nesting", "No parts matching the selected job filter could be prepared for nesting.")
            return

        self.center_tabs.setCurrentIndex(3)
        self.nest_solving_hud.setVisible(True)
        self.lbl_solving_status.setText(f"⚡ Solving placement for {len(nest_items)} blanks...")
        self.pbar_solving.setValue(35)
        QApplication.setOverrideCursor(Qt.WaitCursor)
        self.set_status(f"Running high-yield auto-nesting for {len(nest_items)} items...", 20)
        self._active_worker = NestingWorker(nest_items, settings, self)
        self._active_worker.progress.connect(self._on_nest_worker_progress)
        self._active_worker.finished.connect(self._on_nest_finished)
        self._active_worker.error.connect(self._on_worker_error)
        self._active_worker.start()

    def _on_nest_worker_progress(self, a, b=None):
        if isinstance(a, int) and isinstance(b, str):
            pct, msg = a, b
        elif isinstance(a, str) and isinstance(b, int):
            msg, pct = a, b
        elif isinstance(a, str):
            msg, pct = a, 50
        else:
            pct, msg = int(a or 50), str(b or "")
        self.set_status(msg, pct)
        if hasattr(self, "lbl_solving_status"):
            self.lbl_solving_status.setText(f"⚡ {msg}")
        if hasattr(self, "pbar_solving"):
            self.pbar_solving.setValue(pct)

    def _on_continuous_nest_start(self, settings: dict):
        nest_items = self._prepare_nest_items(settings)
        if not nest_items:
            self.nest_solving_hud.setVisible(False)
            QMessageBox.warning(self, "Nesting", "No parts matching the selected job filter could be prepared for nesting.")
            return

        # Stop any existing worker safely
        if self._active_worker and self._active_worker.isRunning():
            if isinstance(self._active_worker, ContinuousNestingWorker):
                self._active_worker.stop()
                self._active_worker.wait(500)

        self.center_tabs.setCurrentIndex(3)
        self.inspector_panel.set_solver_running(True)
        if hasattr(self, "btn_nest_stop"):
            self.btn_nest_stop.setVisible(True)
        if hasattr(self, "btn_nest_quick"):
            self.btn_nest_quick.setEnabled(False)
        if hasattr(self, "btn_nest_continuous"):
            self.btn_nest_continuous.setEnabled(False)
        self.nest_solving_hud.setVisible(True)
        self.lbl_solving_status.setText(f"⚡ Starting continuous compaction optimization for {len(nest_items)} items...")
        self.pbar_solving.setValue(10)
        self.set_status(f"Starting continuous optimization for {len(nest_items)} items...", 5)

        self._active_worker = ContinuousNestingWorker(nest_items, settings, self)
        self._active_worker.progress.connect(self._on_continuous_nest_progress)
        self._active_worker.solution_improved.connect(self._on_continuous_solution_improved)
        self._active_worker.finished.connect(self._on_continuous_nest_finished)
        self._active_worker.error.connect(self._on_worker_error)
        self._active_worker.start()

    def _on_continuous_nest_stop(self):
        QApplication.restoreOverrideCursor()
        self.nest_solving_hud.setVisible(False)
        if self._active_worker and isinstance(self._active_worker, ContinuousNestingWorker):
            self._active_worker.stop()
        self.inspector_panel.set_solver_running(False)
        if hasattr(self, "btn_nest_stop"):
            self.btn_nest_stop.setVisible(False)
        if hasattr(self, "btn_nest_quick"):
            self.btn_nest_quick.setEnabled(True)
        if hasattr(self, "btn_nest_continuous"):
            self.btn_nest_continuous.setEnabled(True)
        self.set_status("Continuous nesting optimizer stopped.", 100)

    def _on_continuous_nest_progress(self, iteration: int, msg: str):
        self.set_status(f"Nesting: {msg}")
        if hasattr(self, "lbl_solving_status"):
            self.lbl_solving_status.setText(f"⚡ Iteration #{iteration}: {msg}")
        best_util = self._nesting_results.get("overall_utilization", 0.0) if self._nesting_results else 0.0
        total_sheets = self._nesting_results.get("total_sheets", 1) if self._nesting_results else 1
        self.inspector_panel.update_optimization_progress(iteration, msg, best_util, total_sheets)

    def _on_continuous_solution_improved(self, nest_res: dict):
        self._nesting_results = nest_res
        self._apply_sheet_sorting()
        self.inspector_panel.set_nesting_summary(nest_res)

        sheets = nest_res.get("sheets", [])
        self._update_sheet_carousel_tabs(sheets)
        curr_idx = max(0, min(self.combo_sheets.currentIndex(), len(sheets) - 1))
        if sheets:
            self._display_nested_sheet(curr_idx)

    def _on_continuous_nest_finished(self, nest_res: dict):
        QApplication.restoreOverrideCursor()
        self.nest_solving_hud.setVisible(False)
        self.inspector_panel.set_solver_running(False)
        if hasattr(self, "btn_nest_stop"):
            self.btn_nest_stop.setVisible(False)
        if hasattr(self, "btn_nest_quick"):
            self.btn_nest_quick.setEnabled(True)
        if hasattr(self, "btn_nest_continuous"):
            self.btn_nest_continuous.setEnabled(True)
        self._on_nest_finished(nest_res)

    def _on_sheet_sort_changed(self, index: int):
        if not self._nesting_results or not self._nesting_results.get("sheets"):
            return
        self._apply_sheet_sorting()
        if self._nesting_results.get("sheets"):
            self._display_nested_sheet(0)

    def _apply_sheet_sorting(self):
        if not self._nesting_results or not self._nesting_results.get("sheets"):
            return

        sheets = self._nesting_results["sheets"]
        sort_mode = self.combo_sheet_sort.currentIndex() if hasattr(self, "combo_sheet_sort") else 0

        if sort_mode == 0:
            # Utilization descending WITHIN same material and gauge
            sheets.sort(key=lambda s: (s.get("material", ""), float(s.get("thickness", 0.0)), -s.get("utilization", 0.0)))
        elif sort_mode == 1:
            # Sheet index ascending WITHIN same material and gauge
            sheets.sort(key=lambda s: (s.get("material", ""), float(s.get("thickness", 0.0)), s.get("sheet_index", 0)))
        elif sort_mode == 2:
            # Parts count descending WITHIN same material and gauge
            sheets.sort(key=lambda s: (s.get("material", ""), float(s.get("thickness", 0.0)), -len(s.get("placements", []))))

        self.combo_sheets.blockSignals(True)
        self.combo_sheets.clear()
        for s in sheets:
            idx = s.get("sheet_index", 1)
            util = s.get("utilization", 0.0) * 100
            placements = len(s.get("placements", []))
            mat = s.get("material", "")
            thk = s.get("thickness", 0.0)
            tag = f" [{mat} {thk:.1f}mm]" if mat else ""
            self.combo_sheets.addItem(f"Sheet #{idx}{tag} — {placements} parts ({util:.1f}% used)")
        self.combo_sheets.blockSignals(False)

    def _on_nest_finished(self, nest_res: dict):
        QApplication.restoreOverrideCursor()
        self.nest_solving_hud.setVisible(False)
        self._nesting_results = nest_res
        self._apply_sheet_sorting()
        self.inspector_panel.set_nesting_summary(nest_res)

        self.center_tabs.setCurrentIndex(3)

        sheets = nest_res.get("sheets", [])
        self._update_sheet_carousel_tabs(sheets)

        if sheets:
            self._display_nested_sheet(0)

        total_sheets = nest_res.get("total_sheets", len(sheets))
        total_parts = nest_res.get("total_parts_nested", 0)
        overall_util = nest_res.get("overall_utilization", 0.0) * 100
        self.lbl_nest_sheets.setText(f"{total_sheets} Sheet{'s' if total_sheets != 1 else ''}")
        self.lbl_nest_parts.setText(f"Parts: {total_parts} Placed")
        self.set_status(f"Nesting complete: {total_parts} parts packed across {total_sheets} sheet(s) ({overall_util:.1f}% avg util).", 100)

    def _on_prev_sheet(self):
        curr = self.combo_sheets.currentIndex()
        if curr > 0:
            self.combo_sheets.setCurrentIndex(curr - 1)

    def _on_next_sheet(self):
        curr = self.combo_sheets.currentIndex()
        if curr < self.combo_sheets.count() - 1:
            self.combo_sheets.setCurrentIndex(curr + 1)

    def _on_nesting_sheet_changed(self, index: int):
        if self._nesting_results and 0 <= index < len(self._nesting_results.get("sheets", [])):
            self._display_nested_sheet(index)

    def _update_sheet_carousel_tabs(self, sheets: list):
        """Populates the visual Sheet Carousel Bar with material-partitioned pill tabs: [ 📄 MS 1.6mm #1 (86%) ] | [ 📄 SS 3.0mm #1 (80%) ]."""
        while self.carousel_tabs_layout.count():
            item = self.carousel_tabs_layout.takeAt(0)
            widget = item.widget()
            if widget:
                widget.deleteLater()

        self._sheet_tab_buttons = []
        if not sheets:
            lbl_empty = QLabel("No sheets generated yet")
            lbl_empty.setStyleSheet("color: #475569; font-size: 11px; font-style: italic;")
            self.carousel_tabs_layout.addWidget(lbl_empty)
            self.carousel_tabs_layout.addStretch(1)
            return

        last_mat_key = None
        for idx, s in enumerate(sheets):
            s_idx = s.get("sheet_index", idx + 1)
            util = s.get("utilization", 0.0) * 100
            p_count = len(s.get("placements", []))
            mat = s.get("material", "Mild Steel")
            thk = float(s.get("thickness", 2.0))
            mat_key = (mat, thk)

            # Insert visual gauge partition separator if material changes
            if last_mat_key is not None and mat_key != last_mat_key:
                sep = QLabel("|")
                sep.setStyleSheet("color: #334155; font-weight: 700; font-size: 12px; margin: 0 4px;")
                self.carousel_tabs_layout.addWidget(sep)
            last_mat_key = mat_key

            # Abbreviate material for clean pill label
            mat_abbr = "MS" if "mild" in mat.lower() else ("SS" if "stainless" in mat.lower() else ("AL" if "alum" in mat.lower() else mat[:3].upper()))
            pill_text = f"📄 {mat_abbr} {thk:.1f}mm #{s_idx} ({util:.0f}%)"

            btn = QPushButton(pill_text)
            btn.setCheckable(True)
            btn.setToolTip(f"Sheet {s_idx} [{mat} {thk:.1f}mm]: {p_count} parts placed, {util:.1f}% material utilization")
            btn.setProperty("sheet_index", idx)
            btn.setStyleSheet("""
                QPushButton {
                    background: #111522; color: #94A3B8; font-weight: 700; font-size: 11px;
                    padding: 3px 10px; border-radius: 4px; border: 1px solid #1E2333;
                }
                QPushButton:hover {
                    background: #161B26; color: #E2E8F0; border-color: #334155;
                }
                QPushButton:checked {
                    background: #0284C7; color: #FFFFFF; border-color: #38BDF8; font-weight: 800;
                }
            """)
            btn.clicked.connect(lambda checked=False, i=idx: self._select_sheet_tab(i))
            self.carousel_tabs_layout.addWidget(btn)
            self._sheet_tab_buttons.append(btn)

        self.carousel_tabs_layout.addStretch(1)
        curr_idx = max(0, min(self.combo_sheets.currentIndex(), len(sheets) - 1))
        self._highlight_sheet_tab(curr_idx)

    def _select_sheet_tab(self, index: int):
        self.combo_sheets.setCurrentIndex(index)
        self._highlight_sheet_tab(index)
        self._display_nested_sheet(index)

    def _highlight_sheet_tab(self, index: int):
        if hasattr(self, "_sheet_tab_buttons"):
            for i, btn in enumerate(self._sheet_tab_buttons):
                btn.setChecked(i == index)

    def _on_canvas_placement_changed(self, data: dict):
        """Dynamic real-time update when an operator nudges or rotates blanks on canvas."""
        util = float(data.get("utilization", 0.0))
        if util >= 75.0:
            color = "#10B981"
        elif util >= 50.0:
            color = "#F59E0B"
        else:
            color = "#EF4444"

        self.lbl_util_badge.setText(f"{util:.1f}% UTILIZATION")
        self.lbl_util_badge.setStyleSheet(f"""
            background-color: {color}20;
            color: {color};
            font-weight: 800;
            font-size: 11px;
            padding: 4px 10px;
            border-radius: 4px;
            border: 1px solid {color}50;
        """)

        # Update scrap readout
        curr_idx = max(0, self.combo_sheets.currentIndex())
        sheets = self._nesting_results.get("sheets", []) if self._nesting_results else []
        if 0 <= curr_idx < len(sheets):
            sheet = sheets[curr_idx]
            w = sheet.get("sheet_width", 2500.0)
            h = sheet.get("sheet_height", 1250.0)
            sheet_area_m2 = (w * h) / 1e6
            scrap_m2 = sheet_area_m2 * (1.0 - (util / 100.0))
            self.lbl_nest_scrap.setText(f"Scrap: {scrap_m2:.2f} m²")
            sheet["utilization"] = util / 100.0
            if data.get("remnant"):
                sheet["remnant"] = data["remnant"]
            if data.get("placements"):
                sheet["placements"] = data["placements"]

            # Update carousel tab button label
            if hasattr(self, "_sheet_tab_buttons") and curr_idx < len(self._sheet_tab_buttons):
                s_idx = sheet.get("sheet_index", curr_idx + 1)
                mat = sheet.get("material", "")
                thk = float(sheet.get("thickness", 2.0))
                mat_abbr = "MS" if "mild" in mat.lower() else ("SS" if "stainless" in mat.lower() else ("AL" if "alum" in mat.lower() else mat[:3].upper()))
                tag = f"{mat_abbr} {thk:.1f}mm " if mat else ""
                self._sheet_tab_buttons[curr_idx].setText(f"📄 {tag}#{s_idx} ({util:.0f}%)")

        self.set_status(f"Blank adjusted on canvas — Sheet #{curr_idx + 1} updated ({util:.1f}% util).", 100)

    def _display_nested_sheet(self, index: int):
        sheets = self._nesting_results.get("sheets", [])
        if 0 <= index < len(sheets):
            sheet = sheets[index]
            w = sheet.get("sheet_width", 2500.0)
            h = sheet.get("sheet_height", 1250.0)
            util = sheet.get("utilization", 0.0) * 100
            placements = sheet.get("placements", [])

            if util >= 75.0:
                color = "#10B981"
            elif util >= 50.0:
                color = "#F59E0B"
            else:
                color = "#EF4444"

            self.lbl_util_badge.setText(f"{util:.1f}% UTILIZATION")
            self.lbl_util_badge.setStyleSheet(f"""
                background-color: {color}20;
                color: {color};
                font-weight: 800;
                font-size: 11px;
                padding: 4px 10px;
                border-radius: 4px;
                border: 1px solid {color}50;
            """)

            self.lbl_nest_parts.setText(f"Parts: {len(placements)} Placed")

            sheet_area_m2 = (w * h) / 1e6
            scrap_m2 = sheet_area_m2 * (1.0 - (util / 100.0))
            self.lbl_nest_scrap.setText(f"Scrap: {scrap_m2:.2f} m²")

            self._highlight_sheet_tab(index)

            self.viewer_nesting.display_nesting_sheet(
                sheet_width=w,
                sheet_height=h,
                placements=placements,
                sheet_idx=sheet.get("sheet_index", index + 1),
                total_sheets=len(sheets),
                utilization=util,
                remnant=sheet.get("remnant")
            )

    def export_current_pattern(self, fmt: str):
        part = self.parts_panel.get_selected_part()
        if not part or not part.get("flat_pattern"):
            QMessageBox.warning(self, "Export", "No flat pattern available to export. Unfold a part first.")
            return

        fp = part["flat_pattern"]
        default_name = f"{part['name']}_flat.{fmt}"
        filepath, _ = QFileDialog.getSaveFileName(
            self,
            f"Save {fmt.upper()} File",
            default_name,
            f"{fmt.upper()} Files (*.{fmt})"
        )
        if not filepath:
            return

        try:
            from shapely.geometry import Polygon, MultiPolygon
            if fp.get("boundary_polygons") and len(fp["boundary_polygons"]) > 1:
                poly = MultiPolygon([Polygon(p) for p in fp["boundary_polygons"] if len(p) >= 3])
            else:
                poly = Polygon(fp.get("boundary_polygon", []))

            holes = [Polygon(h) for h in fp.get("holes", []) if len(h) >= 3]

            bend_objs = []
            for b in fp.get("bend_lines", []):
                p1 = b.get("p1") or b.get("start") or (0, 0)
                p2 = b.get("p2") or b.get("end") or (0, 0)
                bend_objs.append(BendLine(
                    start_point=(float(p1[0]), float(p1[1])),
                    end_point=(float(p2[0]), float(p2[1])),
                    angle_deg=float(b.get("angle", 90.0)),
                    direction=str(b.get("direction", "UP")).upper(),
                    radius=float(b.get("radius", 2.0))
                ))

            pkg = ExportPackage(
                outer_polygon=poly,
                holes=holes,
                bend_lines=bend_objs,
                part_id=part["name"],
                thickness=part.get("thickness", 2.0),
                k_factor=fp.get("k_factor", 0.33)
            )
            if fmt == "dxf":
                b_cfg = self.inspector_panel.get_bend_style_config()
                b_style = "tick" if "tick" in b_cfg.get("style", "").lower() else "full"
                t_strat = b_cfg.get("strategy", "boundary")
                t_len = float(b_cfg.get("tick_length", 5.0))
                b_off = float(b_cfg.get("boundary_offset", 2.0))
                exclude_bends = not b_cfg.get("include_bend_lines", True)

                kin_res = fp.get("kinematic_result")
                if kin_res:
                    from backend.export.solid_edge_dxf import SolidEdgeDxfWriter
                    show_ann = b_cfg.get("show_annotations", False)
                    SolidEdgeDxfWriter.export(
                        result=kin_res,
                        output_dxf_path=filepath,
                        include_bend_lines=not exclude_bends,
                        bend_line_style=b_style,
                        tick_length=t_len,
                        show_annotations=show_ann
                    )
                else:
                    DxfExporter.export_package(
                        pkg,
                        filepath,
                        bend_line_style=b_style,
                        tick_strategy=t_strat,
                        tick_length=t_len,
                        boundary_offset=b_off,
                        exclude_bend_lines=exclude_bends
                    )
            else:
                SvgExporter.export_package(pkg, filepath)
            self.set_status(f"Exported {os.path.basename(filepath)} successfully.", 100)
            QMessageBox.information(self, "Export Success", f"File saved to:\n{filepath}")
        except Exception as e:
            QMessageBox.critical(self, "Export Error", f"Failed to export:\n{e}")

    def export_current_nested_sheet_dxf(self):
        """Exports the currently displayed nested sheet to DXF."""
        if not self._nesting_results or not self._nesting_results.get("sheets"):
            QMessageBox.warning(self, "Export Nesting", "No nesting results available to export.")
            return

        curr_idx = max(0, self.combo_sheets.currentIndex())
        sheets = self._nesting_results.get("sheets", [])
        if curr_idx >= len(sheets):
            return

        sheet = sheets[curr_idx]
        default_name = f"nested_sheet_{sheet.get('sheet_index', curr_idx + 1)}.dxf"
        filepath, _ = QFileDialog.getSaveFileName(
            self, "Save Nested Sheet DXF", default_name, "AutoCAD DXF (*.dxf)"
        )
        if not filepath:
            return

        try:
            DxfExporter.export_nested_sheet(sheet, filepath)
            self.set_status(f"Exported {os.path.basename(filepath)} successfully.", 100)
            QMessageBox.information(self, "Export Success", f"Sheet exported to:\n{filepath}")
        except Exception as e:
            QMessageBox.critical(self, "Export Error", f"Failed to export nested sheet:\n{e}")

    def export_all_nested_sheets_dxf(self):
        """Exports all sheets in the nesting result, partitioned into material subfolders."""
        if not self._nesting_results or not self._nesting_results.get("sheets"):
            QMessageBox.warning(self, "Export Nesting", "No nesting results available to export.")
            return

        folder = QFileDialog.getExistingDirectory(self, "Select Output Directory for All Sheets")
        if not folder:
            return

        sheets = self._nesting_results.get("sheets", [])
        batches = self._nesting_results.get("batches", [])
        success = 0
        try:
            if batches and len(batches) > 1:
                for b in batches:
                    b_id = b.get("batch_id") or f"{b.get('material', 'Sheet').replace(' ', '_')}_{b.get('thickness', 0):.1f}mm"
                    subfolder = os.path.join(folder, b_id)
                    os.makedirs(subfolder, exist_ok=True)
                    for s in b.get("sheets", []):
                        s_idx = s.get("sheet_index", 1)
                        filepath = os.path.join(subfolder, f"nested_sheet_{s_idx}.dxf")
                        DxfExporter.export_nested_sheet(s, filepath)
                        success += 1
            else:
                for s in sheets:
                    mat = s.get("material", "").replace(" ", "_")
                    thk = s.get("thickness", 0.0)
                    if mat:
                        subfolder = os.path.join(folder, f"{mat}_{thk:.1f}mm")
                        os.makedirs(subfolder, exist_ok=True)
                    else:
                        subfolder = folder
                    s_idx = s.get("sheet_index", 1)
                    filepath = os.path.join(subfolder, f"nested_sheet_{s_idx}.dxf")
                    DxfExporter.export_nested_sheet(s, filepath)
                    success += 1
            self.set_status(f"Exported {success} nested sheets into material folders at {os.path.basename(folder)}", 100)
            QMessageBox.information(self, "Export Success", f"Successfully saved {success} sheets into material folders at:\n{folder}")
        except Exception as e:
            QMessageBox.critical(self, "Export Error", f"Failed while exporting sheets:\n{e}")

    def _on_export_scope_dialog(self):
        """Displays ExportScopeDialog and executes chosen export operations."""
        if not self._nesting_results or not self._nesting_results.get("sheets"):
            QMessageBox.warning(self, "Export Nesting", "No nesting results available to export. Run nesting first.")
            return

        sheets = self._nesting_results.get("sheets", [])
        batches = self._nesting_results.get("batches", [])
        curr_idx = max(0, self.combo_sheets.currentIndex())
        current_sheet_idx = sheets[curr_idx].get("sheet_index", curr_idx + 1) if curr_idx < len(sheets) else 1

        dlg = ExportScopeDialog(
            current_sheet_idx=current_sheet_idx,
            total_sheets=len(sheets),
            batches=batches,
            parent=self
        )
        if dlg.exec() != QDialog.Accepted:
            return

        if dlg.is_all_sheets():
            # Export all sheets grouped by material
            folder = QFileDialog.getExistingDirectory(self, "Select Output Directory for All Nested Sheets")
            if not folder:
                return

            success = 0
            try:
                if batches and len(batches) > 1:
                    for b in batches:
                        b_id = b.get("batch_id") or f"{b.get('material', 'Sheet').replace(' ', '_')}_{b.get('thickness', 0):.1f}mm"
                        subfolder = os.path.join(folder, b_id)
                        os.makedirs(subfolder, exist_ok=True)
                        for s in b.get("sheets", []):
                            s_idx = s.get("sheet_index", 1)
                            filepath = os.path.join(subfolder, f"nested_sheet_{s_idx}.dxf")
                            DxfExporter.export_nested_sheet(s, filepath)
                            success += 1
                else:
                    for s in sheets:
                        mat = s.get("material", "").replace(" ", "_")
                        thk = s.get("thickness", 0.0)
                        if mat:
                            subfolder = os.path.join(folder, f"{mat}_{thk:.1f}mm")
                            os.makedirs(subfolder, exist_ok=True)
                        else:
                            subfolder = folder
                        s_idx = s.get("sheet_index", 1)
                        filepath = os.path.join(subfolder, f"nested_sheet_{s_idx}.dxf")
                        DxfExporter.export_nested_sheet(s, filepath)
                        success += 1

                if dlg.export_csv():
                    csv_path = os.path.join(folder, "cadanest_batch_cut_list.csv")
                    self._write_cut_list_csv(csv_path)

                self.set_status(f"Successfully exported {success} sheets into material folders at {os.path.basename(folder)}", 100)
                QMessageBox.information(self, "Export Success", f"Successfully exported {success} sheets into material folders at:\n{folder}")
            except Exception as e:
                QMessageBox.critical(self, "Export Error", f"Failed while exporting sheets:\n{e}")
        else:
            # Export current sheet only
            if curr_idx >= len(sheets):
                return
            sheet = sheets[curr_idx]
            s_idx = sheet.get("sheet_index", curr_idx + 1)
            default_name = f"nested_sheet_{s_idx}.dxf"
            filepath, _ = QFileDialog.getSaveFileName(self, "Save Current Sheet DXF", default_name, "AutoCAD DXF (*.dxf)")
            if not filepath:
                return

            try:
                DxfExporter.export_nested_sheet(sheet, filepath)
                if dlg.export_csv():
                    csv_path = os.path.splitext(filepath)[0] + "_cut_list.csv"
                    self._write_cut_list_csv(csv_path)
                self.set_status(f"Exported sheet #{s_idx} to {os.path.basename(filepath)}", 100)
                QMessageBox.information(self, "Export Success", f"Sheet exported to:\n{filepath}")
            except Exception as e:
                QMessageBox.critical(self, "Export Error", f"Failed to export sheet:\n{e}")

    def _write_cut_list_csv(self, filepath: str):
        """Helper to write bill of materials and cut list to CSV."""
        parts = self.parts_panel.get_parts()
        with open(filepath, "w", newline="", encoding="utf-8") as f:
            writer = csv.writer(f)
            writer.writerow([
                "#", "Part Name", "Quantity", "Material", "Thickness (mm)",
                "Dimensions (mm)", "Bends Count", "Status"
            ])
            for i, p in enumerate(parts):
                bounds = p.get("bounds", (0, 0, 0))
                dim_str = f"{bounds[0]:.1f} x {bounds[1]:.1f} x {bounds[2]:.1f}"
                status = "FLATTENED" if p.get("flat_pattern") else ("SHEET METAL" if p.get("bend_count", 0) > 0 else "SOLID")
                writer.writerow([
                    i + 1,
                    p.get("name", f"Part_{i+1}"),
                    p.get("quantity", 1),
                    p.get("material", "Mild Steel"),
                    p.get("thickness", 2.0),
                    dim_str,
                    p.get("bend_count", 0),
                    status
                ])

    def export_cut_list_csv(self):
        """Exports parts list and nesting cut list to CSV."""
        parts = self.parts_panel.get_parts()
        if not parts:
            QMessageBox.warning(self, "Export Cut List", "No parts available.")
            return

        filepath, _ = QFileDialog.getSaveFileName(self, "Save Cut List CSV", "cadanest_cut_list.csv", "CSV Files (*.csv)")
        if not filepath:
            return

        try:
            self._write_cut_list_csv(filepath)
            self.set_status(f"Saved cut list CSV: {os.path.basename(filepath)}", 100)
            QMessageBox.information(self, "Export Success", f"Cut list saved to:\n{filepath}")
        except Exception as e:
            QMessageBox.critical(self, "Export Error", f"Failed to export CSV:\n{e}")

    def _on_worker_error(self, err: str):
        QApplication.restoreOverrideCursor()
        self.set_status(f"Operation failed: {err}")
        QMessageBox.critical(self, "Error", f"Processing error:\n{err}")

    def closeEvent(self, event):
        """Safely stops background workers before window shutdown."""
        if self._active_worker and self._active_worker.isRunning():
            if isinstance(self._active_worker, ContinuousNestingWorker):
                self._active_worker.stop()
            self._active_worker.wait(1000)
        super().closeEvent(event)
