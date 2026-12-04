"""
CADANEST 3D Viewport
Native OpenCASCADE OpenGL Viewport for PySide6 / Qt6.
Replaces WebGL / Three.js with full native hardware-accelerated B-Rep rendering.
"""

import math
from PySide6.QtCore import Qt, QPoint, QPointF, Signal, QTimer
from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QToolButton, QButtonGroup,
    QFrame, QLabel, QPushButton, QSlider
)
from PySide6.QtGui import QIcon, QPixmap, QPainter, QColor, QPen, QBrush, QPolygonF

# Ensure pyside6 backend is loaded before importing qtViewer3d
try:
    from OCC.Display.backend import load_backend
    load_backend("pyside6")
    from OCC.Display.qtDisplay import qtViewer3d
    from OCC.Core.AIS import AIS_Shape, AIS_ColoredShape
    from OCC.Core.Quantity import Quantity_Color, Quantity_TOC_RGB, Quantity_TOC_sRGB
    from OCC.Core.Graphic3d import Graphic3d_NOM_SHINY_PLASTIC, Graphic3d_NOM_STEEL, Graphic3d_NOM_ALUMINIUM, Graphic3d_MaterialAspect
    from OCC.Core.Aspect import Aspect_TOTP_LEFT_LOWER
    from OCC.Core.V3d import (
        V3d_Xpos, V3d_Ypos, V3d_Zpos,
        V3d_Xneg, V3d_Yneg, V3d_Zneg,
        V3d_XposYposZpos
    )
    from OCC.Core.Bnd import Bnd_Box
    try:
        from OCC.Core.BRepBndLib import brepbndlib
        def add_bbox(s, b):
            brepbndlib.Add(s, b)
    except Exception:
        from OCC.Core.BRepBndLib import brepbndlib_Add
        def add_bbox(s, b):
            brepbndlib_Add(s, b)
    from OCC.Core.gp import gp_Trsf, gp_Vec
    from OCC.Core.TopLoc import TopLoc_Location
    from OCC.Core.BRepBuilderAPI import BRepBuilderAPI_Transform
    try:
        from OCC.Core.GProp import GProp_GProps
        try:
            from OCC.Core.BRepGProp import brepgprop
            def calc_volume(s):
                gp = GProp_GProps()
                brepgprop.VolumeProperties(s, gp)
                return gp.Mass()
        except Exception:
            from OCC.Core.BRepGProp import brepgprop_VolumeProperties
            def calc_volume(s):
                gp = GProp_GProps()
                brepgprop_VolumeProperties(s, gp)
                return gp.Mass()
    except Exception:
        def calc_volume(s):
            return 0.0
    OCC_AVAILABLE = True
except Exception as e:
    print(f"[CADViewer3D] Warning: OpenCASCADE display modules not available: {e}")
    qtViewer3d = QWidget
    OCC_AVAILABLE = False


def make_cad_icon(kind: str) -> QIcon:
    """Generates crisp 20x20 vector CAD icons directly for the viewport toolbar."""
    pix = QPixmap(20, 20)
    pix.fill(Qt.transparent)
    p = QPainter(pix)
    p.setRenderHint(QPainter.Antialiasing)

    base_pen = QPen(QColor("#94A3B8"), 1.2)
    accent_pen = QPen(QColor("#38BDF8"), 1.4)
    accent_brush = QBrush(QColor("#0284C7"))
    dark_brush = QBrush(QColor(51, 65, 85))

    if kind == "fit_all":
        p.setPen(accent_pen)
        # Top-left bracket
        p.drawLine(3, 7, 3, 3)
        p.drawLine(3, 3, 7, 3)
        # Top-right bracket
        p.drawLine(17, 7, 17, 3)
        p.drawLine(17, 3, 13, 3)
        # Bottom-left bracket
        p.drawLine(3, 13, 3, 17)
        p.drawLine(3, 17, 7, 17)
        # Bottom-right bracket
        p.drawLine(17, 13, 17, 17)
        p.drawLine(17, 17, 13, 17)
        # Center square
        p.setBrush(QBrush(QColor("#38BDF8")))
        p.drawRect(8, 8, 4, 4)

    elif kind == "iso":
        p.setPen(base_pen)
        top = QPolygonF([QPointF(10, 3), QPointF(17, 7), QPointF(10, 11), QPointF(3, 7)])
        p.setBrush(QBrush(QColor(100, 116, 139)))
        p.drawPolygon(top)
        left = QPolygonF([QPointF(3, 7), QPointF(10, 11), QPointF(10, 17), QPointF(3, 13)])
        p.setBrush(QBrush(QColor(71, 85, 105)))
        p.drawPolygon(left)
        right = QPolygonF([QPointF(10, 11), QPointF(17, 7), QPointF(17, 13), QPointF(10, 17)])
        p.setBrush(QBrush(QColor(51, 65, 85)))
        p.drawPolygon(right)

    elif kind == "top":
        p.setPen(accent_pen)
        top = QPolygonF([QPointF(10, 3), QPointF(17, 7), QPointF(10, 11), QPointF(3, 7)])
        p.setBrush(accent_brush)
        p.drawPolygon(top)
        p.setPen(base_pen)
        left = QPolygonF([QPointF(3, 7), QPointF(10, 11), QPointF(10, 17), QPointF(3, 13)])
        p.setBrush(dark_brush)
        p.drawPolygon(left)
        right = QPolygonF([QPointF(10, 11), QPointF(17, 7), QPointF(17, 13), QPointF(10, 17)])
        p.drawPolygon(right)

    elif kind == "front":
        p.setPen(base_pen)
        top = QPolygonF([QPointF(10, 3), QPointF(17, 7), QPointF(10, 11), QPointF(3, 7)])
        p.setBrush(dark_brush)
        p.drawPolygon(top)
        right = QPolygonF([QPointF(10, 11), QPointF(17, 7), QPointF(17, 13), QPointF(10, 17)])
        p.drawPolygon(right)
        p.setPen(accent_pen)
        left = QPolygonF([QPointF(3, 7), QPointF(10, 11), QPointF(10, 17), QPointF(3, 13)])
        p.setBrush(accent_brush)
        p.drawPolygon(left)

    elif kind == "right":
        p.setPen(base_pen)
        top = QPolygonF([QPointF(10, 3), QPointF(17, 7), QPointF(10, 11), QPointF(3, 7)])
        p.setBrush(dark_brush)
        p.drawPolygon(top)
        left = QPolygonF([QPointF(3, 7), QPointF(10, 11), QPointF(10, 17), QPointF(3, 13)])
        p.drawPolygon(left)
        p.setPen(accent_pen)
        right = QPolygonF([QPointF(10, 11), QPointF(17, 7), QPointF(17, 13), QPointF(10, 17)])
        p.setBrush(accent_brush)
        p.drawPolygon(right)

    elif kind == "shaded_edges":
        p.setPen(QPen(QColor("#38BDF8"), 1.3))
        p.setBrush(QBrush(QColor(56, 189, 248, 140)))
        p.drawRoundedRect(3, 3, 14, 14, 2, 2)
        p.setPen(QPen(QColor("#FFFFFF"), 1.0))
        p.drawLine(3, 3, 17, 17)

    elif kind == "shaded":
        p.setPen(Qt.NoPen)
        p.setBrush(QBrush(QColor("#38BDF8")))
        p.drawRoundedRect(3, 3, 14, 14, 3, 3)

    elif kind == "wireframe":
        p.setPen(QPen(QColor("#38BDF8"), 1.2))
        p.setBrush(Qt.NoBrush)
        p.drawRect(3, 3, 14, 14)
        p.setPen(QPen(QColor("#64748B"), 1.0, Qt.DotLine))
        p.drawLine(3, 3, 17, 17)
        p.drawLine(3, 17, 17, 3)

    elif kind == "transparent":
        p.setPen(QPen(QColor("#38BDF8"), 1.2))
        p.setBrush(QBrush(QColor(56, 189, 248, 70)))
        p.drawRect(2, 5, 11, 11)
        p.setPen(QPen(QColor("#94A3B8"), 1.2))
        p.setBrush(QBrush(QColor(148, 163, 184, 70)))
        p.drawRect(7, 2, 11, 11)

    elif kind == "grid":
        p.setPen(accent_pen)
        p.drawLine(3, 10, 17, 10)
        p.drawLine(10, 3, 10, 17)
        p.setPen(base_pen)
        p.drawLine(3, 6, 17, 6)
        p.drawLine(3, 14, 17, 14)
        p.drawLine(6, 3, 6, 17)
        p.drawLine(14, 3, 14, 17)

    p.end()
    return QIcon(pix)


class PartHoverOverlay(QFrame):
    """
    Floating HUD glassmorphism card displaying detailed technical info
    when hovering over a CAD part in the 3D viewport.
    """
    clicked = Signal(object)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("part_hover_overlay")
        self.setCursor(Qt.PointingHandCursor)
        self._current_part = None
        self.setStyleSheet("""
            QFrame#part_hover_overlay {
                background-color: rgba(15, 23, 42, 0.95);
                border: 1px solid #0284C7;
                border-radius: 6px;
            }
            QLabel {
                background: transparent;
                border: none;
            }
        """)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(10, 8, 10, 8)
        layout.setSpacing(4)

        # Header: Name + Type Badge
        header_layout = QHBoxLayout()
        header_layout.setSpacing(6)

        self.lbl_name = QLabel("Part Name")
        self.lbl_name.setStyleSheet("color: #F8FAFC; font-weight: 700; font-size: 12px;")
        header_layout.addWidget(self.lbl_name, 1)

        self.lbl_type = QLabel("PSM")
        self.lbl_type.setStyleSheet("""
            color: #38BDF8;
            background: #0C4A6E;
            font-size: 10px;
            font-weight: 700;
            padding: 1px 5px;
            border-radius: 3px;
            border: 1px solid #0284C7;
        """)
        header_layout.addWidget(self.lbl_type, 0)
        layout.addLayout(header_layout)

        # Material line
        self.lbl_material = QLabel("Material: Mild Steel")
        self.lbl_material.setStyleSheet("color: #CBD5E1; font-size: 11px;")
        layout.addWidget(self.lbl_material)

        # Specs row: Thickness + Bends
        specs_layout = QHBoxLayout()
        specs_layout.setSpacing(8)

        self.lbl_thickness = QLabel("Thickness: 2.00 mm")
        self.lbl_thickness.setStyleSheet("color: #34D399; font-weight: 600; font-size: 11px;")
        specs_layout.addWidget(self.lbl_thickness)

        self.lbl_bends = QLabel("⚡ 4 Bends")
        self.lbl_bends.setStyleSheet("color: #FBBF24; font-weight: 600; font-size: 11px;")
        specs_layout.addWidget(self.lbl_bends)

        specs_layout.addStretch(1)
        layout.addLayout(specs_layout)

        # Dimensions row
        self.lbl_dimensions = QLabel("Bounds: 240.0 × 110.5 × 18.0 mm")
        self.lbl_dimensions.setStyleSheet("color: #94A3B8; font-size: 10px; font-family: monospace;")
        layout.addWidget(self.lbl_dimensions)

        # Action hint
        lbl_hint = QLabel("👆 Click to open part")
        lbl_hint.setStyleSheet("color: #38BDF8; font-size: 10px; font-style: italic; margin-top: 2px;")
        layout.addWidget(lbl_hint)

        self.hide()

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton and self._current_part:
            self.clicked.emit(self._current_part)
            event.accept()
            return
        super().mousePressEvent(event)

    def leaveEvent(self, event):
        super().leaveEvent(event)
        self.hide()

    def update_part_info(self, part_data: dict):
        self._current_part = part_data
        name = part_data.get("name", "Unknown Part")
        if "/" in name or "\\" in name:
            import os
            name = os.path.basename(name)
        self.lbl_name.setText(name)

        is_sm = part_data.get("is_sheet_metal", True)
        is_asm = part_data.get("is_assembly") or part_data.get("part_type") == "ASM"
        if is_asm:
            self.lbl_type.setText("ASM")
            self.lbl_type.setStyleSheet("color: #A855F7; background: #3B0764; font-size: 10px; font-weight: 700; padding: 1px 5px; border-radius: 3px; border: 1px solid #9333EA;")
        elif is_sm:
            self.lbl_type.setText("PSM")
            self.lbl_type.setStyleSheet("color: #38BDF8; background: #0C4A6E; font-size: 10px; font-weight: 700; padding: 1px 5px; border-radius: 3px; border: 1px solid #0284C7;")
        else:
            self.lbl_type.setText("PAR")
            self.lbl_type.setStyleSheet("color: #CBD5E1; background: #334155; font-size: 10px; font-weight: 700; padding: 1px 5px; border-radius: 3px; border: 1px solid #64748B;")

        mat = part_data.get("material", "Mild Steel")
        self.lbl_material.setText(f"Material: {mat}")

        thk = float(part_data.get("thickness", 0.0) or 0.0)
        if thk > 0:
            self.lbl_thickness.setText(f"Thickness: {thk:.2f} mm")
            self.lbl_thickness.show()
        else:
            self.lbl_thickness.hide()

        bends = int(part_data.get("bend_count", 0) or 0)
        if bends > 0:
            self.lbl_bends.setText(f"⚡ {bends} Bends")
            self.lbl_bends.show()
        elif is_sm and not is_asm:
            self.lbl_bends.setText("Flat (0 Bends)")
            self.lbl_bends.show()
        else:
            self.lbl_bends.hide()

        bounds = part_data.get("bounds")
        if bounds and len(bounds) == 3:
            dx, dy, dz = bounds
            self.lbl_dimensions.setText(f"Size: {dx:.1f} × {dy:.1f} × {dz:.1f} mm")
            self.lbl_dimensions.show()
        else:
            self.lbl_dimensions.hide()

        self.adjustSize()


if OCC_AVAILABLE:
    class CustomViewer3d(qtViewer3d):
        """
        Subclasses qtViewer3d to provide CAD-standard cursor-centered zoom,
        high-DPI coordinate scaling, hover tooltips, and smooth camera controls.
        """

        def __init__(self, parent=None):
            super().__init__(parent)
            self.setAttribute(Qt.WA_PaintOnScreen, True)
            self.setAttribute(Qt.WA_NoSystemBackground, True)
            self.setAttribute(Qt.WA_OpaquePaintEvent, True)
            self.setAutoFillBackground(False)
            self.setStyleSheet("background: transparent; border: none;")
            self.setMouseTracking(True)
            self._press_pos = None

        def paintEngine(self):
            return None

        def nativeEvent(self, eventType, message):
            if eventType == b"windows_generic_MSG":
                try:
                    import ctypes
                    from ctypes import wintypes
                    msg = ctypes.cast(message, ctypes.POINTER(wintypes.MSG)).contents
                    if msg.message == 0x0014:  # WM_ERASEBKGND: suppress background erase flash
                        return True, 1
                except Exception:
                    pass
            return super().nativeEvent(eventType, message)

        def resizeEvent(self, event):
            super().resizeEvent(event)
            if hasattr(self, "_display") and self._display and hasattr(self._display, "View"):
                try:
                    self._display.View.MustBeResized()
                    self._display.View.Update()
                except Exception:
                    pass

        def paintEvent(self, event):
            if not getattr(self, "_inited", False):
                try:
                    self.InitDriver()
                except Exception:
                    pass
            if hasattr(self, "_display") and self._display:
                if hasattr(self._display, "View"):
                    try:
                        self._display.View.Redraw()
                    except Exception:
                        pass
                elif hasattr(self._display, "Context"):
                    try:
                        self._display.Context.UpdateCurrentViewer()
                    except Exception:
                        pass

        def _device_px(self, pos):
            ratio = self.devicePixelRatioF() if hasattr(self, 'devicePixelRatioF') else 1.0
            return int(pos.x() * ratio), int(pos.y() * ratio)

        def wheelEvent(self, event):
            # Qt6 uses event.position() returning QPointF
            x, y = self._device_px(event.position())
            view = self._display.View
            view.StartZoomAtPoint(x, y)

            delta = event.angleDelta().y() / 120.0
            x1 = int(x + self.width() * delta / 8)
            y1 = int(y + self.height() * delta / 8)
            view.ZoomAtPoint(x, y, x1, y1)
            self._display.Repaint()
            event.accept()

        def mousePressEvent(self, event):
            self._press_pos = event.position()
            p = self.parent()
            if hasattr(p, "hide_hover"):
                p.hide_hover()
            super().mousePressEvent(event)

        def mouseMoveEvent(self, event):
            p = self.parent()
            # If buttons are held, user is dragging / rotating / panning -> hide hover tooltip
            if event.buttons() != Qt.NoButton:
                if hasattr(p, "hide_hover"):
                    p.hide_hover()
                # Base camera movement
                try:
                    super().mouseMoveEvent(event)
                    if OCC_AVAILABLE and hasattr(self, "_display") and self._display:
                        try:
                            vx, vy, vz = self._display.View.Proj()
                            if hasattr(p, "check_camera_orientation"):
                                p.check_camera_orientation(vx, vy, vz)
                        except Exception:
                            pass
                except Exception:
                    pass
            else:
                # Free hover without button press: trigger DPI-scaled CAD raycasting
                if hasattr(p, "handle_mouse_hover"):
                    pt = event.pos()
                    p.handle_mouse_hover(pt.x(), pt.y())

        def mouseReleaseEvent(self, event):
            dist = 999.0
            if self._press_pos is not None:
                diff = event.position() - self._press_pos
                dist = (diff.x()**2 + diff.y()**2)**0.5
            is_click = (dist < 6.0) and (event.button() == Qt.LeftButton)

            if is_click:
                p = self.parent()
                if hasattr(p, "handle_mouse_click"):
                    pt = event.pos()
                    p.handle_mouse_click(pt.x(), pt.y())
            else:
                super().mouseReleaseEvent(event)

        def leaveEvent(self, event):
            super().leaveEvent(event)
            p = self.parent()
            if hasattr(p, "hover_overlay") and p.hover_overlay.isVisible():
                from PySide6.QtGui import QCursor
                from PySide6.QtCore import QRect
                global_pos = QCursor.pos()
                overlay_geo = p.hover_overlay.rect()
                overlay_global = QRect(p.hover_overlay.mapToGlobal(overlay_geo.topLeft()), p.hover_overlay.size())
                if overlay_global.contains(global_pos):
                    return
            if hasattr(p, "hide_hover"):
                p.hide_hover()


class CADViewer3D(QWidget):
    """
    Main 3D CAD Viewport widget with camera ribbon, render modes, and shape manager.
    """

    view_mode_changed = Signal(str)  # 'selected', 'assembled', 'grid'
    import_requested = Signal()
    part_clicked = Signal(object)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._ais_shapes = []
        self._solid_shapes = []
        self._registered_parts = []  # list of (ais_shape, part_data_dict, part_orig_idx)
        self._grid_ais = None
        self._grid_visible = True
        self._user_wants_grid = True
        self._auto_bottom_hidden = False
        self._transparent_active = False
        self._assembled_cache = None

        self._init_ui()

    def invalidate_assembly_cache(self):
        """Clears cached assembly compound AIS shapes."""
        self._assembled_cache = None

    def _init_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        # Toolbar overlay for view presets
        self.toolbar = QWidget(self)
        self.toolbar.setObjectName("cad_toolbar")
        self.toolbar.setStyleSheet("""
            QWidget#cad_toolbar {
                background-color: #0F172A;
                border: 1px solid rgba(56, 189, 248, 0.4);
                border-radius: 7px;
            }
            QToolButton {
                color: #CBD5E1;
                background: transparent;
                border: 1px solid transparent;
                padding: 4px 6px;
                font-weight: 600;
                font-size: 11px;
                border-radius: 4px;
            }
            QToolButton:hover {
                background-color: #1E293B;
                color: #38BDF8;
                border: 1px solid #475569;
            }
            QToolButton:checked {
                background-color: #0369A1;
                color: #FFFFFF;
                border: 1px solid #38BDF8;
            }
        """)
        tb_layout = QHBoxLayout(self.toolbar)
        tb_layout.setContentsMargins(4, 2, 4, 2)
        tb_layout.setSpacing(3)

        # 1. Preset view buttons with vector CAD icons (SolidWorks Heads-Up View style)
        btn_fit = QToolButton()
        btn_fit.setIcon(make_cad_icon("fit_all"))
        btn_fit.setToolTip("Zoom Extents / Fit All (F)")
        btn_fit.clicked.connect(self.fit_all)
        tb_layout.addWidget(btn_fit)

        btn_iso = QToolButton()
        btn_iso.setIcon(make_cad_icon("iso"))
        btn_iso.setToolTip("Isometric 3D View")
        btn_iso.clicked.connect(self.view_isometric)
        tb_layout.addWidget(btn_iso)

        btn_top = QToolButton()
        btn_top.setIcon(make_cad_icon("top"))
        btn_top.setToolTip("Top View (+Z)")
        btn_top.clicked.connect(self.view_top)
        tb_layout.addWidget(btn_top)

        btn_front = QToolButton()
        btn_front.setIcon(make_cad_icon("front"))
        btn_front.setToolTip("Front View (-Y)")
        btn_front.clicked.connect(self.view_front)
        tb_layout.addWidget(btn_front)

        btn_right = QToolButton()
        btn_right.setIcon(make_cad_icon("right"))
        btn_right.setToolTip("Right View (+X)")
        btn_right.clicked.connect(self.view_right)
        tb_layout.addWidget(btn_right)

        # Separator
        line = QFrame()
        line.setFrameShape(QFrame.VLine)
        line.setStyleSheet("color: #334155;")
        tb_layout.addWidget(line)

        # 1b. 3D View Modes: Part, Assembled, Separator (Grid)
        self.btn_view_part = QToolButton()
        self.btn_view_part.setText("Part")
        self.btn_view_part.setCheckable(True)
        self.btn_view_part.setChecked(True)
        self.btn_view_part.setToolTip("Show selected part only")
        self.btn_view_part.clicked.connect(lambda: self.view_mode_changed.emit("selected"))
        tb_layout.addWidget(self.btn_view_part)

        self.btn_view_assembled = QToolButton()
        self.btn_view_assembled.setText("Assembled")
        self.btn_view_assembled.setCheckable(True)
        self.btn_view_assembled.setToolTip("Show full assembled CAD structure")
        self.btn_view_assembled.clicked.connect(lambda: self.view_mode_changed.emit("assembled"))
        tb_layout.addWidget(self.btn_view_assembled)

        self.btn_view_separator = QToolButton()
        self.btn_view_separator.setText("Separated")
        self.btn_view_separator.setCheckable(True)
        self.btn_view_separator.setToolTip("Separated: Position all parts on the same plane in a dynamic 2D grid")
        self.btn_view_separator.clicked.connect(lambda: self.view_mode_changed.emit("grid"))
        tb_layout.addWidget(self.btn_view_separator)

        view_mode_grp = QButtonGroup(self)
        view_mode_grp.addButton(self.btn_view_part)
        view_mode_grp.addButton(self.btn_view_assembled)
        view_mode_grp.addButton(self.btn_view_separator)

        # Separator
        line2 = QFrame()
        line2.setFrameShape(QFrame.VLine)
        line2.setStyleSheet("color: #334155;")
        tb_layout.addWidget(line2)

        # 2. Render Modes: Shaded with Edges, Pure Shaded, Wireframe
        self.btn_shaded_edges = QToolButton()
        self.btn_shaded_edges.setIcon(make_cad_icon("shaded_edges"))
        self.btn_shaded_edges.setText("Edges")
        self.btn_shaded_edges.setToolTip("CAD Standard: Shaded with Sharp Feature Edges")
        self.btn_shaded_edges.setCheckable(True)
        self.btn_shaded_edges.setChecked(True)
        self.btn_shaded_edges.clicked.connect(self.set_mode_shaded_edges)
        tb_layout.addWidget(self.btn_shaded_edges)

        self.btn_shaded = QToolButton()
        self.btn_shaded.setIcon(make_cad_icon("shaded"))
        self.btn_shaded.setText("Shaded")
        self.btn_shaded.setToolTip("Smooth Shaded Surfaces")
        self.btn_shaded.setCheckable(True)
        self.btn_shaded.clicked.connect(self.set_mode_shaded)
        tb_layout.addWidget(self.btn_shaded)

        self.btn_wireframe = QToolButton()
        self.btn_wireframe.setIcon(make_cad_icon("wireframe"))
        self.btn_wireframe.setText("Wire")
        self.btn_wireframe.setToolTip("Wireframe Curves")
        self.btn_wireframe.setCheckable(True)
        self.btn_wireframe.clicked.connect(self.set_mode_wireframe)
        tb_layout.addWidget(self.btn_wireframe)

        mode_group = QButtonGroup(self)
        mode_group.addButton(self.btn_shaded_edges)
        mode_group.addButton(self.btn_shaded)
        mode_group.addButton(self.btn_wireframe)

        self.btn_ghost = QToolButton()
        self.btn_ghost.setIcon(make_cad_icon("transparent"))
        self.btn_ghost.setText("X-Ray")
        self.btn_ghost.setToolTip("Toggle Semi-Transparent X-Ray Inspection")
        self.btn_ghost.setCheckable(True)
        self.btn_ghost.toggled.connect(self.toggle_transparency)
        tb_layout.addWidget(self.btn_ghost)

        self.btn_toggle_grid = QToolButton()
        self.btn_toggle_grid.setIcon(make_cad_icon("grid"))
        self.btn_toggle_grid.setText("Grid")
        self.btn_toggle_grid.setToolTip("Toggle Ground Reference Grid")
        self.btn_toggle_grid.setCheckable(True)
        self.btn_toggle_grid.setChecked(True)
        self.btn_toggle_grid.toggled.connect(self._on_user_grid_toggled)
        tb_layout.addWidget(self.btn_toggle_grid)

        # Toolbar is a floating overlay widget over 3D canvas (SolidWorks Heads-Up style)
        self.toolbar.adjustSize()

        # 3D Canvas
        if OCC_AVAILABLE:
            self.canvas = CustomViewer3d(self)
            layout.addWidget(self.canvas, 1)
            try:
                self.canvas.InitDriver()
                self.display = self.canvas._display
                self.display.SetModeShaded()

                # Elegant CAD workstation gradient (Deep midnight blue/slate to charcoal)
                self.display.set_bg_gradient_color([26, 32, 48], [10, 12, 18])
                self.display.View.SetLightOn()

                # Display 3D XYZ Triad in bottom left corner
                try:
                    self.display.display_triedron(
                        position=Aspect_TOTP_LEFT_LOWER,
                        scale=0.08
                    )
                except Exception:
                    try:
                        self.display.View.TriedronDisplay(
                            Aspect_TOTP_LEFT_LOWER,
                            Quantity_Color(1, 1, 1, Quantity_TOC_RGB),
                            0.08
                        )
                    except Exception:
                        pass

                # Build default ground grid so viewport never looks empty
                self._build_ground_grid(center_x=0.0, center_y=0.0, size_x=800.0, size_y=800.0, step=80.0, z_level=0.0)
            except Exception as e:
                print(f"[CADViewer3D] InitDriver note: {e}")
                self.display = None
        else:
            self.canvas = QWidget(self)
            layout.addWidget(self.canvas, 1)
            self.display = None

        # Empty State Overlay Card
        self.empty_overlay = QWidget(self)
        self.empty_overlay.setStyleSheet("""
            QWidget {
                background: #0E121C;
                border: 1px solid #1E293B;
                border-radius: 8px;
            }
            QLabel {
                background: transparent;
                border: none;
            }
            QPushButton {
                background-color: #0284C7;
                color: #FFFFFF;
                font-weight: 700;
                font-size: 11px;
                padding: 6px 14px;
                border-radius: 4px;
                border: 1px solid #38BDF8;
            }
            QPushButton:hover {
                background-color: #0369A1;
            }
        """)
        eo_layout = QVBoxLayout(self.empty_overlay)
        eo_layout.setContentsMargins(20, 18, 20, 18)
        eo_layout.setSpacing(10)
        eo_layout.setAlignment(Qt.AlignCenter)

        lbl_eo_icon = QLabel("📦")
        lbl_eo_icon.setAlignment(Qt.AlignCenter)
        lbl_eo_icon.setStyleSheet("font-size: 32px;")
        eo_layout.addWidget(lbl_eo_icon)

        lbl_eo_title = QLabel("3D B-Rep Viewport Ready")
        lbl_eo_title.setAlignment(Qt.AlignCenter)
        lbl_eo_title.setStyleSheet("color: #F8FAFC; font-weight: 700; font-size: 14px;")
        eo_layout.addWidget(lbl_eo_title)

        lbl_eo_desc = QLabel("Import a STEP, PSM, or Solid Edge model to view,\nrotate, and inspect accurate 3D geometry.")
        lbl_eo_desc.setAlignment(Qt.AlignCenter)
        lbl_eo_desc.setStyleSheet("color: #94A3B8; font-size: 11px; line-height: 1.4;")
        eo_layout.addWidget(lbl_eo_desc)

        btn_eo_import = QPushButton("+ Import CAD Model (Ctrl+O)")
        btn_eo_import.clicked.connect(self.import_requested.emit)
        eo_layout.addWidget(btn_eo_import, 0, Qt.AlignHCenter)

        self.empty_overlay.setFixedSize(360, 180)
        self.empty_overlay.show()

        # Hover HUD tooltip overlay for part inspection
        self.hover_overlay = PartHoverOverlay(self)
        self.hover_overlay.clicked.connect(self._on_overlay_clicked)
        self.hover_overlay.hide()

    def _on_overlay_clicked(self, part):
        self.hide_hover()
        self.part_clicked.emit(part)

    def handle_mouse_hover(self, x: int, y: int):
        """Displays sleek HUD info badge ONLY when cursor is directly over a CAD part."""
        if not OCC_AVAILABLE or not self.display or not self._registered_parts:
            self.hide_hover()
            return

        ctx = self.display.Context
        ratio = self.canvas.devicePixelRatioF() if hasattr(self.canvas, 'devicePixelRatioF') else 1.0

        # Convert logical cursor pos to exact native device pixels for OpenCASCADE View
        dev_x = int(round(x * ratio))
        dev_y = int(round(y * ratio))
        ctx.MoveTo(dev_x, dev_y, self.display.View, True)

        if ctx.HasDetected():
            det = ctx.DetectedInteractive()
            for ais, part, idx in self._registered_parts:
                if det == ais:
                    self.hover_overlay.update_part_info(part)
                    # Position overlay relative to CADViewer3D container (using logical Qt pixels)
                    canvas_pos = self.canvas.mapToParent(QPoint(x, y)) if hasattr(self, "canvas") else QPoint(x, y)
                    ox = canvas_pos.x() + 18
                    oy = canvas_pos.y() + 18
                    if ox + self.hover_overlay.width() > self.width() - 10:
                        ox = canvas_pos.x() - self.hover_overlay.width() - 12
                    if oy + self.hover_overlay.height() > self.height() - 10:
                        oy = canvas_pos.y() - self.hover_overlay.height() - 12
                    self.hover_overlay.move(max(10, ox), max(10, oy))
                    self.hover_overlay.show()
                    self.hover_overlay.raise_()
                    if hasattr(self, "canvas"):
                        try:
                            QWidget.setCursor(self.canvas, Qt.PointingHandCursor)
                        except Exception:
                            pass
                    return

        # Cursor is over empty space -> hide HUD badge immediately
        self.hide_hover()

    def handle_mouse_click(self, x: int, y: int):
        """Emits part_clicked when user clicks on a part in 3D viewport."""
        if not OCC_AVAILABLE or not self.display or not self._registered_parts:
            return

        ctx = self.display.Context
        ratio = self.canvas.devicePixelRatioF() if hasattr(self.canvas, 'devicePixelRatioF') else 1.0

        dev_x = int(round(x * ratio))
        dev_y = int(round(y * ratio))
        ctx.MoveTo(dev_x, dev_y, self.display.View, True)

        if ctx.HasDetected():
            det = ctx.DetectedInteractive()
            for ais, part, idx in self._registered_parts:
                if det == ais:
                    if part is not None:
                        self.hide_hover()
                        self.part_clicked.emit(part)
                    return

    def hide_hover(self):
        """Hides hover tooltip, clears OCC dynamic highlight, and restores standard arrow cursor."""
        if hasattr(self, "hover_overlay") and self.hover_overlay.isVisible():
            self.hover_overlay.hide()
        if hasattr(self, "canvas"):
            try:
                QWidget.setCursor(self.canvas, Qt.ArrowCursor)
            except Exception:
                pass
        if OCC_AVAILABLE and self.display and hasattr(self.display, "Context"):
            try:
                self.display.Context.ClearDetected()
            except Exception:
                pass

    def set_part_visibility(self, part_data: dict, visible: bool):
        """Toggles OpenCASCADE 3D visibility for a specific component in the viewport."""
        if not OCC_AVAILABLE or not self.display or not hasattr(self.display, "Context") or not self._registered_parts:
            return
        ctx = self.display.Context
        pid = part_data.get("id") if isinstance(part_data, dict) else None
        pname = part_data.get("name") if isinstance(part_data, dict) else str(part_data)
        updated = False
        for ais, p, idx in self._registered_parts:
            match = False
            if pid and p and p.get("id") == pid:
                match = True
            elif pname and p and p.get("name") == pname:
                match = True
            if match:
                if visible:
                    ctx.Display(ais, False)
                else:
                    ctx.Erase(ais, False)
                updated = True
        if updated:
            self.display.View.Update()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if hasattr(self, "display") and self.display and hasattr(self.display, "View"):
            try:
                self.display.View.MustBeResized()
                self.display.View.Redraw()
            except Exception:
                pass
        if hasattr(self, "canvas") and self.canvas:
            self.canvas.update()
        if hasattr(self, "toolbar"):
            self.toolbar.adjustSize()
            tx = max(10, (self.width() - self.toolbar.width()) // 2)
            self.toolbar.move(tx, 10)
            self.toolbar.raise_()
        if hasattr(self, "empty_overlay"):
            ox = max(10, (self.width() - self.empty_overlay.width()) // 2)
            oy = max(50, (self.height() - self.empty_overlay.height()) // 2)
            self.empty_overlay.move(ox, oy)
            self.empty_overlay.raise_()

    def showEvent(self, event):
        super().showEvent(event)
        if hasattr(self, "display") and self.display and hasattr(self.display, "View"):
            try:
                self.display.View.MustBeResized()
                self.display.View.Redraw()
            except Exception:
                pass
        if hasattr(self, "canvas") and self.canvas:
            self.canvas.update()
        if hasattr(self, "toolbar"):
            self.toolbar.adjustSize()
            tx = max(10, (self.width() - self.toolbar.width()) // 2)
            self.toolbar.move(tx, 10)
            self.toolbar.raise_()
        if hasattr(self, "empty_overlay"):
            ox = max(10, (self.width() - self.empty_overlay.width()) // 2)
            oy = max(50, (self.height() - self.empty_overlay.height()) // 2)
            self.empty_overlay.move(ox, oy)
            self.empty_overlay.raise_()

    def _build_ground_grid(self, center_x=0.0, center_y=0.0, size_x=800.0, size_y=800.0, step=80.0, z_level=0.0, size=None):
        """Constructs an OpenCASCADE B-Rep ground plane grid centered dynamically under the model."""
        if not OCC_AVAILABLE or not self.display:
            return
        if size is not None:
            size_x = size
            size_y = size
        try:
            from OCC.Core.BRepBuilderAPI import BRepBuilderAPI_MakeEdge
            from OCC.Core.TopoDS import TopoDS_Compound
            from OCC.Core.BRep import BRep_Builder
            from OCC.Core.gp import gp_Pnt

            builder = BRep_Builder()
            comp = TopoDS_Compound()
            builder.MakeCompound(comp)

            # Ensure minimum extent and generous 35% margin around model
            half_x = max(size_x / 2.0, 80.0) * 1.35
            half_y = max(size_y / 2.0, 80.0) * 1.35
            max_span = max(half_x, half_y) * 2.0
            step = max(20.0, round(max_span / 16.0, -1))

            x_start = center_x - half_x
            x_end = center_x + half_x
            y_start = center_y - half_y
            y_end = center_y + half_y

            curr_x = x_start
            while curr_x <= x_end + 1e-3:
                edge = BRepBuilderAPI_MakeEdge(gp_Pnt(curr_x, y_start, z_level), gp_Pnt(curr_x, y_end, z_level)).Edge()
                builder.Add(comp, edge)
                curr_x += step

            curr_y = y_start
            while curr_y <= y_end + 1e-3:
                edge = BRepBuilderAPI_MakeEdge(gp_Pnt(x_start, curr_y, z_level), gp_Pnt(x_end, curr_y, z_level)).Edge()
                builder.Add(comp, edge)
                curr_y += step

            if self._grid_ais:
                try:
                    self.display.Context.Remove(self._grid_ais, False)
                except Exception:
                    pass
                self._grid_ais = None

            ais = AIS_Shape(comp)
            ais.SetColor(Quantity_Color(0.18, 0.22, 0.32, Quantity_TOC_RGB))
            ais.SetDisplayMode(0)  # Wireframe mode for grid
            if getattr(self, "_grid_visible", True) and not getattr(self, "_auto_bottom_hidden", False):
                self.display.Context.Display(ais, False)
            try:
                self.display.Context.Deactivate(ais)
            except Exception:
                pass
            self._grid_ais = ais
        except Exception as e:
            print(f"[CADViewer3D] Ground grid error: {e}")

    def _on_user_grid_toggled(self, checked: bool):
        self._user_wants_grid = bool(checked)
        self._auto_bottom_hidden = False
        self.set_grid_visible(checked)

    def set_grid_visible(self, visible: bool):
        """Shows or hides the ground plane grid."""
        self._grid_visible = bool(visible)
        if hasattr(self, "btn_toggle_grid"):
            self.btn_toggle_grid.blockSignals(True)
            self.btn_toggle_grid.setChecked(self._grid_visible)
            self.btn_toggle_grid.blockSignals(False)
        if OCC_AVAILABLE and self.display and self._grid_ais:
            try:
                if self._grid_visible:
                    if not self.display.Context.IsDisplayed(self._grid_ais):
                        self.display.Context.Display(self._grid_ais, False)
                else:
                    if self.display.Context.IsDisplayed(self._grid_ais):
                        self.display.Context.Erase(self._grid_ais, False)
                self.display.Context.UpdateCurrentViewer()
                self.display.Repaint()
            except Exception as e:
                print(f"[CADViewer3D] set_grid_visible note: {e}")

    def check_camera_orientation(self, vx, vy, vz):
        """Auto-hides ground grid when inspecting from underneath (bottom view).
        In OpenCASCADE View.Proj(), looking from above has positive vz (+0.58 in Iso, +1.0 in Top).
        Looking from underneath (bottom view) has negative vz (-1.0 in Bottom).
        """
        if not getattr(self, "_user_wants_grid", True):
            return
        # If projection vector has negative vz (< -0.15), camera is viewing from bottom
        if vz < -0.15:
            if getattr(self, "_grid_visible", True):
                self._auto_bottom_hidden = True
                self.set_grid_visible(False)
        else:
            if getattr(self, "_auto_bottom_hidden", False):
                self._auto_bottom_hidden = False
                self.set_grid_visible(True)

    def set_view_mode(self, mode: str, emit_signal: bool = False):
        """Programmatically switches view mode button ('selected', 'assembled', 'grid')."""
        target_btn = None
        if mode == "selected":
            target_btn = self.btn_view_part
        elif mode == "assembled":
            target_btn = self.btn_view_assembled
        elif mode == "grid":
            target_btn = self.btn_view_separator

        if target_btn:
            target_btn.blockSignals(True)
            target_btn.setChecked(True)
            target_btn.blockSignals(False)
            if emit_signal:
                self.view_mode_changed.emit(mode)

    def _apply_face_colors(self, ais, host_shape, face_cols):
        """Applies per-face custom CAD styling in O(N) using TShape lookup."""
        if not face_cols or not hasattr(ais, "SetCustomColor") or host_shape is None:
            return
        from OCC.Core.TopExp import TopExp_Explorer
        from OCC.Core.TopAbs import TopAbs_FACE
        tshape_map = {}
        f_exp = TopExp_Explorer(host_shape, TopAbs_FACE)
        while f_exp.More():
            sf = f_exp.Current()
            tshape_map[sf.TShape()] = sf
            f_exp.Next()

        if not tshape_map:
            return

        for f_sh, f_col in face_cols:
            target = tshape_map.get(f_sh.TShape())
            if target is not None:
                try:
                    q_col = Quantity_Color(f_col[0], f_col[1], f_col[2], Quantity_TOC_sRGB)
                    ais.SetCustomColor(target, q_col)
                except Exception:
                    pass

    def display_shape(self, shape, color=None, transparency=0.0, update=True, part_data=None, part_index=None):
        """
        Displays a TopoDS_Shape in the 3D viewport.
        Uses original STEP color if available, or natural neutral CAD steel (0.75, 0.75, 0.78).
        If the shape is a multi-solid assembly/compound, assigns harmonious distinct colors
        to each part so the assembly looks stunning and easily differentiated.
        """
        if not OCC_AVAILABLE or not self.display or shape is None:
            return None

        from OCC.Core.TopExp import TopExp_Explorer
        from OCC.Core.TopAbs import TopAbs_SOLID

        ASSEMBLY_PALETTE = [
            (0.20, 0.52, 0.93),  # Blue
            (0.93, 0.42, 0.20),  # Coral
            (0.20, 0.78, 0.35),  # Emerald
            (0.93, 0.25, 0.25),  # Crimson
            (0.65, 0.35, 0.93),  # Purple
            (0.93, 0.78, 0.10),  # Amber
            (0.10, 0.78, 0.78),  # Cyan
            (0.55, 0.78, 0.20),  # Lime
            (0.85, 0.45, 0.65),  # Rose
            (0.35, 0.65, 0.85),  # Sky
        ]

        solids = []
        exp = TopExp_Explorer()
        exp.Init(shape, TopAbs_SOLID)
        while exp.More():
            s = exp.Current()
            if s and not s.IsNull():
                solids.append(s)
            exp.Next()

        effective_transp = 0.5 if self._transparent_active else transparency

        if hasattr(self, "empty_overlay"):
            self.empty_overlay.hide()

        # Place ground plane grid dynamically centered under this shape
        try:
            bbox = Bnd_Box()
            add_bbox(shape, bbox)
            if not bbox.IsVoid():
                xmin, ymin, zmin, xmax, ymax, zmax = bbox.Get()
                self._build_ground_grid(
                    center_x=(xmin + xmax) / 2.0,
                    center_y=(ymin + ymax) / 2.0,
                    size_x=max(xmax - xmin, 80.0),
                    size_y=max(ymax - ymin, 80.0),
                    z_level=zmin - 0.5
                )
        except Exception:
            pass

        mat_steel = Graphic3d_MaterialAspect(Graphic3d_NOM_STEEL)

        if len(solids) > 1 and color is None:
            # Multi-part assembly: display each component with its CAD color or steel
            first_ais = None
            solid_cols = part_data.get("solid_colors") if isinstance(part_data, dict) else None
            face_cols = part_data.get("face_colors") if isinstance(part_data, dict) else None
            for idx, sol in enumerate(solids):
                if face_cols:
                    from OCC.Core.AIS import AIS_ColoredShape
                    ais = AIS_ColoredShape(sol)
                else:
                    ais = AIS_Shape(sol)
                if solid_cols and idx < len(solid_cols) and solid_cols[idx] is not None:
                    r, g, b = solid_cols[idx]
                elif isinstance(part_data, dict) and part_data.get("color"):
                    r, g, b = part_data["color"]
                else:
                    r, g, b = (0.74, 0.76, 0.78)
                ais.SetColor(Quantity_Color(r, g, b, Quantity_TOC_RGB))
                ais.SetMaterial(mat_steel)
                ais.SetDisplayMode(1)  # Shaded with Edges
                ais.Attributes().SetFaceBoundaryDraw(True)
                if face_cols:
                    self._apply_face_colors(ais, sol, face_cols)
                if effective_transp > 0.0:
                    ais.SetTransparency(effective_transp)
                self.display.Context.Display(ais, False)
                try:
                    self.display.Context.Activate(ais, 0)
                except Exception:
                    pass
                self._ais_shapes.append(ais)
                self._solid_shapes.append(sol)
                if part_data:
                    self._registered_parts.append((ais, part_data, part_index))
                if first_ais is None:
                    first_ais = ais
            if update:
                self.display.FitAll()
            return first_ais
        else:
            # Single part or forced color: default to natural neutral CAD steel
            face_cols = part_data.get("face_colors") if isinstance(part_data, dict) else None
            if face_cols:
                from OCC.Core.AIS import AIS_ColoredShape
                ais = AIS_ColoredShape(shape)
            else:
                ais = AIS_Shape(shape)
            default_cad_col = part_data.get("color") if (isinstance(part_data, dict) and part_data.get("color")) else (0.74, 0.76, 0.78)
            r, g, b = color if color is not None else default_cad_col
            ais.SetColor(Quantity_Color(r, g, b, Quantity_TOC_RGB))
            ais.SetMaterial(mat_steel)
            ais.SetDisplayMode(1)  # Shaded with Edges
            ais.Attributes().SetFaceBoundaryDraw(True)

            if face_cols:
                self._apply_face_colors(ais, shape, face_cols)

            if effective_transp > 0.0:
                ais.SetTransparency(effective_transp)

            self.display.Context.Display(ais, update)
            try:
                self.display.Context.Activate(ais, 0)
            except Exception:
                pass
            self._ais_shapes.append(ais)
            self._solid_shapes.append(shape)
            if part_data:
                self._registered_parts.append((ais, part_data, part_index))
            return ais

    def display_assembled(self, parts_list: list):
        """
        Renders all parts in their assembled coordinates with harmonious colors
        and centers dynamic ground grid under the overall compound bounding box.
        """
        if not OCC_AVAILABLE or not self.display or not parts_list:
            return

        self.clear(show_overlay=False)
        if hasattr(self, "empty_overlay"):
            self.empty_overlay.hide()

        ASSEMBLY_PALETTE = [
            (0.20, 0.52, 0.93),  # Blue
            (0.93, 0.42, 0.20),  # Coral
            (0.20, 0.78, 0.35),  # Emerald
            (0.93, 0.25, 0.25),  # Crimson
            (0.65, 0.35, 0.93),  # Purple
            (0.93, 0.78, 0.10),  # Amber
            (0.10, 0.78, 0.78),  # Cyan
            (0.55, 0.78, 0.20),  # Lime
            (0.85, 0.45, 0.65),  # Rose
            (0.35, 0.65, 0.85),  # Sky
        ]

        overall_bbox = Bnd_Box()
        effective_transp = 0.55 if self._transparent_active else 0.0

        # Check if master assembly compound(s) are available (contains true assembled transformations)
        master_parts = [p for p in parts_list if (p.get("is_assembly") or p.get("part_type") == "ASM") and p.get("shape")]

        if master_parts:
            # FAST PATH: Check if assembled AIS items are already cached for these master shapes
            cache_key = tuple(id(p.get("shape")) for p in master_parts)
            if self._assembled_cache and self._assembled_cache.get("cache_key") == cache_key:
                cached_items = self._assembled_cache.get("items", [])
                cached_bbox = self._assembled_cache.get("overall_bbox")
                for ais, sol, matched_p, matched_idx in cached_items:
                    if effective_transp > 0.0:
                        self.display.Context.SetTransparency(ais, effective_transp, False)
                    else:
                        self.display.Context.UnsetTransparency(ais, False)
                    self.display.Context.Display(ais, False)
                    try:
                        self.display.Context.Activate(ais, 0)
                    except Exception:
                        pass
                    self._ais_shapes.append(ais)
                    self._solid_shapes.append(sol)
                    self._registered_parts.append((ais, matched_p, matched_idx))

                if cached_bbox and not cached_bbox.IsVoid():
                    xmin, ymin, zmin, xmax, ymax, zmax = cached_bbox.Get()
                    self._build_ground_grid(
                        center_x=(xmin + xmax) / 2.0,
                        center_y=(ymin + ymax) / 2.0,
                        size_x=max(xmax - xmin, 80.0),
                        size_y=max(ymax - ymin, 80.0),
                        z_level=zmin - 0.5
                    )
                self.display.FitAll()
                self.display.Repaint()
                return

            # Precompute non-assembly parts bounds cache for fast geometric matching
            non_asm_parts = [
                (idx, p) for idx, p in enumerate(parts_list)
                if not (p.get("is_assembly") or p.get("part_type") == "ASM")
            ]
            part_cache = []
            for orig_idx, p in non_asm_parts:
                p_bounds = p.get("bounds")
                dims = sorted(p_bounds) if p_bounds and len(p_bounds) == 3 else [0.0, 0.0, 0.0]
                part_cache.append((orig_idx, p, dims))

            from OCC.Core.TopExp import TopExp_Explorer
            from OCC.Core.TopAbs import TopAbs_SOLID, TopAbs_FACE
            s_idx = 0
            cached_items = []
            mat = Graphic3d_MaterialAspect(Graphic3d_NOM_STEEL)

            for master_part in master_parts:
                m_colors = master_part.get("solid_colors")
                m_face_colors = master_part.get("face_colors", [])
                master_face_color_map = {f.TShape(): c for f, c in m_face_colors}
                exp = TopExp_Explorer(master_part["shape"], TopAbs_SOLID)
                while exp.More():
                    sol = exp.Current()
                    if sol and not sol.IsNull():
                        add_bbox(sol, overall_bbox)

                        # Fast geometric bounding-box matching (100x faster than volume integration)
                        matched_p = None
                        matched_idx = None
                        sb = Bnd_Box()
                        add_bbox(sol, sb)
                        dims = (0.0, 0.0, 0.0)
                        if not sb.IsVoid():
                            x1, y1, z1, x2, y2, z2 = sb.Get()
                            dims = (round(x2 - x1, 1), round(y2 - y1, 1), round(z2 - z1, 1))
                            sd = sorted([x2 - x1, y2 - y1, z2 - z1])
                            best_score = float('inf')
                            for orig_idx, p, pd in part_cache:
                                d_diff = max(abs(a - b) for a, b in zip(sd, pd))
                                if d_diff < 0.5:
                                    matched_p = p
                                    matched_idx = orig_idx
                                    break
                                elif d_diff < best_score and d_diff < 2.0:
                                    best_score = d_diff
                                    matched_p = p
                                    matched_idx = orig_idx

                        # Authentic CAD color resolution:
                        # 1. Direct color extracted from STEP file for this solid
                        # 2. Matched child component color from its own STEP file or material
                        # 3. Default authentic SolidWorks / Solid Edge Machined Steel
                        sol_color = m_colors[s_idx] if (m_colors and s_idx < len(m_colors)) else None
                        if sol_color is not None:
                            r, g, b = sol_color
                        elif matched_p and matched_p.get("color"):
                            r, g, b = matched_p["color"]
                        else:
                            r, g, b = (0.74, 0.76, 0.78)

                        # 1. Check direct master assembly face styles
                        sol_custom_faces = []
                        f_exp = TopExp_Explorer(sol, TopAbs_FACE)
                        while f_exp.More():
                            sf = f_exp.Current()
                            if sf.TShape() in master_face_color_map:
                                sol_custom_faces.append((sf, master_face_color_map[sf.TShape()]))
                            f_exp.Next()

                        matched_fc = matched_p.get("face_colors") if (not master_face_color_map and isinstance(matched_p, dict)) else None
                        if sol_custom_faces or matched_fc:
                            ais = AIS_ColoredShape(sol)
                        else:
                            ais = AIS_Shape(sol)

                        ais.SetColor(Quantity_Color(r, g, b, Quantity_TOC_RGB))
                        ais.SetMaterial(mat)
                        ais.SetDisplayMode(1)
                        ais.Attributes().SetFaceBoundaryDraw(True)
                        if sol_custom_faces:
                            for sf, c in sol_custom_faces:
                                try:
                                    ais.SetCustomColor(sf, Quantity_Color(c[0], c[1], c[2], Quantity_TOC_sRGB))
                                except Exception:
                                    pass
                        elif matched_fc:
                            self._apply_face_colors(ais, sol, matched_fc)

                        if effective_transp > 0.0:
                            self.display.Context.SetTransparency(ais, effective_transp, False)
                        self.display.Context.Display(ais, False)
                        try:
                            self.display.Context.Activate(ais, 0)
                        except Exception:
                            pass
                        self._ais_shapes.append(ais)
                        self._solid_shapes.append(sol)

                        if matched_p is not None and matched_idx is not None:
                            self._registered_parts.append((ais, matched_p, matched_idx))
                            cached_items.append((ais, sol, matched_p, matched_idx))
                        else:
                            hw_part = {
                                "name": f"Assembly Component #{s_idx + 1}",
                                "part_type": "PAR",
                                "is_sheet_metal": False,
                                "material": "Steel / Fastener",
                                "thickness": 0.0,
                                "color": (r, g, b),
                                "bounds": dims,
                                "bend_count": 0
                            }
                            self._registered_parts.append((ais, hw_part, None))
                            cached_items.append((ais, sol, hw_part, None))

                        s_idx += 1
                    exp.Next()

            self._assembled_cache = {
                "cache_key": cache_key,
                "items": cached_items,
                "overall_bbox": overall_bbox
            }
        else:
            for idx, part in enumerate(parts_list):
                if part.get("is_assembly") or part.get("part_type") == "ASM":
                    continue
                shape = part.get("shape")
                if shape and not shape.IsNull():
                    add_bbox(shape, overall_bbox)
                    fc = part.get("face_colors")
                    if fc:
                        ais = AIS_ColoredShape(shape)
                    else:
                        ais = AIS_Shape(shape)
                    r, g, b = part.get("color") or (0.74, 0.76, 0.78)
                    ais.SetColor(Quantity_Color(r, g, b, Quantity_TOC_RGB))
                    mat = Graphic3d_MaterialAspect(Graphic3d_NOM_STEEL)
                    ais.SetMaterial(mat)
                    ais.SetDisplayMode(1)
                    ais.Attributes().SetFaceBoundaryDraw(True)
                    if fc:
                        self._apply_face_colors(ais, shape, fc)
                    if effective_transp > 0.0:
                        self.display.Context.SetTransparency(ais, effective_transp, False)
                    self.display.Context.Display(ais, False)
                    try:
                        self.display.Context.Activate(ais, 0)
                    except Exception:
                        pass
                    self._ais_shapes.append(ais)
                    self._solid_shapes.append(shape)
                    self._registered_parts.append((ais, part, idx))

        if not overall_bbox.IsVoid():
            xmin, ymin, zmin, xmax, ymax, zmax = overall_bbox.Get()
            self._build_ground_grid(
                center_x=(xmin + xmax) / 2.0,
                center_y=(ymin + ymax) / 2.0,
                size_x=max(xmax - xmin, 80.0),
                size_y=max(ymax - ymin, 80.0),
                z_level=zmin - 0.5
            )

        self.display.FitAll()
        self.display.Repaint()

    def clear(self, show_overlay: bool = True):
        """Removes all objects from 3D view and restores default ground grid & overlay."""
        if OCC_AVAILABLE and self.display:
            self.display.EraseAll()
        self._ais_shapes.clear()
        self._solid_shapes.clear()
        self._registered_parts.clear()
        self.hide_hover()
        self._grid_ais = None
        if hasattr(self, "empty_overlay"):
            if show_overlay:
                self.empty_overlay.show()
            else:
                self.empty_overlay.hide()
        self._build_ground_grid(center_x=0.0, center_y=0.0, size_x=800.0, size_y=800.0, step=80.0, z_level=0.0)

    def fit_all(self):
        """Centers and zooms the camera to fit all geometry."""
        if OCC_AVAILABLE and self.display:
            self.display.FitAll()

    def set_view_mode(self, mode: str, emit_signal: bool = True):
        """Updates active view mode button and optionally emits view_mode_changed."""
        if mode == "selected":
            self.btn_view_part.setChecked(True)
            if emit_signal:
                self.view_mode_changed.emit("selected")
        elif mode == "assembled":
            self.btn_view_assembled.setChecked(True)
            if emit_signal:
                self.view_mode_changed.emit("assembled")
        elif mode == "grid":
            self.btn_view_separator.setChecked(True)
            if emit_signal:
                self.view_mode_changed.emit("grid")

    def view_isometric(self):
        if OCC_AVAILABLE and self.display:
            self.display.View.SetProj(V3d_XposYposZpos)
            self.display.FitAll()
            if getattr(self, "_user_wants_grid", True):
                self._auto_bottom_hidden = False
                self.set_grid_visible(True)

    def view_top(self):
        if OCC_AVAILABLE and self.display:
            self.display.View.SetProj(V3d_Zpos)
            self.display.FitAll()
            if getattr(self, "_user_wants_grid", True):
                self._auto_bottom_hidden = False
                self.set_grid_visible(True)

    def view_front(self):
        if OCC_AVAILABLE and self.display:
            self.display.View.SetProj(V3d_Yneg)
            self.display.FitAll()
            if getattr(self, "_user_wants_grid", True):
                self._auto_bottom_hidden = False
                self.set_grid_visible(True)

    def view_right(self):
        if OCC_AVAILABLE and self.display:
            self.display.View.SetProj(V3d_Xpos)
            self.display.FitAll()
            if getattr(self, "_user_wants_grid", True):
                self._auto_bottom_hidden = False
                self.set_grid_visible(True)

    def view_bottom(self):
        if OCC_AVAILABLE and self.display:
            self.display.View.SetProj(V3d_Zneg)
            self.display.FitAll()
            self._auto_bottom_hidden = True
            self.set_grid_visible(False)

    def view_left(self):
        if OCC_AVAILABLE and self.display:
            self.display.View.SetProj(V3d_Xneg)
            self.display.FitAll()
            if getattr(self, "_user_wants_grid", True):
                self._auto_bottom_hidden = False
                self.set_grid_visible(True)

    def view_back(self):
        if OCC_AVAILABLE and self.display:
            self.display.View.SetProj(V3d_Ypos)
            self.display.FitAll()
            if getattr(self, "_user_wants_grid", True):
                self._auto_bottom_hidden = False
                self.set_grid_visible(True)

    def hide_separator_controls(self):
        """No-op kept for backwards compatibility."""
        pass

    def reset_separation(self):
        """No-op kept for backwards compatibility."""
        pass

    def display_parts_grid(self, parts_list: list):
        """
        Separated View: Positions all individual component parts on the SAME horizontal
        ground plane (Z = 0) arranged neatly in a 2D dynamic grid based on part count.
        """
        if not OCC_AVAILABLE or not self.display or not parts_list:
            return

        self.clear(show_overlay=False)
        if hasattr(self, "empty_overlay"):
            self.empty_overlay.hide()

        ASSEMBLY_PALETTE = [
            (0.20, 0.52, 0.93),  # Blue
            (0.93, 0.42, 0.20),  # Coral
            (0.20, 0.78, 0.35),  # Emerald
            (0.93, 0.25, 0.25),  # Crimson
            (0.65, 0.35, 0.93),  # Purple
            (0.93, 0.78, 0.10),  # Amber
            (0.10, 0.78, 0.78),  # Cyan
            (0.55, 0.78, 0.20),  # Lime
            (0.85, 0.45, 0.65),  # Rose
            (0.35, 0.65, 0.85),  # Sky
        ]

        # 1. Collect individual components (excluding assembly container)
        items_to_layout = []
        for idx, p in enumerate(parts_list):
            if p.get("is_assembly") or p.get("part_type") == "ASM":
                continue
            shape = p.get("shape")
            if shape and not shape.IsNull():
                col = p.get("color") or (0.74, 0.76, 0.78)
                items_to_layout.append((p, shape, col, idx))

        # Fallback: if only assembly container exists, explode its solids
        if not items_to_layout:
            master = next((p for p in parts_list if (p.get("is_assembly") or p.get("part_type") == "ASM") and p.get("shape")), None)
            if master and master.get("shape"):
                from OCC.Core.TopExp import TopExp_Explorer
                from OCC.Core.TopAbs import TopAbs_SOLID
                m_colors = master.get("solid_colors")
                exp = TopExp_Explorer(master["shape"], TopAbs_SOLID)
                s_i = 0
                while exp.More():
                    sol = exp.Current()
                    if sol and not sol.IsNull():
                        synth_p = {
                            "name": f"Part #{s_i + 1}",
                            "part_type": "PAR",
                            "is_sheet_metal": False,
                            "material": "Steel",
                            "thickness": 0.0,
                            "bend_count": 0
                        }
                        sol_c = m_colors[s_i] if (m_colors and s_i < len(m_colors)) else None
                        items_to_layout.append((synth_p, sol, sol_c or (0.74, 0.76, 0.78), None))
                        s_i += 1
                    exp.Next()

        if not items_to_layout:
            return

        n = len(items_to_layout)

        # 2. Compute 2D dynamic grid dimensions based on total part count
        # Widescreen aspect ratio (slightly more columns than rows)
        cols = max(1, math.ceil(math.sqrt(n * 1.35)))
        rows = math.ceil(n / cols)

        # 3. Compute accurate bounding boxes for each part
        bboxes = []
        for _, shape, _, _ in items_to_layout:
            b = Bnd_Box()
            add_bbox(shape, b)
            if not b.IsVoid():
                bboxes.append(b.Get())
            else:
                bboxes.append((0.0, 0.0, 0.0, 50.0, 50.0, 50.0))

        # 4. Compute column widths and row depths
        col_widths = [0.0] * cols
        row_depths = [0.0] * rows

        for i, (xmin, ymin, zmin, xmax, ymax, zmax) in enumerate(bboxes):
            r = i // cols
            c = i % cols
            col_widths[c] = max(col_widths[c], xmax - xmin)
            row_depths[r] = max(row_depths[r], ymax - ymin)

        max_dim = max(max(col_widths) if col_widths else 50.0, max(row_depths) if row_depths else 50.0)
        gap = max(60.0, max_dim * 0.15)

        col_x = [0.0] * cols
        for c in range(1, cols):
            col_x[c] = col_x[c - 1] + col_widths[c - 1] + gap

        row_y = [0.0] * rows
        for r in range(1, rows):
            row_y[r] = row_y[r - 1] + row_depths[r - 1] + gap

        total_w = col_x[-1] + col_widths[-1]
        total_d = row_y[-1] + row_depths[-1]

        # 5. Position all parts flush on the same plane (Z = 0)
        effective_transp = 0.55 if self._transparent_active else 0.0
        overall_bbox = Bnd_Box()

        for i, (part_item, shape, col, orig_idx) in enumerate(items_to_layout):
            r = i // cols
            c = i % cols
            xmin, ymin, zmin, xmax, ymax, zmax = bboxes[i]
            cx = (xmin + xmax) / 2.0
            cy = (ymin + ymax) / 2.0

            # Target position centered in grid cell, centered around origin
            target_cx = col_x[c] + col_widths[c] / 2.0 - total_w / 2.0
            target_cy = -(row_y[r] + row_depths[r] / 2.0 - total_d / 2.0)

            tx = target_cx - cx
            ty = target_cy - cy
            tz = -zmin  # Exactly rests on horizontal ground plane Z = 0

            trsf = gp_Trsf()
            trsf.SetTranslation(gp_Vec(tx, ty, tz))
            placed_shape = shape.Moved(TopLoc_Location(trsf))

            add_bbox(placed_shape, overall_bbox)
            part_fc = part_item.get("face_colors") if isinstance(part_item, dict) else None
            if part_fc:
                ais = AIS_ColoredShape(placed_shape)
            else:
                ais = AIS_Shape(placed_shape)
            r_c, g_c, b_c = col
            ais.SetColor(Quantity_Color(r_c, g_c, b_c, Quantity_TOC_RGB))
            mat = Graphic3d_MaterialAspect(Graphic3d_NOM_STEEL)
            ais.SetMaterial(mat)
            ais.SetDisplayMode(1)
            ais.Attributes().SetFaceBoundaryDraw(True)
            if part_fc:
                self._apply_face_colors(ais, placed_shape, part_fc)
            if effective_transp > 0.0:
                self.display.Context.SetTransparency(ais, effective_transp, False)
            self.display.Context.Display(ais, False)
            try:
                self.display.Context.Activate(ais, 0)
            except Exception:
                pass
            self._ais_shapes.append(ais)
            self._solid_shapes.append(placed_shape)
            self._registered_parts.append((ais, part_item, orig_idx))

        # 6. Fit dynamic ground grid under the entire 2D parts layout
        if not overall_bbox.IsVoid():
            xmin, ymin, zmin, xmax, ymax, zmax = overall_bbox.Get()
            self._build_ground_grid(
                center_x=(xmin + xmax) / 2.0,
                center_y=(ymin + ymax) / 2.0,
                size_x=max(xmax - xmin, 200.0) * 1.15,
                size_y=max(ymax - ymin, 200.0) * 1.15,
                step=max(80.0, max(xmax - xmin, ymax - ymin) / 20.0),
                z_level=-0.5
            )

        self.display.FitAll()

    def set_mode_shaded_edges(self):
        """Shaded with sharp B-Rep feature edges (CAD standard)."""
        if OCC_AVAILABLE and self.display:
            try:
                self.display.SetModeShaded()
                self.display.Context.DefaultDrawer().SetFaceBoundaryDraw(True)
                for ais in self._ais_shapes:
                    try:
                        self.display.Context.SetDisplayMode(ais, 1, False)
                        ais.Attributes().SetFaceBoundaryDraw(True)
                        self.display.Context.Redisplay(ais, False)
                    except Exception:
                        pass
                self.display.Context.UpdateCurrentViewer()
                self.display.Repaint()
            except Exception as e:
                print(f"[CADViewer3D] set_mode_shaded_edges: {e}")

    def set_mode_shaded(self):
        """Smooth shaded without feature edges."""
        if OCC_AVAILABLE and self.display:
            try:
                self.display.SetModeShaded()
                self.display.Context.DefaultDrawer().SetFaceBoundaryDraw(False)
                for ais in self._ais_shapes:
                    try:
                        self.display.Context.SetDisplayMode(ais, 1, False)
                        ais.Attributes().SetFaceBoundaryDraw(False)
                        self.display.Context.Redisplay(ais, False)
                    except Exception:
                        pass
                self.display.Context.UpdateCurrentViewer()
                self.display.Repaint()
            except Exception as e:
                print(f"[CADViewer3D] set_mode_shaded: {e}")

    def set_mode_wireframe(self):
        """Wireframe display mode."""
        if OCC_AVAILABLE and self.display:
            try:
                self.display.SetModeWireFrame()
                for ais in self._ais_shapes:
                    try:
                        self.display.Context.SetDisplayMode(ais, 0, False)
                    except Exception:
                        pass
                self.display.Context.UpdateCurrentViewer()
                self.display.Repaint()
            except Exception as e:
                print(f"[CADViewer3D] set_mode_wireframe: {e}")

    def toggle_transparency(self, checked: bool):
        """Toggles semi-transparent X-Ray mode for inspection."""
        self._transparent_active = checked
        if OCC_AVAILABLE and self.display:
            try:
                transp = 0.55 if checked else 0.0
                for ais in self._ais_shapes:
                    try:
                        self.display.Context.SetTransparency(ais, transp, False)
                    except Exception:
                        pass
                self.display.Context.UpdateCurrentViewer()
                self.display.Repaint()
            except Exception as e:
                print(f"[CADViewer3D] toggle_transparency: {e}")
