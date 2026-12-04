"""
CADANEST Solid Edge PathFinder
Left sidebar widget modeled after Siemens Solid Edge PathFinder.
Manages assembly hierarchy, component visibility, sheet metal identification (.psm),
solid bodies (.par), assemblies (.asm), occurrence numbering, live search, and batch flattening.
"""

from PySide6.QtCore import Qt, Signal, QSize, QPoint, QPointF, QVariantAnimation, QEasingCurve
from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QTreeWidget, QTreeWidgetItem,
    QHeaderView, QPushButton, QLabel, QLineEdit, QToolButton,
    QFrame, QMenu, QAbstractItemView, QSizePolicy, QStyle, QStyleOption,
    QGraphicsOpacityEffect
)
from PySide6.QtGui import (
    QColor, QFont, QAction, QIcon, QPixmap, QPainter, QPen, QBrush, QPolygonF
)


def make_pf_vector_icon(icon_type: str) -> QIcon:
    """Generate crisp vector CAD icons for Solid Edge PathFinder."""
    def _draw(color_hex):
        pix = QPixmap(16, 16)
        pix.fill(Qt.transparent)
        p = QPainter(pix)
        p.setRenderHint(QPainter.Antialiasing)
        col = QColor(color_hex)
        pen = QPen(col, 1.2)
        pen.setCapStyle(Qt.RoundCap)
        pen.setJoinStyle(Qt.RoundJoin)
        p.setPen(pen)

        if icon_type == "eye_on":
            # Visible eye (Solid Edge style)
            p.drawArc(1, 4, 14, 8, 0, 180 * 16)
            p.drawArc(1, 4, 14, 8, 180 * 16, 180 * 16)
            p.setBrush(QBrush(col))
            p.drawEllipse(6, 6, 4, 4)
        elif icon_type == "eye_off":
            # Hidden eye with diagonal slash
            pen_muted = QPen(QColor("#475569"), 1.2)
            p.setPen(pen_muted)
            p.drawArc(1, 4, 14, 8, 0, 180 * 16)
            p.drawArc(1, 4, 14, 8, 180 * 16, 180 * 16)
            p.drawLine(3, 13, 13, 3)
        elif icon_type == "psm":
            # Solid Edge Orange Sheet Metal Part (.psm) with folded flange
            pen_b = QPen(QColor("#D97706"), 1.0)
            p.setPen(pen_b)
            p.setBrush(QBrush(QColor("#F59E0B")))
            poly = QPolygonF([
                QPointF(8, 2), QPointF(14, 5), QPointF(14, 11),
                QPointF(8, 14), QPointF(2, 11), QPointF(2, 5)
            ])
            p.drawPolygon(poly)
            p.drawLine(8, 6, 8, 14)
            p.drawLine(8, 6, 14, 5)
            p.drawLine(8, 6, 2, 5)
        elif icon_type == "par":
            # Solid Edge Blue Solid Part (.par)
            pen_s = QPen(QColor("#0284C7"), 1.0)
            p.setPen(pen_s)
            p.setBrush(QBrush(QColor("#0284C7")))
            poly = QPolygonF([
                QPointF(8, 2), QPointF(14, 5), QPointF(14, 11),
                QPointF(8, 14), QPointF(2, 11), QPointF(2, 5)
            ])
            p.drawPolygon(poly)
            p.drawLine(8, 6, 8, 14)
            p.drawLine(8, 6, 14, 5)
            p.drawLine(8, 6, 2, 5)
        elif icon_type == "asm":
            # Solid Edge Cyan Assembly (.asm) multi-block stack
            p.setBrush(QBrush(QColor("#38BDF8")))
            p.setPen(QPen(QColor("#0284C7"), 1.0))
            p.drawRoundedRect(2, 2, 8, 6, 1, 1)
            p.drawRoundedRect(6, 7, 8, 6, 1, 1)
        elif icon_type == "filter":
            # Funnel icon
            poly = QPolygonF([
                QPointF(2, 3), QPointF(14, 3), QPointF(9, 8),
                QPointF(9, 13), QPointF(7, 12), QPointF(7, 8)
            ])
            p.drawPolygon(poly)
        elif icon_type == "pin":
            # Thumbtack / dock pin (pointing down)
            p.drawLine(4, 3, 12, 3)     # top horizontal cap
            p.drawRect(6, 4, 4, 5)       # pin body
            p.drawLine(8, 9, 8, 14)      # needle pointing down
        elif icon_type == "unpin":
            # Thumbtack unpinned (pointing left)
            p.drawLine(13, 4, 13, 12)    # right vertical cap
            p.drawRect(7, 6, 5, 4)       # pin body
            p.drawLine(2, 8, 7, 8)       # needle pointing left

        p.end()
        return pix

    icon = QIcon(_draw("#94A3B8"))
    icon.addPixmap(_draw("#38BDF8"), QIcon.Active, QIcon.On)
    return icon


def abbreviate_material(mat: str) -> str:
    """Returns standard engineering abbreviation for material types."""
    if not mat:
        return ""
    m = mat.strip().lower()
    if "mild steel" in m or m == "ms" or "carbon steel" in m:
        return "MS"
    elif "stainless" in m or m == "ss" or "inox" in m:
        return "SS"
    elif "aluminum" in m or "aluminium" in m or m == "al":
        return "AL"
    elif "galvanized" in m or m == "gi" or "galv" in m:
        return "GI"
    elif "copper" in m or m == "cu":
        return "CU"
    elif "brass" in m or m == "br":
        return "BR"
    elif "crca" in m:
        return "CRCA"
    elif "hot rolled" in m or m == "hr":
        return "HR"
    elif "steel" in m:
        return "ST"
    words = mat.strip().split()
    if len(words) > 1:
        abbr = "".join(w[0] for w in words).upper()
        if len(abbr) <= 4:
            return abbr
    return mat[:4].strip().upper()


class PathFinderTreeItem(QTreeWidgetItem):
    """Tree item storing component metadata and backward-compatible row index."""
    def __init__(self, parent, strings, part_data=None, row_idx=0):
        super().__init__(parent, strings)
        self.part_data = part_data or {}
        self.row_idx = row_idx
        self.is_visible_in_3d = True

    def row(self):
        return self.row_idx


class PartsPanel(QWidget):
    """
    Solid Edge PathFinder sidebar widget.
    Presents hierarchical assembly tree, 3D visibility eye toggles,
    type identification (.psm, .par, .asm), live search, and compact status footer.
    Supports collapsing into a 36px dock rail.
    """
    part_selected = Signal(int)
    part_visibility_toggled = Signal(dict, bool)
    parts_changed = Signal()
    import_requested = Signal()
    batch_unfold_requested = Signal()
    collapse_toggled = Signal(bool)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAttribute(Qt.WA_StyledBackground, True)
        self._parts = []
        self._type_filter = "ALL"
        self._active_part = None
        self._assembly_filename = "Assembly"
        self.is_collapsed = False
        self.setMinimumWidth(280)
        self._init_ui()

    def minimumSizeHint(self):
        return QSize(280, 150)

    def sizeHint(self):
        return QSize(300, 600)

    def paintEvent(self, event):
        opt = QStyleOption()
        opt.initFrom(self)
        p = QPainter(self)
        self.style().drawPrimitive(QStyle.PE_Widget, opt, p, self)
        p.end()
        super().paintEvent(event)

    def _init_ui(self):
        self.setObjectName("partsPanelWidget")
        self.setStyleSheet("""
            QWidget#partsPanelWidget {
                background-color: #0A0D14;
                border-right: 1px solid #1E2538;
            }
        """)

        root_layout = QVBoxLayout(self)
        root_layout.setContentsMargins(0, 0, 0, 0)
        root_layout.setSpacing(0)

        # ── Header: Solid Edge PathFinder Title & Upward Collapse Toggle ─────
        self.header_widget = QWidget()
        self.header_widget.setObjectName("pfHeaderWidget")
        self.header_widget.setFixedHeight(30)
        self.header_widget.setStyleSheet("QWidget#pfHeaderWidget { background-color: #101522; border-bottom: 1px solid #1E2538; padding: 0 4px; }")
        header_layout = QHBoxLayout(self.header_widget)
        header_layout.setContentsMargins(4, 0, 4, 0)
        header_layout.setSpacing(6)

        lbl_icon = QLabel()
        lbl_icon.setPixmap(make_pf_vector_icon("asm").pixmap(14, 14))
        header_layout.addWidget(lbl_icon)

        lbl_title = QLabel("PathFinder")
        lbl_title.setStyleSheet("font-weight: 700; color: #E2E8F0; font-size: 11px; letter-spacing: 0.3px;")
        header_layout.addWidget(lbl_title)

        header_layout.addStretch(1)

        self.lbl_count = QLabel("0 components")
        self.lbl_count.setStyleSheet("color: #64748B; font-size: 10px; font-weight: 600;")
        header_layout.addWidget(self.lbl_count)

        self.btn_collapse = QToolButton()
        self.btn_collapse.setIcon(make_pf_vector_icon("pin"))
        self.btn_collapse.setIconSize(QSize(12, 12))
        self.btn_collapse.setToolTip("Collapse PathFinder Upward (Ctrl+B)")
        self.btn_collapse.setStyleSheet("""
            QToolButton {
                background: transparent;
                border: none;
                padding: 3px;
                border-radius: 3px;
            }
            QToolButton:hover {
                background-color: #1E2638;
            }
        """)
        self.btn_collapse.setCursor(Qt.PointingHandCursor)
        self.btn_collapse.clicked.connect(self.toggle_collapsed)
        header_layout.addWidget(self.btn_collapse)

        self.header_widget.setCursor(Qt.PointingHandCursor)
        self.header_widget.setToolTip("Click to collapse/dock PathFinder (Ctrl+B)")
        self.header_widget.mousePressEvent = self._on_header_mouse_press
        root_layout.addWidget(self.header_widget, 0)
        root_layout.setAlignment(self.header_widget, Qt.AlignTop)

        # ── Body: Search, Tree, and Bottom Actions (collapses upward) ─────────
        self.body_container = QWidget()
        body_layout = QVBoxLayout(self.body_container)
        body_layout.setContentsMargins(4, 4, 4, 4)
        body_layout.setSpacing(4)

        # ── Search & Filter Toolbar: "Type to find components" ────────────────
        search_bar_widget = QWidget()
        search_bar_widget.setFixedHeight(30)
        sb_layout = QHBoxLayout(search_bar_widget)
        sb_layout.setContentsMargins(2, 0, 2, 0)
        sb_layout.setSpacing(4)

        # Filter dropdown button [🔻]
        self.btn_filter = QToolButton()
        self.btn_filter.setIcon(make_pf_vector_icon("filter"))
        self.btn_filter.setIconSize(QSize(13, 13))
        self.btn_filter.setToolTip("Filter by Component Type")
        self.btn_filter.setPopupMode(QToolButton.InstantPopup)
        self.btn_filter.setStyleSheet("""
            QToolButton {
                background: #141A29;
                border: 1px solid #232B3E;
                border-radius: 4px;
                padding: 3px 6px;
            }
            QToolButton:hover {
                background: #1E2638;
                border-color: #38BDF8;
            }
            QToolButton::menu-indicator { image: none; width: 0px; }
        """)

        filter_menu = QMenu(self)
        filter_menu.setStyleSheet("""
            QMenu { background-color: #141A29; color: #E2E8F0; border: 1px solid #232B3E; padding: 4px; font-size: 11px; }
            QMenu::item { padding: 4px 16px; border-radius: 4px; }
            QMenu::item:selected { background-color: #0284C7; color: #FFFFFF; }
        """)
        act_all = filter_menu.addAction("✓ All Components")
        act_all.triggered.connect(lambda: self._set_type_filter("ALL"))
        act_psm = filter_menu.addAction("🔶 Sheet Metal (.psm)")
        act_psm.triggered.connect(lambda: self._set_type_filter("PSM"))
        act_par = filter_menu.addAction("🔷 Solid Parts (.par)")
        act_par.triggered.connect(lambda: self._set_type_filter("PAR"))
        act_asm = filter_menu.addAction("📦 Assemblies (.asm)")
        act_asm.triggered.connect(lambda: self._set_type_filter("ASM"))
        self.btn_filter.setMenu(filter_menu)
        sb_layout.addWidget(self.btn_filter)

        # Live search input
        self.search_bar = QLineEdit()
        self.search_bar.setPlaceholderText("Type to find components...")
        self.search_bar.setFixedHeight(24)
        self.search_bar.setStyleSheet("""
            QLineEdit {
                background: #141A29;
                color: #E2E8F0;
                font-size: 11px;
                padding: 0 8px;
                border: 1px solid #232B3E;
                border-radius: 4px;
            }
            QLineEdit:focus {
                border: 1px solid #0284C7;
                background: #161D2C;
            }
        """)
        self.search_bar.textChanged.connect(self._apply_search_filter)
        sb_layout.addWidget(self.search_bar, 1)

        body_layout.addWidget(search_bar_widget)

        # ── Tree Widget: PathFinder Hierarchy & Visibility ───────────────────
        self.tree = QTreeWidget()
        self.tree.setObjectName("pathFinderTree")
        self.tree.setColumnCount(2)
        self.tree.setHeaderHidden(True)
        self.tree.setRootIsDecorated(True)
        self.tree.setIndentation(16)
        self.tree.setAnimated(True)
        self.tree.setTreePosition(0)  # Column 0 holds tree hierarchy (arrow + indentation + CAD icon)
        self.tree.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.tree.setAllColumnsShowFocus(True)
        self.tree.setSelectionMode(QAbstractItemView.SingleSelection)
        self.tree.setContextMenuPolicy(Qt.CustomContextMenu)
        self.tree.customContextMenuRequested.connect(self._show_context_menu)
        self.tree.itemClicked.connect(self._on_item_clicked)
        self.tree.itemSelectionChanged.connect(self._on_tree_selection_changed)

        header = self.tree.header()
        header.setStretchLastSection(False)
        header.setMinimumSectionSize(20)
        header.setSectionResizeMode(0, QHeaderView.Stretch)  # Column 0: Tree Hierarchy + CAD Icon + Name
        header.setSectionResizeMode(1, QHeaderView.Fixed)    # Column 1: Material Type Abbreviation (MS, SS, AL)
        self.tree.setColumnWidth(1, 40)

        self.tree.setStyleSheet("""
            QTreeWidget#pathFinderTree {
                background-color: #0E121D;
                border: 1px solid #1E2538;
                border-radius: 4px;
                color: #E2E8F0;
                font-size: 11px;
                outline: none;
            }
            QTreeWidget#pathFinderTree::item {
                padding: 3px 2px;
                border-radius: 4px;
                margin: 1px 0;
                border: none;
            }
            QTreeWidget#pathFinderTree::item:hover {
                background-color: #141A29;
                color: #38BDF8;
            }
            QTreeWidget#pathFinderTree::item:selected {
                background-color: #0284C7;
                color: #FFFFFF;
                font-weight: 600;
                border: none;
            }
        """)
        body_layout.addWidget(self.tree, 1)

        # Compatibility shim for main_window legacy references
        self.table = self.tree

        # ── Bottom Status & Action Bar (Solid Edge Style) ───────────────────
        self.bottom_container = QWidget()
        self.bottom_container.setStyleSheet("background-color: #101522; border: 1px solid #1E2538; border-radius: 4px; padding: 2px;")
        bc_layout = QVBoxLayout(self.bottom_container)
        bc_layout.setContentsMargins(6, 4, 6, 4)
        bc_layout.setSpacing(4)

        # Status text line (Solid Edge style)
        self.lbl_status_line = QLabel("No top level part selected.")
        self.lbl_status_line.setStyleSheet("color: #94A3B8; font-size: 10.5px; font-weight: 500;")
        bc_layout.addWidget(self.lbl_status_line)

        # Action Buttons Row: Compact + Import and Flatten All
        actions_row = QHBoxLayout()
        actions_row.setSpacing(4)

        self.btn_import = QPushButton("+ Import")
        self.btn_import.setToolTip("Import CAD Model or Drawings (Ctrl+O)")
        self.btn_import.setFixedHeight(26)
        self.btn_import.setStyleSheet("""
            QPushButton {
                background: #1E2638;
                color: #CBD5E1;
                font-size: 11px;
                font-weight: 600;
                padding: 0 10px;
                border: 1px solid #334155;
                border-radius: 4px;
            }
            QPushButton:hover {
                background: #2A3449;
                color: #FFFFFF;
                border-color: #38BDF8;
            }
        """)
        self.btn_import.clicked.connect(self.import_requested.emit)
        actions_row.addWidget(self.btn_import)

        self.btn_batch_flatten = QPushButton("⚡ Flatten All")
        self.btn_batch_flatten.setToolTip("Flatten All Sheet Metal Parts in Assembly (Ctrl+U)")
        self.btn_batch_flatten.setFixedHeight(26)
        self.btn_batch_flatten.setStyleSheet("""
            QPushButton {
                background: #0284C7;
                color: #FFFFFF;
                font-size: 11px;
                font-weight: 700;
                padding: 0 12px;
                border: 1px solid #38BDF8;
                border-radius: 4px;
            }
            QPushButton:hover {
                background: #0369A1;
                border-color: #7DD3FC;
            }
            QPushButton:disabled {
                background: #161B26;
                color: #64748B;
                border-color: #232936;
            }
        """)
        self.btn_batch_flatten.clicked.connect(self.batch_unfold_requested.emit)
        actions_row.addWidget(self.btn_batch_flatten, 1)

        bc_layout.addLayout(actions_row)
        body_layout.addWidget(self.bottom_container)

        root_layout.addWidget(self.body_container, 1)

    # ── Component Loading & Tree Building ────────────────────────────────────
    def add_part(self, part_data: dict, refresh: bool = True, emit_signal: bool = True):
        """Adds a component part to the project parts list."""
        self._parts.append(part_data)
        if refresh:
            self.refresh_all_parts_display()
        if emit_signal:
            self.parts_changed.emit()

    def add_parts(self, parts_list: list, emit_signal: bool = True):
        """Adds multiple parts in batch, updating tree and emitting once."""
        if not parts_list:
            return
        self._parts.extend(parts_list)
        self.refresh_all_parts_display()
        if emit_signal:
            self.parts_changed.emit()

    def clear_parts(self):
        """Clears all parts and resets the tree."""
        self._parts.clear()
        self.tree.clear()
        self._active_part = None
        self.lbl_count.setText("0 components")
        self.lbl_status_line.setText("No top level part selected.")
        self.parts_changed.emit()

    def clear_all(self):
        self.clear_parts()

    def get_parts(self) -> list:
        return self._parts

    def get_selected_part(self) -> dict:
        curr = self.tree.currentItem()
        if curr and hasattr(curr, "part_data"):
            return curr.part_data
        return None

    def refresh_all_parts_display(self):
        """Reconstructs the Solid Edge PathFinder tree hierarchy supporting multiple assemblies."""
        self.tree.clear()

        if not self._parts:
            self.lbl_count.setText("0 components")
            self.lbl_status_line.setText("No components loaded.")
            self.btn_batch_flatten.setEnabled(False)
            return

        # 1. Identify distinct assemblies
        explicit_asm_parts = [p for p in self._parts if p.get("is_assembly") or p.get("part_type") == "ASM"]
        parent_asm_names = []
        for p in self._parts:
            p_asm = p.get("parent_assembly")
            if p_asm and p_asm not in parent_asm_names:
                parent_asm_names.append(p_asm)

        assemblies = []
        seen_asm_names = set()

        for ap in explicit_asm_parts:
            aname = ap.get("name", "Assembly")
            assemblies.append((aname, ap))
            seen_asm_names.add(aname)

        for p_asm in parent_asm_names:
            if p_asm not in seen_asm_names:
                assemblies.append((p_asm, {"name": p_asm, "is_assembly": True, "part_type": "ASM"}))
                seen_asm_names.add(p_asm)

        sheet_parts = [p for p in self._parts if p.get("is_sheet_metal") or p.get("part_type") == "PSM"]

        # If no assemblies detected, create fallback root assembly
        if not assemblies and self._parts:
            def_name = self._assembly_filename or "Assembly.asm"
            if not def_name.endswith((".asm", ".step", ".stp", ".sldasm")):
                def_name += ".asm"
            assemblies.append((def_name, {"name": def_name, "is_assembly": True, "part_type": "ASM"}))
            seen_asm_names.add(def_name)

        # 2. Build assembly root nodes
        asm_items = {}
        for asm_name, asm_part in assemblies:
            asm_idx = -1
            if asm_part and asm_part in self._parts:
                asm_idx = self._parts.index(asm_part)

            display_title = asm_name
            if not display_title.endswith((".asm", ".step", ".stp", ".sldasm")):
                display_title += ".asm"

            asm_item = PathFinderTreeItem(
                self.tree,
                [display_title, ""],
                part_data=asm_part or {"name": asm_name, "is_assembly": True},
                row_idx=asm_idx
            )
            asm_item.setIcon(0, make_pf_vector_icon("asm"))
            font_root = QFont()
            font_root.setBold(True)
            asm_item.setFont(0, font_root)
            asm_item.setForeground(0, QColor("#E2E8F0"))
            asm_item.setExpanded(True)
            asm_items[asm_name] = asm_item

            # Compact red delete button on assembly root row
            btn_del = QToolButton()
            btn_del.setText("✕")
            btn_del.setToolTip(f"Delete assembly '{display_title}' and all its parts")
            btn_del.setFixedSize(22, 18)
            btn_del.setCursor(Qt.PointingHandCursor)
            btn_del.setStyleSheet("""
                QToolButton {
                    background: rgba(239, 68, 68, 0.15);
                    color: #F87171;
                    border: 1px solid rgba(239, 68, 68, 0.3);
                    border-radius: 3px;
                    font-size: 11px;
                    font-weight: bold;
                    padding: 0;
                }
                QToolButton:hover {
                    background: #DC2626;
                    color: #FFFFFF;
                    border-color: #EF4444;
                }
            """)
            btn_del.clicked.connect(lambda _, a_name=asm_name, item=asm_item: self._remove_assembly(a_name, item))

            del_container = QWidget()
            del_container.setStyleSheet("background: transparent;")
            del_lay = QHBoxLayout(del_container)
            del_lay.setContentsMargins(0, 0, 0, 0)
            del_lay.setAlignment(Qt.AlignCenter)
            del_lay.addWidget(btn_del)
            self.tree.setItemWidget(asm_item, 1, del_container)

        # 3. Add components under their respective assembly
        occ_counts_by_asm = {}

        for idx, p in enumerate(self._parts):
            is_asm = bool(p.get("is_assembly") or p.get("part_type") == "ASM")
            if is_asm:
                continue

            raw_name = p.get("name", f"Component_{idx+1}")
            is_sheet = bool(p.get("is_sheet_metal") or p.get("part_type") == "PSM")
            parent_asm = p.get("parent_assembly")

            if parent_asm and parent_asm in asm_items:
                target_parent = asm_items[parent_asm]
            elif len(asm_items) == 1:
                target_parent = list(asm_items.values())[0]
            else:
                target_parent = self.tree

            base_clean = raw_name.split(":")[0]
            ext = ".psm" if is_sheet else ".par"
            if not base_clean.endswith((".psm", ".par", ".dxf", ".step", ".stp")):
                base_clean += ext

            asm_key = parent_asm or "root"
            if asm_key not in occ_counts_by_asm:
                occ_counts_by_asm[asm_key] = {}
            occ_idx = occ_counts_by_asm[asm_key].get(base_clean, 0) + 1
            occ_counts_by_asm[asm_key][base_clean] = occ_idx
            display_name = f"{base_clean}:{occ_idx}"

            thk = p.get("thickness", 0.0)
            meta_str = f" ({thk:.1f}mm)" if thk > 0 else ""

            status_tag = " [✓ Flat]" if p.get("flat_pattern") else ""
            full_label = f"{display_name}{meta_str}{status_tag}".strip()
            full_label = " ".join(full_label.split())

            mat_raw = p.get("material", "")
            mat_abbr = abbreviate_material(mat_raw)

            child_item = PathFinderTreeItem(
                target_parent,
                [full_label, mat_abbr],
                part_data=p,
                row_idx=idx
            )
            cad_icon = make_pf_vector_icon("psm" if is_sheet else "par")
            child_item.setIcon(0, cad_icon)

            child_item.setTextAlignment(1, Qt.AlignCenter)
            child_item.setForeground(1, QColor("#94A3B8"))
            if mat_raw:
                child_item.setToolTip(1, f"Material: {mat_raw}")

            if p.get("flat_pattern"):
                child_item.setForeground(0, QColor("#34D399"))

        # Update telemetry and buttons
        total_comp = len([p for p in self._parts if not (p.get("is_assembly") or p.get("part_type") == "ASM")])
        num_sheet = len(sheet_parts)
        num_asms = len(assemblies)
        if num_asms > 1:
            self.lbl_count.setText(f"{num_asms} assemblies, {total_comp} parts")
        else:
            self.lbl_count.setText(f"{total_comp} components")

        if num_sheet > 0:
            thk_sample = sheet_parts[0].get("thickness", 2.0)
            mat_sample = sheet_parts[0].get("material", "Steel")
            self.lbl_status_line.setText(f"{num_sheet} Sheet Metal Parts ({thk_sample:.1f}mm {mat_sample})")
            self.btn_batch_flatten.setEnabled(True)
            self.btn_batch_flatten.setText(f"⚡ Flatten All ({num_sheet})")
        else:
            self.lbl_status_line.setText(f"{total_comp} Components Loaded")
            self.btn_batch_flatten.setEnabled(False)
            self.btn_batch_flatten.setText("⚡ Flatten All")

        self._apply_filters()

    # ── Selection & Visibility Toggling ──────────────────────────────────────
    def _on_item_clicked(self, item, column):
        if not item or not hasattr(item, "part_data"):
            return
        row_idx = getattr(item, "row_idx", 0)
        if row_idx >= 0:
            self.part_selected.emit(row_idx)

    def _on_tree_selection_changed(self):
        curr = self.tree.currentItem()
        if curr and hasattr(curr, "part_data"):
            part = curr.part_data
            self._active_part = part
            pname = part.get("name", "Component")
            thk = part.get("thickness", 0.0)
            mat = part.get("material", "Steel")
            if part.get("is_assembly"):
                self.lbl_status_line.setText(f"Assembly: {pname}")
            elif thk > 0:
                self.lbl_status_line.setText(f"{pname} — {thk:.1f}mm {mat}")
            else:
                self.lbl_status_line.setText(f"{pname}")
            row_idx = getattr(curr, "row_idx", 0)
            if row_idx >= 0:
                self.part_selected.emit(row_idx)

    def select_part(self, part_data, block_signals=False):
        """Selects a specific part item in the PathFinder tree across all assemblies."""
        if not part_data:
            return
        target_id = part_data.get("id") if isinstance(part_data, dict) else None
        target_name = part_data.get("name") if isinstance(part_data, dict) else str(part_data)

        def _search_item(item):
            cp = getattr(item, "part_data", {})
            if (target_id and cp.get("id") == target_id) or (target_name and cp.get("name") == target_name):
                return item
            for i in range(item.childCount()):
                res = _search_item(item.child(i))
                if res:
                    return res
            return None

        found = None
        for i in range(self.tree.topLevelItemCount()):
            found = _search_item(self.tree.topLevelItem(i))
            if found:
                break

        if found:
            if block_signals:
                self.tree.blockSignals(True)
            self.tree.setCurrentItem(found)
            if block_signals:
                self.tree.blockSignals(False)

    def select_assembly_part(self, block_signals=False):
        """Selects the root assembly item."""
        if self.tree.topLevelItemCount() > 0:
            root = self.tree.topLevelItem(0)
            if block_signals:
                self.tree.blockSignals(True)
            self.tree.setCurrentItem(root)
            if block_signals:
                self.tree.blockSignals(False)

    def select_first_component_part(self):
        """Selects the first component part in the tree across assemblies."""
        for i in range(self.tree.topLevelItemCount()):
            top = self.tree.topLevelItem(i)
            if top.childCount() > 0:
                self.tree.setCurrentItem(top.child(0))
                return
            p = getattr(top, "part_data", {})
            if not (p.get("is_assembly") or p.get("part_type") == "ASM"):
                self.tree.setCurrentItem(top)
                return

    def update_part_status(self, part_id_or_row, pattern=None):
        """Updates part status badge when unfolded across all assemblies."""
        def _match_and_update(item):
            cp = getattr(item, "part_data", {})
            matched = False
            if isinstance(part_id_or_row, int):
                if getattr(item, "row_idx", -1) == part_id_or_row:
                    matched = True
            else:
                if cp.get("id") == part_id_or_row or cp.get("name") == str(part_id_or_row):
                    matched = True

            if matched:
                cur_text = item.text(0)
                if "[Sheet]" in cur_text:
                    cur_text = cur_text.replace("[Sheet]", "[✓ Flat]")
                elif "[✓ Flat]" not in cur_text:
                    cur_text += "  [✓ Flat]"
                item.setText(0, cur_text)
                item.setForeground(0, QColor("#34D399"))
                return True

            for c_idx in range(item.childCount()):
                if _match_and_update(item.child(c_idx)):
                    return True
            return False

        for i in range(self.tree.topLevelItemCount()):
            if _match_and_update(self.tree.topLevelItem(i)):
                break

    # ── Search & Type Filtering ──────────────────────────────────────────────
    def _set_type_filter(self, filter_type: str):
        self._type_filter = filter_type
        self._apply_filters()

    def _apply_search_filter(self, text: str):
        self._apply_filters()

    def _apply_filters(self):
        query = self.search_bar.text().strip().lower()
        visible_count = 0
        total_items = 0

        for i in range(self.tree.topLevelItemCount()):
            top_item = self.tree.topLevelItem(i)
            top_p = getattr(top_item, "part_data", {})
            top_name = top_p.get("name", "").lower()

            if top_item.childCount() > 0:
                child_visible_count = 0
                for c in range(top_item.childCount()):
                    child = top_item.child(c)
                    p = getattr(child, "part_data", {})
                    pname = p.get("name", "").lower()
                    is_sheet = bool(p.get("is_sheet_metal") or p.get("part_type") == "PSM")
                    is_asm = bool(p.get("is_assembly") or p.get("part_type") == "ASM")

                    type_match = True
                    if self._type_filter == "PSM" and not is_sheet:
                        type_match = False
                    elif self._type_filter == "PAR" and (is_sheet or is_asm):
                        type_match = False
                    elif self._type_filter == "ASM" and not is_asm:
                        type_match = False

                    mat_name = p.get("material", "").lower()
                    mat_abbr_str = abbreviate_material(p.get("material", "")).lower()
                    search_match = (query in pname or query in mat_name or query in mat_abbr_str) if query else True
                    should_show = type_match and search_match
                    child.setHidden(not should_show)
                    total_items += 1
                    if should_show:
                        child_visible_count += 1
                        visible_count += 1

                top_match = (query in top_name) if query else True
                top_item.setHidden(child_visible_count == 0 and not top_match)
            else:
                is_sheet = bool(top_p.get("is_sheet_metal") or top_p.get("part_type") == "PSM")
                is_asm = bool(top_p.get("is_assembly") or top_p.get("part_type") == "ASM")
                type_match = True
                if self._type_filter == "PSM" and not is_sheet:
                    type_match = False
                elif self._type_filter == "PAR" and (is_sheet or is_asm):
                    type_match = False
                elif self._type_filter == "ASM" and not is_asm:
                    type_match = False

                top_mat = top_p.get("material", "").lower()
                top_mat_abbr = abbreviate_material(top_p.get("material", "")).lower()
                search_match = (query in top_name or query in top_mat or query in top_mat_abbr) if query else True
                should_show = type_match and search_match
                top_item.setHidden(not should_show)
                total_items += 1
                if should_show:
                    visible_count += 1

        self.lbl_count.setText(f"{visible_count} of {total_items}")

    # ── Sorting & Context Menu ───────────────────────────────────────────────
    def sort_parts(self, criterion: str):
        """Sorts components list and rebuilds tree."""
        if criterion == "hierarchy":
            self._parts.sort(key=lambda x: (
                x.get("parent_assembly") or (x.get("name") if (x.get("is_assembly") or x.get("part_type") == "ASM") else ""),
                0 if (x.get("is_assembly") or x.get("part_type") == "ASM") else 1,
                0 if (x.get("is_sheet_metal") or x.get("part_type") == "PSM") else 1,
                x.get("name", "").lower()
            ))
        elif criterion == "name_asc":
            self._parts.sort(key=lambda x: x.get("name", "").lower())
        elif criterion == "thk_desc":
            self._parts.sort(key=lambda x: x.get("thickness", 0.0), reverse=True)
        elif criterion == "bends_desc":
            self._parts.sort(key=lambda x: x.get("bend_count", 0), reverse=True)
        self.refresh_all_parts_display()

    def _show_context_menu(self, pos: QPoint):
        item = self.tree.itemAt(pos)
        if not item or not hasattr(item, "part_data"):
            return
        part = item.part_data
        menu = QMenu(self)
        menu.setStyleSheet("""
            QMenu { background-color: #141A29; color: #E2E8F0; border: 1px solid #232B3E; padding: 4px; font-size: 11px; }
            QMenu::item { padding: 5px 20px; border-radius: 4px; }
            QMenu::item:selected { background-color: #0284C7; color: #FFFFFF; }
        """)

        act_vis = menu.addAction("👁 Toggle 3D Visibility")
        act_vis.triggered.connect(lambda: self._toggle_item_visibility(item))

        if part.get("is_sheet_metal") or part.get("part_type") == "PSM":
            act_flat = menu.addAction("⚡ Flatten Sheet Metal Part")
            act_flat.triggered.connect(lambda: self.batch_unfold_requested.emit())

        menu.addSeparator()
        act_rem = menu.addAction("🗑 Remove from Project")
        act_rem.triggered.connect(self.remove_selected)

        menu.exec(self.tree.mapToGlobal(pos))

    def _toggle_item_visibility(self, item):
        if not item or not hasattr(item, "part_data"):
            return
        current_vis = getattr(item, "is_visible_in_3d", True)
        new_vis = not current_vis
        item.is_visible_in_3d = new_vis

        if item.childCount() > 0:
            for c in range(item.childCount()):
                ch = item.child(c)
                ch.is_visible_in_3d = new_vis
                if hasattr(ch, "part_data"):
                    self.part_visibility_toggled.emit(ch.part_data, new_vis)

        self.part_visibility_toggled.emit(item.part_data, new_vis)

    def remove_selected(self):
        curr = self.tree.currentItem()
        if curr and hasattr(curr, "part_data"):
            part = curr.part_data
            if part in self._parts:
                self._parts.remove(part)
                self.refresh_all_parts_display()
                self.parts_changed.emit()

    def _remove_assembly(self, asm_name: str, asm_item: QTreeWidgetItem = None):
        """Removes the entire assembly and all its child components from the project."""
        to_remove_ids = set()
        to_remove_names = {asm_name}

        if asm_item:
            if hasattr(asm_item, "part_data") and asm_item.part_data:
                to_remove_ids.add(id(asm_item.part_data))
                if asm_item.part_data.get("name"):
                    to_remove_names.add(asm_item.part_data["name"])

            for c in range(asm_item.childCount()):
                ch = asm_item.child(c)
                if hasattr(ch, "part_data") and ch.part_data:
                    to_remove_ids.add(id(ch.part_data))
                    if ch.part_data.get("name"):
                        to_remove_names.add(ch.part_data["name"])

        # Filter out master assembly and all its child components
        self._parts = [
            p for p in self._parts
            if id(p) not in to_remove_ids
            and p.get("parent_assembly") != asm_name
            and p.get("parent_assembly") not in to_remove_names
            and not (p.get("is_assembly") and p.get("name") in to_remove_names)
        ]

        self.refresh_all_parts_display()
        self.parts_changed.emit()

    # ── Collapsing / Docking ─────────────────────────────────────────────────
    def _on_header_mouse_press(self, event):
        if event.button() == Qt.LeftButton:
            self.toggle_collapsed()
            event.accept()
            return
        super().mousePressEvent(event)

    def set_collapsed(self, collapsed: bool, animated: bool = True):
        if self.is_collapsed == collapsed:
            return
        self.is_collapsed = collapsed

        if collapsed:
            self.btn_collapse.setIcon(make_pf_vector_icon("unpin"))
            self.btn_collapse.setToolTip("Dock PathFinder (Ctrl+B)")
        else:
            self.btn_collapse.setIcon(make_pf_vector_icon("pin"))
            self.btn_collapse.setToolTip("Collapse PathFinder Upward (Ctrl+B)")
        self.header_widget.setCursor(Qt.PointingHandCursor)
        self.btn_collapse.setCursor(Qt.PointingHandCursor)

        if not animated:
            self.body_container.setVisible(not collapsed)
            self.collapse_toggled.emit(collapsed)
            return

        # Stop any active animation
        if hasattr(self, "_collapse_anim") and self._collapse_anim:
            self._collapse_anim.stop()

        eff = getattr(self.body_container, "_eff", None)
        if not eff:
            eff = QGraphicsOpacityEffect(self.body_container)
            self.body_container.setGraphicsEffect(eff)
            self.body_container._eff = eff

        h0 = max(200, self.body_container.height())

        if collapsed:
            anim = QVariantAnimation(self)
            anim.setDuration(160)
            anim.setStartValue(1.0)
            anim.setEndValue(0.0)
            anim.setEasingCurve(QEasingCurve.OutCubic)

            def on_collapse_step(v):
                eff.setOpacity(v)
                self.body_container.setMaximumHeight(max(0, int(h0 * v)))

            def on_collapse_done():
                self.body_container.setVisible(False)
                self.body_container.setMaximumHeight(16777215)
                eff.setOpacity(1.0)
                self.collapse_toggled.emit(True)

            anim.valueChanged.connect(on_collapse_step)
            anim.finished.connect(on_collapse_done)
            self._collapse_anim = anim
            anim.start()
        else:
            self.body_container.setVisible(True)
            eff.setOpacity(0.0)
            self.body_container.setMaximumHeight(0)
            self.collapse_toggled.emit(False)

            anim = QVariantAnimation(self)
            anim.setDuration(160)
            anim.setStartValue(0.0)
            anim.setEndValue(1.0)
            anim.setEasingCurve(QEasingCurve.OutCubic)

            def on_expand_step(v):
                eff.setOpacity(v)
                self.body_container.setMaximumHeight(int(h0 * v))

            def on_expand_done():
                self.body_container.setMaximumHeight(16777215)
                eff.setOpacity(1.0)

            anim.valueChanged.connect(on_expand_step)
            anim.finished.connect(on_expand_done)
            self._collapse_anim = anim
            anim.start()

    def toggle_collapsed(self):
        self.set_collapsed(not self.is_collapsed)


class TabBarPathFinderWidget(QWidget):
    """
    Sleek CAD corner widget placed directly in the tab bar (left of tabs) when PathFinder is collapsed.
    Keeps PathFinder controls in the same top bar at the exact same width as the expanded panel,
    ensuring other tabs (3D Model, Flat Pattern, etc.) never shift left or right.
    Clicking anywhere or clicking the pin button re-docks PathFinder smoothly.
    """
    dock_requested = Signal()

    def __init__(self, parent=None, default_width=284):
        super().__init__(parent)
        self._target_width = default_width
        self.setFixedHeight(30)
        self.setCursor(Qt.PointingHandCursor)
        self.setToolTip("Click to dock PathFinder (Ctrl+B)")
        self.setStyleSheet("""
            QWidget#tabBarPfWidget {
                background-color: #101522;
                border-bottom: 1px solid #1E2538;
                border-right: 1px solid #1E2538;
                padding: 0 4px;
            }
        """)
        self.setObjectName("tabBarPfWidget")

        self.layout_header = QHBoxLayout(self)
        self.layout_header.setContentsMargins(4, 0, 4, 0)
        self.layout_header.setSpacing(6)

        lbl_icon = QLabel()
        lbl_icon.setPixmap(make_pf_vector_icon("asm").pixmap(14, 14))
        lbl_icon.setStyleSheet("background: transparent; border: none;")
        self.layout_header.addWidget(lbl_icon)

        self.lbl_title = QLabel("PathFinder")
        self.lbl_title.setStyleSheet("font-weight: 700; color: #E2E8F0; font-size: 11px; letter-spacing: 0.3px; background: transparent; border: none;")
        self.layout_header.addWidget(self.lbl_title)

        self.layout_header.addStretch(1)

        self.lbl_count = QLabel("0 components")
        self.lbl_count.setStyleSheet("color: #64748B; font-size: 10px; font-weight: 600; background: transparent; border: none;")
        self.layout_header.addWidget(self.lbl_count)

        self.btn_dock = QToolButton()
        self.btn_dock.setIcon(make_pf_vector_icon("unpin"))
        self.btn_dock.setIconSize(QSize(12, 12))
        self.btn_dock.setToolTip("Dock PathFinder (Ctrl+B)")
        self.btn_dock.setCursor(Qt.PointingHandCursor)
        self.btn_dock.setStyleSheet("""
            QToolButton {
                background: transparent;
                border: none;
                padding: 3px;
                border-radius: 3px;
            }
            QToolButton:hover {
                background-color: #1E2638;
            }
        """)
        self.btn_dock.clicked.connect(self.dock_requested.emit)
        self.layout_header.addWidget(self.btn_dock)

        self.hide()

    def set_target_width(self, w: int):
        self._target_width = max(240, w)
        self.setFixedWidth(self._target_width)
        self.updateGeometry()

    def sizeHint(self):
        return QSize(self._target_width, 30)

    def minimumSizeHint(self):
        return QSize(self._target_width, 30)

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self.dock_requested.emit()
            event.accept()
            return
        super().mousePressEvent(event)

    def update_info(self, count_text: str):
        self.lbl_count.setText(count_text)


# Backward compatibility alias
FloatingPathFinderPill = TabBarPathFinderWidget

