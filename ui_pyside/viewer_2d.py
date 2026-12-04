"""
CADANEST 2D Canvas
High-performance QGraphicsView for 2D Flat Patterns and Multi-Sheet Nesting Layouts.
Features:
- Real-time layer visibility toggling (Cut Outer, Holes, Up Bends, Down Bends, Dimensions)
- Rotate 90° view transform
- Dimension lines and bounding box readout
- Centered zoom and pan
"""

import math
from PySide6.QtCore import Qt, QPointF, QRectF, QTimer, Signal
from PySide6.QtGui import (
    QPainter, QPen, QBrush, QColor, QPainterPath,
    QFont, QTransform
)
from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QGraphicsView,
    QGraphicsScene, QGraphicsItem, QGraphicsPathItem, QGraphicsRectItem,
    QGraphicsTextItem, QGraphicsSimpleTextItem, QToolButton,
    QLabel, QCheckBox, QFrame
)
from shapely.geometry import Polygon as SPoly


class NestablePartItem(QGraphicsPathItem):
    """
    Interactive blank on the nesting canvas:
    - Selectable with visual cyan border
    - Keyboard arrow keys (1mm / 10mm with Shift)
    - Hotkey R: 90° rotation around centroid
    - Collision check on key release with 300ms red-flash rollback
    """
    def __init__(self, path, placement_data: dict, index: int, viewer, base_color: QColor, parent=None):
        super().__init__(path, parent)
        self.setFlag(QGraphicsItem.ItemIsSelectable, True)
        self.setFlag(QGraphicsItem.ItemIsFocusable, True)
        self.viewer = viewer
        self.index = index
        self.placement_data = placement_data
        self.base_color = base_color
        self.normal_pen = QPen(base_color.lighter(130), 1.4)
        self.selected_pen = QPen(QColor("#38BDF8"), 2.4, Qt.SolidLine)
        self.collision_pen = QPen(QColor("#EF4444"), 2.8, Qt.SolidLine)
        self.setPen(self.normal_pen)

        raw_poly = placement_data.get("polygon", [])
        self.current_poly_pts = [list(pt) for pt in raw_poly]
        self.last_valid_poly_pts = [list(pt) for pt in raw_poly]

        raw_holes = placement_data.get("holes", [])
        self.current_holes_pts = [[list(pt) for pt in h] for h in raw_holes]
        self.last_valid_holes_pts = [[list(pt) for pt in h] for h in raw_holes]

        self._is_flashing = False
        self.label_item = None
        self.hole_items = []

    def itemChange(self, change, value):
        if change == QGraphicsItem.ItemSelectedChange:
            if not self._is_flashing:
                self.setPen(self.selected_pen if bool(value) else self.normal_pen)
        return super().itemChange(change, value)

    def keyPressEvent(self, event):
        if not self.isSelected() or self._is_flashing:
            super().keyPressEvent(event)
            return

        step = 10.0 if (event.modifiers() & Qt.ShiftModifier) else 1.0
        key = event.key()

        if key == Qt.Key_Left:
            self._nudge(-step, 0.0)
            event.accept()
        elif key == Qt.Key_Right:
            self._nudge(step, 0.0)
            event.accept()
        elif key == Qt.Key_Up:
            self._nudge(0.0, step)
            event.accept()
        elif key == Qt.Key_Down:
            self._nudge(0.0, -step)
            event.accept()
        elif key == Qt.Key_R:
            self._rotate_90()
            event.accept()
        else:
            super().keyPressEvent(event)

    def keyReleaseEvent(self, event):
        key = event.key()
        if key in (Qt.Key_Left, Qt.Key_Right, Qt.Key_Up, Qt.Key_Down, Qt.Key_R):
            self._validate_and_commit()
            event.accept()
        else:
            super().keyReleaseEvent(event)

    def _nudge(self, dx: float, dy: float):
        self.current_poly_pts = [(x + dx, y + dy) for x, y in self.current_poly_pts]
        self.current_holes_pts = [[(x + dx, y + dy) for x, y in h] for h in self.current_holes_pts]
        self._rebuild_path()

    def _rotate_90(self):
        if not self.current_poly_pts:
            return
        cx = sum(p[0] for p in self.current_poly_pts) / len(self.current_poly_pts)
        cy = sum(p[1] for p in self.current_poly_pts) / len(self.current_poly_pts)
        # Rotate 90° CCW around centroid: (cx - (y - cy), cy + (x - cx))
        self.current_poly_pts = [(cx - (y - cy), cy + (x - cx)) for x, y in self.current_poly_pts]
        self.current_holes_pts = [[(cx - (y - cy), cy + (x - cx)) for x, y in h] for h in self.current_holes_pts]
        self._rebuild_path()

    def _rebuild_path(self):
        path = QPainterPath()
        path.setFillRule(Qt.OddEvenFill)
        poly = self.current_poly_pts
        if poly:
            path.moveTo(poly[0][0], -poly[0][1])
            for pt in poly[1:]:
                path.lineTo(pt[0], -pt[1])
            path.closeSubpath()

        for h in self.current_holes_pts:
            if len(h) >= 3:
                path.moveTo(h[0][0], -h[0][1])
                for pt in h[1:]:
                    path.lineTo(pt[0], -pt[1])
                path.closeSubpath()

        self.setPath(path)

        for idx, h in enumerate(self.current_holes_pts):
            if idx < len(self.hole_items) and len(h) >= 3:
                h_path = QPainterPath()
                h_path.moveTo(h[0][0], -h[0][1])
                for pt in h[1:]:
                    h_path.lineTo(pt[0], -pt[1])
                h_path.closeSubpath()
                self.hole_items[idx].setPath(h_path)

        if self.label_item and poly:
            cx = sum(pt[0] for pt in poly) / len(poly)
            cy = sum(pt[1] for pt in poly) / len(poly)
            self.label_item.setPos(cx - 15, -cy - 6)

    def _validate_and_commit(self):
        if self._is_flashing:
            return
        is_colliding = self.viewer.check_collision(self)
        if is_colliding:
            self._flash_red_and_rollback()
        else:
            self.last_valid_poly_pts = [list(pt) for pt in self.current_poly_pts]
            self.last_valid_holes_pts = [[list(pt) for pt in h] for h in self.current_holes_pts]
            self.placement_data["polygon"] = self.last_valid_poly_pts
            self.placement_data["holes"] = self.last_valid_holes_pts
            if self.last_valid_poly_pts:
                self.placement_data["x"] = min(p[0] for p in self.last_valid_poly_pts)
                self.placement_data["y"] = min(p[1] for p in self.last_valid_poly_pts)
            self.viewer.on_placement_updated()

    def _flash_red_and_rollback(self):
        self._is_flashing = True
        self.setPen(self.collision_pen)
        QTimer.singleShot(300, self._rollback)

    def _rollback(self):
        self.current_poly_pts = [list(pt) for pt in self.last_valid_poly_pts]
        self.current_holes_pts = [[list(pt) for pt in h] for h in self.last_valid_holes_pts]
        self._rebuild_path()
        self._is_flashing = False
        self.setPen(self.selected_pen if self.isSelected() else self.normal_pen)


class ZoomableGraphicsView(QGraphicsView):
    """
    Subclasses QGraphicsView with smooth mouse-wheel zoom centered under
    the cursor, left-click pan, and high-performance CAD blueprint grid.
    """

    ZOOM_IN_FACTOR = 1.15
    MIN_SCALE = 0.005
    MAX_SCALE = 150.0

    def __init__(self, scene, parent=None):
        super().__init__(scene, parent)
        self.setTransformationAnchor(QGraphicsView.AnchorUnderMouse)
        self.setResizeAnchor(QGraphicsView.AnchorUnderMouse)
        self.setDragMode(QGraphicsView.ScrollHandDrag)
        self.setRenderHint(QPainter.Antialiasing, True)
        self.setRenderHint(QPainter.SmoothPixmapTransform, True)
        self.setBackgroundBrush(QBrush(QColor("#090C14")))
        self.setFrameShape(QGraphicsView.NoFrame)
        self._current_zoom = 1.0

    def mousePressEvent(self, event):
        item = self.itemAt(event.pos())
        target = item
        while target and not isinstance(target, NestablePartItem):
            target = target.parentItem()
        if target and isinstance(target, NestablePartItem):
            self.scene().clearSelection()
            target.setSelected(True)
            target.setFocus()
            event.accept()
            return
        super().mousePressEvent(event)

    def drawBackground(self, painter, rect):
        """Paints a high-precision, hardware-accelerated dark engineering grid."""
        painter.fillRect(rect, QColor("#090C14"))

        grid_step = 100.0
        minor_step = 25.0

        left = math.floor(rect.left() / grid_step) * grid_step
        top = math.floor(rect.top() / grid_step) * grid_step
        right = math.ceil(rect.right() / grid_step) * grid_step
        bottom = math.ceil(rect.bottom() / grid_step) * grid_step

        # Minor dotted lines
        painter.setPen(QPen(QColor("#111622"), 0.5, Qt.DotLine))
        x = left
        while x <= right:
            painter.drawLine(QPointF(x, rect.top()), QPointF(x, rect.bottom()))
            x += minor_step

        y = top
        while y <= bottom:
            painter.drawLine(QPointF(rect.left(), y), QPointF(rect.right(), y))
            y += minor_step

        # Major solid lines
        painter.setPen(QPen(QColor("#182030"), 0.8, Qt.SolidLine))
        x = left
        while x <= right:
            painter.drawLine(QPointF(x, rect.top()), QPointF(x, rect.bottom()))
            x += grid_step

        y = top
        while y <= bottom:
            painter.drawLine(QPointF(rect.left(), y), QPointF(rect.right(), y))
            y += grid_step

        # Coordinate axes crosshairs at (0, 0)
        origin_pen = QPen(QColor("#0284C7"), 1.0, Qt.DashLine)
        painter.setPen(origin_pen)
        if rect.left() <= 0 <= rect.right():
            painter.drawLine(QPointF(0, rect.top()), QPointF(0, rect.bottom()))
        if rect.top() <= 0 <= rect.bottom():
            painter.drawLine(QPointF(rect.left(), 0), QPointF(rect.right(), 0))

    def wheelEvent(self, event):
        delta = event.angleDelta().y()
        if delta == 0:
            return
        factor = self.ZOOM_IN_FACTOR if delta > 0 else 1.0 / self.ZOOM_IN_FACTOR
        prospective = self._current_zoom * factor
        if prospective < self.MIN_SCALE or prospective > self.MAX_SCALE:
            return
        self._current_zoom = prospective
        self.scale(factor, factor)


class CADViewer2D(QWidget):
    """
    Container widget for 2D view with layer visibility toggles, 90° rotation,
    dimension readout, and fit-to-screen controls.
    """
    placement_changed = Signal(dict)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._outer_items = []
        self._part_items = []
        self._nestable_parts = []
        self._remnant_items = []
        self._sheet_width = 2500.0
        self._sheet_height = 1250.0
        self._sheet_margin = 5.0
        self._sheet_items = []
        self._hole_items = []
        self._up_bend_items = []
        self._down_bend_items = []
        self._etch_items = []
        self._label_items = []
        self._dim_items = []
        self._current_rotation = 0
        self._current_mode = "flat"
        self._bend_style = "dashed"
        self._tick_strategy = "boundary"
        self._tick_length = 3.0
        self._boundary_offset = 0.0
        self._show_annotations = False
        self._include_bend_lines = True
        self._last_pattern_args = None
        self._init_ui()

    def _init_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        # 1. Header Toolbar
        self.toolbar = QWidget(self)
        self.toolbar.setStyleSheet("""
            QWidget {
                background-color: #141724;
                border-bottom: 1px solid #202738;
            }
            QToolButton {
                color: #CBD5E1;
                background: transparent;
                border: 1px solid transparent;
                border-radius: 4px;
                padding: 4px 8px;
                font-size: 11px;
                font-weight: 600;
            }
            QToolButton:hover {
                background-color: #1F2638;
                border-color: #2D3954;
                color: #38BDF8;
            }
        """)
        tb_layout = QHBoxLayout(self.toolbar)
        tb_layout.setContentsMargins(10, 4, 10, 4)
        tb_layout.setSpacing(8)

        self.lbl_title = QLabel("2D Canvas")
        self.lbl_title.setStyleSheet("font-weight: 700; color: #38BDF8; font-size: 12px;")
        tb_layout.addWidget(self.lbl_title)

        self.lbl_dims = QLabel("")
        self.lbl_dims.setStyleSheet("color: #94A3B8; font-size: 11px; font-weight: 500; margin-left: 8px;")
        tb_layout.addWidget(self.lbl_dims)

        tb_layout.addStretch(1)

        # Rotate 90°
        btn_rotate = QToolButton()
        btn_rotate.setText("⟳ Rotate 90°")
        btn_rotate.setToolTip("Rotate View Clockwise 90°")
        btn_rotate.clicked.connect(self.rotate_90)
        tb_layout.addWidget(btn_rotate)

        # Fit
        btn_fit = QToolButton()
        btn_fit.setText("⛶ Fit View")
        btn_fit.setToolTip("Fit All Geometry into View")
        btn_fit.clicked.connect(self.fit_view)
        tb_layout.addWidget(btn_fit)

        # Zoom In / Out
        btn_zoom_in = QToolButton()
        btn_zoom_in.setText("+")
        btn_zoom_in.setToolTip("Zoom In")
        btn_zoom_in.clicked.connect(self.zoom_in)
        tb_layout.addWidget(btn_zoom_in)

        btn_zoom_out = QToolButton()
        btn_zoom_out.setText("-")
        btn_zoom_out.setToolTip("Zoom Out")
        btn_zoom_out.clicked.connect(self.zoom_out)
        tb_layout.addWidget(btn_zoom_out)

        layout.addWidget(self.toolbar, 0)

        # 2. Graphics Scene & View
        self.scene = QGraphicsScene(self)
        self.view = ZoomableGraphicsView(self.scene, self)
        layout.addWidget(self.view, 1)

        # 3. Bottom Layer Control Overlay Bar
        self.layer_bar = QWidget(self)
        self.layer_bar.setStyleSheet("""
            QWidget {
                background-color: #10131E;
                border-top: 1px solid #1E2333;
            }
            QCheckBox {
                color: #CBD5E1;
                font-size: 11px;
                font-weight: 600;
                spacing: 5px;
            }
            QCheckBox::indicator {
                width: 14px;
                height: 14px;
                border-radius: 3px;
                border: 1px solid #475569;
                background-color: #1E293B;
            }
            QCheckBox::indicator:checked {
                background-color: #0284C7;
                border-color: #38BDF8;
            }
        """)
        layer_layout = QHBoxLayout(self.layer_bar)
        layer_layout.setContentsMargins(8, 3, 8, 3)
        layer_layout.setSpacing(8)

        lbl_layer_title = QLabel("LAYERS:")
        lbl_layer_title.setStyleSheet("color: #64748B; font-weight: 700; font-size: 10px; letter-spacing: 0.5px;")
        layer_layout.addWidget(lbl_layer_title)

        self.chk_cut = QCheckBox("Outer")
        self.chk_cut.setChecked(True)
        self.chk_cut.setStyleSheet("QCheckBox { color: #38BDF8; }")
        self.chk_cut.toggled.connect(self._on_cut_toggled)
        layer_layout.addWidget(self.chk_cut)

        self.chk_holes = QCheckBox("Holes")
        self.chk_holes.setChecked(True)
        self.chk_holes.setStyleSheet("QCheckBox { color: #F59E0B; }")
        self.chk_holes.toggled.connect(lambda v: self._set_layer_visible(self._hole_items, v))
        layer_layout.addWidget(self.chk_holes)

        self.chk_up_bends = QCheckBox("Up Bends")
        self.chk_up_bends.setChecked(True)
        self.chk_up_bends.setStyleSheet("QCheckBox { color: #10B981; }")
        self.chk_up_bends.toggled.connect(lambda v: self._set_layer_visible(self._up_bend_items, v))
        layer_layout.addWidget(self.chk_up_bends)

        self.chk_down_bends = QCheckBox("Down Bends")
        self.chk_down_bends.setChecked(True)
        self.chk_down_bends.setStyleSheet("QCheckBox { color: #F43F5E; }")
        self.chk_down_bends.toggled.connect(lambda v: self._set_layer_visible(self._down_bend_items, v))
        layer_layout.addWidget(self.chk_down_bends)

        self.chk_etch_ticks = QCheckBox("Ticks")
        self.chk_etch_ticks.setChecked(True)
        self.chk_etch_ticks.setStyleSheet("QCheckBox { color: #38BDF8; }")
        self.chk_etch_ticks.toggled.connect(lambda v: self._set_layer_visible(self._etch_items, v))
        layer_layout.addWidget(self.chk_etch_ticks)

        self.chk_labels = QCheckBox("Notes")
        self.chk_labels.setChecked(True)
        self.chk_labels.setStyleSheet("QCheckBox { color: #FBBF24; }")
        self.chk_labels.toggled.connect(lambda v: self._set_layer_visible(self._label_items, v))
        layer_layout.addWidget(self.chk_labels)

        self.chk_dims = QCheckBox("Dims")
        self.chk_dims.setChecked(True)
        self.chk_dims.setStyleSheet("QCheckBox { color: #94A3B8; }")
        self.chk_dims.toggled.connect(lambda v: self._set_layer_visible(self._dim_items, v))
        layer_layout.addWidget(self.chk_dims)

        layer_layout.addStretch(1)

        self.lbl_scale = QLabel("Scale: 100%")
        self.lbl_scale.setStyleSheet("color: #64748B; font-size: 10px; font-weight: 600;")
        layer_layout.addWidget(self.lbl_scale)

        layout.addWidget(self.layer_bar, 0)
        self.show_default_state()

    def _on_cut_toggled(self, v: bool):
        self._set_layer_visible(self._outer_items, v)
        self._set_layer_visible(self._part_items, v)

    def _set_layer_visible(self, items: list, visible: bool):
        for it in items:
            it.setVisible(visible)

    def set_mode(self, mode: str = "flat"):
        """Switches bottom layer bar between flat pattern and nesting modes."""
        self._current_mode = mode
        if mode == "nesting":
            self.chk_cut.setText("Parts")
            self.chk_holes.setText("Holes")
            self.chk_labels.setText("Labels")
            self.chk_dims.setText("Dims")
            self.chk_up_bends.setVisible(False)
            self.chk_down_bends.setVisible(False)
            self.chk_etch_ticks.setVisible(False)
        else:
            self.chk_cut.setText("Outer")
            self.chk_holes.setText("Holes")
            self.chk_labels.setText("Notes")
            self.chk_dims.setText("Dims")
            self.chk_up_bends.setVisible(True)
            self.chk_down_bends.setVisible(True)
            self.chk_etch_ticks.setVisible(True)

    def clear(self, show_placeholder=False):
        self.scene.clear()
        self._outer_items.clear()
        self._part_items.clear()
        self._sheet_items.clear()
        self._hole_items.clear()
        self._up_bend_items.clear()
        self._down_bend_items.clear()
        self._etch_items.clear()
        self._label_items.clear()
        self._dim_items.clear()
        if show_placeholder:
            self.show_default_state()

    def show_default_state(self):
        """Displays subtle engineering default overlay when no pattern or nest is loaded."""
        if self._current_mode == "flat":
            title = QGraphicsSimpleTextItem("📐 Flat Pattern Viewport")
            title.setBrush(QBrush(QColor("#475569")))
            title.setFont(QFont("Segoe UI", 13, QFont.Bold))
            title.setPos(-120, -25)
            self.scene.addItem(title)

            sub = QGraphicsSimpleTextItem("Select an unfolded sheet metal part to inspect flat blank")
            sub.setBrush(QBrush(QColor("#334155")))
            sub.setFont(QFont("Segoe UI", 10))
            sub.setPos(-150, 5)
            self.scene.addItem(sub)
        else:
            # Phantom 2500x1250 sheet
            w, h = 2500.0, 1250.0
            sheet_rect = QGraphicsRectItem(0, 0, w, h)
            sheet_rect.setPen(QPen(QColor("#1E293B"), 2.0, Qt.DashLine))
            sheet_rect.setBrush(QBrush(QColor(15, 23, 42, 40)))
            self.scene.addItem(sheet_rect)

            title = QGraphicsSimpleTextItem("🚀 Nesting Canvas (Default 2500 × 1250 mm)")
            title.setBrush(QBrush(QColor("#38BDF8")))
            title.setFont(QFont("Segoe UI", 36, QFont.Bold))
            title.setPos(w / 2.0 - 420, h / 2.0 - 50)
            self.scene.addItem(title)

            sub = QGraphicsSimpleTextItem("Configure stock parameters and click '⚡ Run Quick Nest' or '▶ Continuous Nest'")
            sub.setBrush(QBrush(QColor("#64748B")))
            sub.setFont(QFont("Segoe UI", 22))
            sub.setPos(w / 2.0 - 460, h / 2.0 + 10)
            self.scene.addItem(sub)
            self.fit_view()

    def set_bend_style_config(self, style="dashed", strategy="boundary", length=3.0, offset=0.0, show_annotations=False, tick_length=None, boundary_offset=None, include_bend_lines=True):
        """Updates the bend line visualization style and re-renders the current flat pattern."""
        if tick_length is not None:
            length = tick_length
        if boundary_offset is not None:
            offset = boundary_offset
        self._bend_style = str(style).lower()
        self._tick_strategy = str(strategy).lower()
        self._tick_length = float(length)
        self._boundary_offset = float(offset)
        self._show_annotations = bool(show_annotations)
        self._include_bend_lines = bool(include_bend_lines)
        if self._last_pattern_args:
            b_poly, holes, b_lines, title = self._last_pattern_args
            self.display_flat_pattern(b_poly, holes, b_lines, title=title)

    def fit_view(self):
        items_rect = self.scene.itemsBoundingRect()
        if not items_rect.isEmpty():
            margin = max(items_rect.width(), items_rect.height()) * 0.08
            self.view.fitInView(items_rect.adjusted(-margin, -margin, margin, margin), Qt.KeepAspectRatio)
            # Update scale label
            trans = self.view.transform()
            scale_pct = int(round(trans.m11() * 100))
            self.lbl_scale.setText(f"Scale: {scale_pct}%")

    def rotate_90(self):
        self._current_rotation = (self._current_rotation + 90) % 360
        self.view.rotate(90)
        self.fit_view()

    def zoom_in(self):
        self.view.scale(1.25, 1.25)
        trans = self.view.transform()
        self.lbl_scale.setText(f"Scale: {int(round(trans.m11() * 100))}%")

    def zoom_out(self):
        self.view.scale(1 / 1.25, 1 / 1.25)
        trans = self.view.transform()
        self.lbl_scale.setText(f"Scale: {int(round(trans.m11() * 100))}%")

    def display_flat_pattern(self, boundary_polygon, holes=None, bend_lines=None, title="Flat Pattern", boundary_polygons=None):
        """
        Renders a 2D sheet metal flat pattern:
        - Outer cut boundaries (Cyan) - supports single or multiple parts (assemblies)
        - Inner cut holes (Amber)
        - Up/Down bend lines (Dashed green / Magenta or laser etch ticks)
        - Dimension lines and bounding box text
        """
        self.clear()
        self.set_mode("flat")
        self.view.resetTransform()
        self._current_rotation = 0
        self.lbl_title.setText(title)

        # Resolve polygon list (supports single polygon or list of polygons)
        poly_list = []
        if boundary_polygons:
            poly_list = boundary_polygons
        elif boundary_polygon:
            if len(boundary_polygon) > 0 and isinstance(boundary_polygon[0], (list, tuple)):
                if len(boundary_polygon[0]) > 0 and isinstance(boundary_polygon[0][0], (list, tuple)):
                    poly_list = boundary_polygon
                else:
                    poly_list = [boundary_polygon]
            else:
                poly_list = [boundary_polygon]

        self._last_pattern_args = (poly_list, holes, bend_lines, title)

        if not poly_list:
            self.lbl_dims.setText("")
            return

        # 1. Draw Outer Boundaries (All parts in assembly / multi-body)
        all_xs = []
        all_ys = []
        fill_color = QColor("#0284C7")
        fill_color.setAlpha(30)
        border_pen = QPen(QColor("#38BDF8"), 0.75)
        border_pen.setCapStyle(Qt.RoundCap)
        border_pen.setJoinStyle(Qt.RoundJoin)

        for poly in poly_list:
            if not poly or len(poly) < 3:
                continue
            outer_path = QPainterPath()
            outer_path.moveTo(poly[0][0], -poly[0][1])
            for pt in poly[1:]:
                outer_path.lineTo(pt[0], -pt[1])
            outer_path.closeSubpath()

            body_item = QGraphicsPathItem(outer_path)
            body_item.setBrush(QBrush(fill_color))
            body_item.setPen(border_pen)
            self.scene.addItem(body_item)
            self._outer_items.append(body_item)

            for pt in poly:
                all_xs.append(pt[0])
                all_ys.append(pt[1])

        # Compute outer bounding box across all parts
        if all_xs and all_ys:
            min_x, max_x = min(all_xs), max(all_xs)
            min_y, max_y = min(all_ys), max(all_ys)
            w_mm = max_x - min_x
            h_mm = max_y - min_y
            self.lbl_dims.setText(f"[{w_mm:.1f} × {h_mm:.1f} mm]")
        else:
            min_x = max_x = min_y = max_y = 0.0
            w_mm = h_mm = 0.0
            self.lbl_dims.setText("")

        # 2. Draw Holes as separate items so they can be toggled
        if holes:
            hole_pen = QPen(QColor("#F59E0B"), 0.5)
            hole_pen.setCapStyle(Qt.RoundCap)
            hole_pen.setJoinStyle(Qt.RoundJoin)
            for hole in holes:
                if len(hole) > 2:
                    h_path = QPainterPath()
                    h_path.moveTo(hole[0][0], -hole[0][1])
                    for pt in hole[1:]:
                        h_path.lineTo(pt[0], -pt[1])
                    h_path.closeSubpath()

                    h_item = QGraphicsPathItem(h_path)
                    h_item.setBrush(QBrush(QColor("#0D0F17")))  # Cutout looks hollow
                    h_item.setPen(hole_pen)
                    self.scene.addItem(h_item)
                    self._hole_items.append(h_item)

        # 3. Draw Bend Lines (Full Centerline or Etch Ticks based on config)
        if bend_lines and getattr(self, "_include_bend_lines", True):
            for b in bend_lines:
                p1 = b.get("p1") or b.get("start")
                p2 = b.get("p2") or b.get("end")
                angle = b.get("angle", 90.0)
                direction = str(b.get("direction", "UP")).upper()

                if p1 and p2:
                    is_up = direction == "UP"
                    pen_color = QColor("#10B981") if is_up else QColor("#F43F5E")
                    dx = p2[0] - p1[0]
                    dy = p2[1] - p1[1]
                    L = math.hypot(dx, dy)

                    bend_path = QPainterPath()
                    is_tick_mode = "tick" in self._bend_style

                    if is_tick_mode and L > 1e-4:
                        ux = dx / L
                        uy = dy / L
                        t_len = min(self._tick_length, L / 2.5)
                        pen = QPen(pen_color, 0.8, Qt.SolidLine)
                        pen.setCapStyle(Qt.RoundCap)

                        if self._tick_strategy == "interior":
                            mx = (p1[0] + p2[0]) / 2.0
                            my = (p1[1] + p2[1]) / 2.0
                            sx = mx - ux * (t_len / 2.0)
                            sy = my - uy * (t_len / 2.0)
                            ex = mx + ux * (t_len / 2.0)
                            ey = my + uy * (t_len / 2.0)
                            bend_path.moveTo(sx, -sy)
                            bend_path.lineTo(ex, -ey)
                        else:
                            off = min(self._boundary_offset, L / 4.0)
                            s1x = p1[0] + ux * off
                            s1y = p1[1] + uy * off
                            e1x = s1x + ux * t_len
                            e1y = s1y + uy * t_len
                            bend_path.moveTo(s1x, -s1y)
                            bend_path.lineTo(e1x, -e1y)

                            s2x = p2[0] - ux * off
                            s2y = p2[1] - uy * off
                            e2x = s2x - ux * t_len
                            e2y = s2y - uy * t_len
                            bend_path.moveTo(s2x, -s2y)
                            bend_path.lineTo(e2x, -e2y)
                    else:
                        pen = QPen(pen_color, 0.6, Qt.DashLine)
                        pen.setCapStyle(Qt.RoundCap)
                        bend_path.moveTo(p1[0], -p1[1])
                        bend_path.lineTo(p2[0], -p2[1])

                    bend_item = QGraphicsPathItem(bend_path)
                    bend_item.setPen(pen)
                    self.scene.addItem(bend_item)

                    items_list = [bend_item]

                    if is_tick_mode:
                        self._etch_items.extend(items_list)
                    elif is_up:
                        self._up_bend_items.extend(items_list)
                    else:
                        self._down_bend_items.extend(items_list)

        # 4. Dimension lines (Horizontal & Vertical outer dimensions)
        dim_pen = QPen(QColor("#64748B"), 0.5, Qt.DashDotLine)
        dim_brush = QBrush(QColor("#94A3B8"))

        # Top dimension line
        offset = 15.0
        y_top = -max_y - offset
        dim_top = QPainterPath()
        dim_top.moveTo(min_x, y_top)
        dim_top.lineTo(max_x, y_top)
        # End ticks
        dim_top.moveTo(min_x, y_top - 4)
        dim_top.lineTo(min_x, y_top + 4)
        dim_top.moveTo(max_x, y_top - 4)
        dim_top.lineTo(max_x, y_top + 4)

        item_dim_top = QGraphicsPathItem(dim_top)
        item_dim_top.setPen(dim_pen)
        self.scene.addItem(item_dim_top)

        lbl_top = QGraphicsSimpleTextItem(f"{w_mm:.1f} mm")
        lbl_top.setBrush(dim_brush)
        lbl_top.setFont(QFont("Segoe UI", 9))
        lbl_top.setPos((min_x + max_x) / 2.0 - 25, y_top - 16)
        self.scene.addItem(lbl_top)

        # Right dimension line
        x_right = max_x + offset
        dim_right = QPainterPath()
        dim_right.moveTo(x_right, -min_y)
        dim_right.lineTo(x_right, -max_y)
        # End ticks
        dim_right.moveTo(x_right - 4, -min_y)
        dim_right.lineTo(x_right + 4, -min_y)
        dim_right.moveTo(x_right - 4, -max_y)
        dim_right.lineTo(x_right + 4, -max_y)

        item_dim_right = QGraphicsPathItem(dim_right)
        item_dim_right.setPen(dim_pen)
        self.scene.addItem(item_dim_right)

        lbl_right = QGraphicsSimpleTextItem(f"{h_mm:.1f} mm")
        lbl_right.setBrush(dim_brush)
        lbl_right.setFont(QFont("Segoe UI", 9))
        lbl_right.setPos(x_right + 8, (-min_y + -max_y) / 2.0 - 6)
        self.scene.addItem(lbl_right)

        self._dim_items.extend([item_dim_top, lbl_top, item_dim_right, lbl_right])

        # Respect current checkbox states
        self._set_layer_visible(self._outer_items, self.chk_cut.isChecked())
        self._set_layer_visible(self._hole_items, self.chk_holes.isChecked())
        self._set_layer_visible(self._up_bend_items, self.chk_up_bends.isChecked())
        self._set_layer_visible(self._down_bend_items, self.chk_down_bends.isChecked())
        self._set_layer_visible(self._dim_items, self.chk_dims.isChecked())

        self.fit_view()

    def display_nesting_sheet(self, sheet_width, sheet_height, placements, sheet_idx=1, total_sheets=1, utilization=0.0, remnant=None):
        """
        Renders an optimized nested sheet:
        - Outer raw material sheet boundary (slate border)
        - Nested part polygons with vibrant distinct color palettes
        - Interior holes / cutouts
        - Centered part identifier labels
        - Sheet dimension annotations
        """
        self.clear()
        self.set_mode("nesting")
        self.view.resetTransform()
        self._current_rotation = 0
        self._nestable_parts = []
        self._sheet_width = float(sheet_width)
        self._sheet_height = float(sheet_height)
        self._sheet_margin = 5.0
        self._remnant_items = []

        self.lbl_title.setText(f"Nesting — Sheet {sheet_idx} of {total_sheets}")
        self.lbl_dims.setText(f"[{sheet_width:.0f} × {sheet_height:.0f} mm]  Utilization: {utilization:.1f}%")

        # 1. Sheet Rectangle
        sheet_rect = QGraphicsRectItem(0, -sheet_height, sheet_width, sheet_height)
        sheet_rect.setBrush(QBrush(QColor("#111522")))
        sheet_rect.setPen(QPen(QColor("#475569"), 2.0))
        self.scene.addItem(sheet_rect)
        self._sheet_items.append(sheet_rect)

        # 2. Sheet Dimension Annotations
        dim_pen = QPen(QColor("#64748B"), 1.0, Qt.DashLine)
        dim_brush = QBrush(QColor("#94A3B8"))
        offset = 35.0

        # Top width dimension
        dim_top = QPainterPath()
        dim_top.moveTo(0, -(sheet_height + offset))
        dim_top.lineTo(sheet_width, -(sheet_height + offset))
        dim_top.moveTo(0, -(sheet_height + offset - 8))
        dim_top.lineTo(0, -(sheet_height + offset + 8))
        dim_top.moveTo(sheet_width, -(sheet_height + offset - 8))
        dim_top.lineTo(sheet_width, -(sheet_height + offset + 8))
        item_dim_top = QGraphicsPathItem(dim_top)
        item_dim_top.setPen(dim_pen)
        self.scene.addItem(item_dim_top)

        lbl_top = QGraphicsSimpleTextItem(f"{sheet_width:.0f} mm")
        lbl_top.setBrush(dim_brush)
        lbl_top.setFont(QFont("Segoe UI", 9, QFont.Bold))
        lbl_top.setPos(sheet_width / 2.0 - 25, -(sheet_height + offset + 20))
        self.scene.addItem(lbl_top)

        # Right height dimension
        dim_right = QPainterPath()
        dim_right.moveTo(sheet_width + offset, 0)
        dim_right.lineTo(sheet_width + offset, -sheet_height)
        dim_right.moveTo(sheet_width + offset - 8, 0)
        dim_right.lineTo(sheet_width + offset + 8, 0)
        dim_right.moveTo(sheet_width + offset - 8, -sheet_height)
        dim_right.lineTo(sheet_width + offset + 8, -sheet_height)
        item_dim_right = QGraphicsPathItem(dim_right)
        item_dim_right.setPen(dim_pen)
        self.scene.addItem(item_dim_right)

        lbl_right = QGraphicsSimpleTextItem(f"{sheet_height:.0f} mm")
        lbl_right.setBrush(dim_brush)
        lbl_right.setFont(QFont("Segoe UI", 9, QFont.Bold))
        lbl_right.setPos(sheet_width + offset + 12, -sheet_height / 2.0 - 8)
        self.scene.addItem(lbl_right)

        self._dim_items.extend([item_dim_top, lbl_top, item_dim_right, lbl_right])

        # 3. Interactive Placements (NestablePartItem)
        palette = [
            QColor("#3B82F6"), QColor("#10B981"), QColor("#F59E0B"),
            QColor("#EC4899"), QColor("#8B5CF6"), QColor("#06B6D4"),
            QColor("#F97316"), QColor("#14B8A6")
        ]

        for i, item in enumerate(placements):
            poly = item.get("polygon")
            holes = item.get("holes", [])
            part_id = item.get("part_id", f"Part {i+1}")

            if not poly:
                continue

            path = QPainterPath()
            path.setFillRule(Qt.OddEvenFill)
            path.moveTo(poly[0][0], -poly[0][1])
            for pt in poly[1:]:
                path.lineTo(pt[0], -pt[1])
            path.closeSubpath()

            # Punch out interior cutouts / holes
            for h in holes:
                if len(h) >= 3:
                    path.moveTo(h[0][0], -h[0][1])
                    for pt in h[1:]:
                        path.lineTo(pt[0], -pt[1])
                    path.closeSubpath()

            color = palette[i % len(palette)]
            fill_color = QColor(color)
            fill_color.setAlpha(180)

            path_item = NestablePartItem(path, item, i, self, color)
            path_item.setBrush(QBrush(fill_color))

            self.scene.addItem(path_item)
            self._part_items.append(path_item)
            self._outer_items.append(path_item)
            self._nestable_parts.append(path_item)

            # Separate stroke outline for holes so they can be highlighted/toggled
            h_items = []
            for h in holes:
                if len(h) >= 3:
                    h_path = QPainterPath()
                    h_path.moveTo(h[0][0], -h[0][1])
                    for pt in h[1:]:
                        h_path.lineTo(pt[0], -pt[1])
                    h_path.closeSubpath()
                    h_item = QGraphicsPathItem(h_path)
                    h_item.setPen(QPen(QColor("#F59E0B"), 1.2, Qt.DashLine))
                    self.scene.addItem(h_item)
                    self._hole_items.append(h_item)
                    h_items.append(h_item)
            path_item.hole_items = h_items

            # Center label at centroid of part
            cx = sum(pt[0] for pt in poly) / len(poly)
            cy = sum(pt[1] for pt in poly) / len(poly)
            lbl = QGraphicsSimpleTextItem(str(part_id))
            lbl.setBrush(QBrush(QColor("#FFFFFF")))
            lbl.setFont(QFont("Segoe UI", 8, QFont.Bold))
            lbl.setPos(cx - 15, -cy - 6)
            self.scene.addItem(lbl)
            self._label_items.append(lbl)
            path_item.label_item = lbl

        # 4. Guillotine Remnant Cut Line & Usable Drop Rectangle
        self._render_remnant(remnant)

        # Apply current layer checkbox states
        self._set_layer_visible(self._part_items, self.chk_cut.isChecked())
        self._set_layer_visible(self._outer_items, self.chk_cut.isChecked())
        self._set_layer_visible(self._hole_items, self.chk_holes.isChecked())
        self._set_layer_visible(self._label_items, self.chk_labels.isChecked())
        self._set_layer_visible(self._dim_items, self.chk_dims.isChecked())

        self.fit_view()

    def _render_remnant(self, remnant):
        for it in self._remnant_items:
            if it in self.scene.items():
                self.scene.removeItem(it)
            if it in self._dim_items:
                self._dim_items.remove(it)
        self._remnant_items = []

        if not remnant:
            return

        direction = remnant.get("direction", "vertical")
        cut_x = float(remnant.get("cut_x", 0.0))
        cut_y = float(remnant.get("cut_y", 0.0))
        rem_w = float(remnant.get("width", 0.0))
        rem_h = float(remnant.get("height", 0.0))
        area_m2 = float(remnant.get("area_m2", 0.0))

        if rem_w <= 0.0 or rem_h <= 0.0:
            return

        # Translucent cyan highlight for usable drop area
        rem_drop_rect = QGraphicsRectItem(cut_x, -(cut_y + rem_h), rem_w, rem_h)
        rem_fill = QColor("#06B6D4")
        rem_fill.setAlpha(20)
        rem_drop_rect.setBrush(QBrush(rem_fill))
        rem_drop_rect.setPen(Qt.NoPen)
        self.scene.addItem(rem_drop_rect)

        # High-visibility dashed guillotine cut line
        rem_cut_pen = QPen(QColor("#06B6D4"), 2.0, Qt.DashLine)
        cut_path = QPainterPath()
        if direction == "vertical":
            cut_path.moveTo(cut_x, 0)
            cut_path.lineTo(cut_x, -self._sheet_height)
        else:
            cut_path.moveTo(0, -cut_y)
            cut_path.lineTo(self._sheet_width, -cut_y)

        cut_item = QGraphicsPathItem(cut_path)
        cut_item.setPen(rem_cut_pen)
        self.scene.addItem(cut_item)

        # Remnant Dimension & Area Annotation Label
        lbl_rem = QGraphicsSimpleTextItem(f"✂ Remnant Drop: {rem_w:.0f} × {rem_h:.0f} mm ({area_m2:.2f} m²)")
        lbl_rem.setBrush(QBrush(QColor("#38BDF8")))
        lbl_rem.setFont(QFont("Segoe UI", 9, QFont.Bold))
        if direction == "vertical":
            lbl_rem.setPos(cut_x + 12, -(self._sheet_height / 2.0) - 8)
        else:
            lbl_rem.setPos((self._sheet_width / 2.0) - 80, -cut_y - 20)
        self.scene.addItem(lbl_rem)

        new_items = [rem_drop_rect, cut_item, lbl_rem]
        self._remnant_items.extend(new_items)
        self._dim_items.extend(new_items)
        self._set_layer_visible(new_items, self.chk_dims.isChecked())

    def check_collision(self, item: NestablePartItem) -> bool:
        """Returns True if item violates sheet margins or overlaps any other placed blank."""
        if not item.current_poly_pts or len(item.current_poly_pts) < 3:
            return False

        try:
            sh_poly = SPoly(item.current_poly_pts)
            if not sh_poly.is_valid:
                sh_poly = sh_poly.buffer(0)
        except Exception:
            return True

        # Sheet margin clearance check
        minx, miny, maxx, maxy = sh_poly.bounds
        margin = self._sheet_margin
        if (minx < margin - 1e-3 or miny < margin - 1e-3 or
                maxx > self._sheet_width - margin + 1e-3 or
                maxy > self._sheet_height - margin + 1e-3):
            return True

        # Blank-to-blank overlap clearance check
        for other in self._nestable_parts:
            if other is item or not other.current_poly_pts or len(other.current_poly_pts) < 3:
                continue
            try:
                o_poly = SPoly(other.current_poly_pts)
                if not o_poly.is_valid:
                    o_poly = o_poly.buffer(0)
                if sh_poly.intersects(o_poly):
                    inter = sh_poly.intersection(o_poly)
                    if inter.area > 0.05:
                        return True
            except Exception:
                continue

        return False

    def on_placement_updated(self):
        """Called whenever an operator nudges or rotates a blank collision-free."""
        if not self._nestable_parts:
            return

        total_part_area = 0.0
        max_x = 0.0
        max_y = 0.0
        for item in self._nestable_parts:
            if item.current_poly_pts and len(item.current_poly_pts) >= 3:
                try:
                    p = SPoly(item.current_poly_pts)
                    total_part_area += p.area
                    b = p.bounds
                    max_x = max(max_x, b[2])
                    max_y = max(max_y, b[3])
                except Exception:
                    pass

        sheet_area = max(1.0, self._sheet_width * self._sheet_height)
        utilization = (total_part_area / sheet_area) * 100.0
        self.lbl_dims.setText(f"[{self._sheet_width:.0f} × {self._sheet_height:.0f} mm]  Utilization: {utilization:.1f}%")

        remnant = None
        usable_rem_w = self._sheet_width - (max_x + self._sheet_margin)
        if usable_rem_w >= 200.0:
            rem_area = (usable_rem_w * self._sheet_height) / 1e6
            remnant = {
                "direction": "vertical",
                "cut_x": max_x + self._sheet_margin,
                "cut_y": 0.0,
                "width": usable_rem_w,
                "height": self._sheet_height,
                "area_m2": rem_area
            }
        self._render_remnant(remnant)

        self.placement_changed.emit({
            "utilization": utilization,
            "max_x": max_x,
            "max_y": max_y,
            "remnant": remnant,
            "placements": [it.placement_data for it in self._nestable_parts]
        })
