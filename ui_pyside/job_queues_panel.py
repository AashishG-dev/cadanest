"""
CADANEST Job Queues Panel — Pre-Nesting Material & Thickness Job Queue Dashboard
Mirrors the production JobGroupTab.tsx component.

Groups all loaded flat-pattern parts into (Material, Thickness) job cards.
Each card shows part count, total quantity, estimated weight, and a "Nest Job Run" button
that populates the nesting settings with the selected job group and switches to the Nesting tab.
"""

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel,
    QScrollArea, QFrame, QPushButton, QSizePolicy,
    QGridLayout, QProgressBar, QComboBox
)


class JobGroupCard(QFrame):
    """
    A single Material×Thickness job card, equivalent to one card in the
    <JobGroupTab> grid in the React production UI.
    """

    nest_requested = Signal(dict)   # Emits the job group settings dict

    MATERIAL_DENSITY = {
        "Mild Steel": 7850,
        "SS304":      7900,
        "SS316":      8000,
        "AL6061":     2700,
        "AL5052":     2680,
        "CRCA Sheet": 7850,
        "GI":         7700,
        "Copper":     8960,
        "Brass":      8500,
    }

    def __init__(self, group: dict, sheet_w: float = 2500.0, sheet_h: float = 1250.0, parent=None):
        super().__init__(parent)
        self._group = group
        self._sheet_w = sheet_w
        self._sheet_h = sheet_h

        self.setObjectName("JobGroupCard")
        self.setStyleSheet("""
            QFrame#JobGroupCard {
                background-color: #0F1522;
                border: 1px solid #1E293B;
                border-radius: 8px;
            }
            QFrame#JobGroupCard:hover {
                border-color: #38BDF8;
                background-color: #111928;
            }
        """)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self._build_ui()

    def _build_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 12, 14, 12)
        layout.setSpacing(10)

        mat = self._group.get("material", "Unknown")
        thk = self._group.get("thickness", 2.0)
        density = self.MATERIAL_DENSITY.get(mat, 7850)
        elements = self._group.get("elements", [])
        total_qty = self._group.get("total_quantity", sum(e.get("quantity", 1) for e in elements))
        total_weight = self._group.get("total_weight_kg", 0.0)

        # ── Header Row: Material pill + Thickness badge ────────
        header_row = QHBoxLayout()
        header_row.setSpacing(6)

        mat_pill = QLabel(f" {mat} ")
        mat_pill.setStyleSheet("""
            color: #38BDF8;
            background: rgba(56, 189, 248, 0.10);
            border: 1px solid rgba(56, 189, 248, 0.20);
            border-radius: 5px;
            font-weight: 700;
            font-size: 11px;
            padding: 2px 8px;
        """)
        header_row.addWidget(mat_pill)

        density_lbl = QLabel(f"{density} kg/m³")
        density_lbl.setStyleSheet("color: #64748B; font-size: 10px; font-family: monospace;")
        header_row.addWidget(density_lbl)
        header_row.addStretch(1)

        thk_badge = QLabel(f" {thk:.1f} mm ")
        thk_badge.setStyleSheet("""
            color: #10B981;
            background: rgba(16, 185, 129, 0.10);
            border: 1px solid rgba(16, 185, 129, 0.20);
            border-radius: 5px;
            font-weight: 700;
            font-family: monospace;
            font-size: 11px;
            padding: 2px 8px;
        """)
        header_row.addWidget(thk_badge)
        layout.addLayout(header_row)

        # ── Title line ─────────────────────────────────────────
        title_lbl = QLabel(f"{mat} — {thk:.1f} mm Stock Job")
        title_lbl.setStyleSheet("color: #F1F5F9; font-weight: 700; font-size: 13px;")
        layout.addWidget(title_lbl)

        # ── Subtitle: unique + qty + weight ───────────────────
        subtitle_row = QHBoxLayout()
        sub_lbl = QLabel(f"Contains {len(elements)} unique profiles ({total_qty} total blanks)")
        sub_lbl.setStyleSheet("color: #64748B; font-size: 11px;")
        subtitle_row.addWidget(sub_lbl, 1)
        weight_lbl = QLabel(f"~{total_weight:.1f} kg")
        weight_lbl.setStyleSheet("color: #F59E0B; font-size: 11px; font-weight: 600; font-family: monospace;")
        subtitle_row.addWidget(weight_lbl)
        layout.addLayout(subtitle_row)

        # ── Elements preview list ──────────────────────────────
        elem_frame = QFrame()
        elem_frame.setStyleSheet("background: #080C14; border: 1px solid #1E2433; border-radius: 6px;")
        elem_layout = QVBoxLayout(elem_frame)
        elem_layout.setContentsMargins(10, 8, 10, 8)
        elem_layout.setSpacing(4)

        for e in elements[:6]:       # Show at most 6 part rows
            row = QHBoxLayout()
            name_lbl = QLabel(f"• {e.get('name', '—')}")
            name_lbl.setStyleSheet("color: #94A3B8; font-size: 11px;")
            name_lbl.setMaximumWidth(180)
            name_lbl.setWordWrap(False)
            row.addWidget(name_lbl, 1)
            qty_lbl = QLabel(f"×{e.get('quantity', 1)}")
            qty_lbl.setStyleSheet("color: #64748B; font-size: 11px; font-family: monospace; font-weight: 600;")
            row.addWidget(qty_lbl)
            elem_layout.addLayout(row)

        if len(elements) > 6:
            more_lbl = QLabel(f"  … and {len(elements) - 6} more")
            more_lbl.setStyleSheet("color: #475569; font-size: 10px; font-style: italic;")
            elem_layout.addWidget(more_lbl)

        if not elements:
            empty_lbl = QLabel("  No profiles available yet.")
            empty_lbl.setStyleSheet("color: #334155; font-size: 11px; font-style: italic;")
            elem_layout.addWidget(empty_lbl)

        layout.addWidget(elem_frame)

        # ── Footer: default sheet info + action button ─────────
        sep = QFrame()
        sep.setFrameShape(QFrame.HLine)
        sep.setStyleSheet("color: #1E293B; margin-top: 2px;")
        layout.addWidget(sep)

        footer_row = QHBoxLayout()
        footer_row.setSpacing(6)

        self.combo_sheet = QComboBox()
        self.combo_sheet.addItems([
            "2500 × 1250 mm",
            "3000 × 1500 mm",
            "2000 × 1000 mm",
            "4' × 8' (1219×2438 mm)"
        ])
        self.combo_sheet.setStyleSheet("""
            QComboBox {
                background-color: #111827;
                color: #94A3B8;
                border: 1px solid #1E293B;
                border-radius: 4px;
                padding: 3px 6px;
                font-size: 10px;
                font-weight: 600;
            }
            QComboBox:hover {
                border-color: #38BDF8;
                color: #F1F5F9;
            }
        """)
        footer_row.addWidget(self.combo_sheet, 1)

        nest_btn = QPushButton("⚡ Nest Job Run →")
        nest_btn.setStyleSheet("""
            QPushButton {
                background-color: #0284C7;
                color: white;
                font-weight: 700;
                font-size: 11px;
                padding: 6px 14px;
                border-radius: 6px;
                border: 1px solid #38BDF8;
            }
            QPushButton:hover {
                background-color: #0369A1;
            }
            QPushButton:pressed {
                background-color: #075985;
            }
        """)
        nest_btn.clicked.connect(self._on_nest_clicked)
        footer_row.addWidget(nest_btn)
        layout.addLayout(footer_row)

    def _on_nest_clicked(self):
        group = self._group
        sheet_text = self.combo_sheet.currentText()
        sw, sh = self._sheet_w, self._sheet_h
        if "3000" in sheet_text:
            sw, sh = 3000.0, 1500.0
        elif "2000" in sheet_text:
            sw, sh = 2000.0, 1000.0
        elif "1219" in sheet_text or "4'" in sheet_text:
            sw, sh = 2438.0, 1219.0
        elif "2500" in sheet_text:
            sw, sh = 2500.0, 1250.0

        settings = {
            "material_filter": group.get("material"),
            "thickness_filter": group.get("thickness"),
            "sheet_width": sw,
            "sheet_height": sh,
            "sets_multiplier": 1,
            "spacing": 5.0,
            "margin": 5.0,
        }
        self.nest_requested.emit(settings)


class JobQueuesPanel(QWidget):
    """
    Full Job Queues dashboard panel.
    Aggregates all loaded flat-pattern parts into (Material, Thickness) groups
    and renders a 2-column grid of JobGroupCard widgets.

    Signals
    -------
    nest_job_requested(dict) — user clicked "Nest Job Run" on a card
    nest_all_requested()     — user clicked "Nest All Queues"
    """

    nest_job_requested = Signal(dict)
    nest_all_requested = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self._parts = []
        self._sheet_w = 2500.0
        self._sheet_h = 1250.0
        self._group_cards = []
        self._init_ui()

    def _init_ui(self):
        outer_layout = QVBoxLayout(self)
        outer_layout.setContentsMargins(0, 0, 0, 0)
        outer_layout.setSpacing(0)

        # ── Header bar ─────────────────────────────────────
        header = QWidget()
        header.setStyleSheet("background-color: #0A0D17; border-bottom: 1px solid #1E2333;")
        header.setFixedHeight(44)
        hdr_layout = QHBoxLayout(header)
        hdr_layout.setContentsMargins(14, 6, 14, 6)
        hdr_layout.setSpacing(8)

        icon_lbl = QLabel("📋")
        icon_lbl.setStyleSheet("font-size: 16px;")
        hdr_layout.addWidget(icon_lbl)

        title_col = QVBoxLayout()
        title_col.setSpacing(0)
        lbl_title = QLabel("PRE-NESTING MATERIAL & THICKNESS JOB QUEUES")
        lbl_title.setStyleSheet("font-weight: 700; color: #38BDF8; font-size: 11px; letter-spacing: 0.6px;")
        sub_lbl = QLabel("Flat patterns sorted by material alloy and gauge — click a card to launch nesting.")
        sub_lbl.setStyleSheet("color: #475569; font-size: 10px;")
        title_col.addWidget(lbl_title)
        title_col.addWidget(sub_lbl)
        hdr_layout.addLayout(title_col, 1)

        self.btn_nest_all = QPushButton("⚡ Nest All Queues")
        self.btn_nest_all.setStyleSheet("""
            QPushButton {
                background: #10B981;
                color: #0F172A;
                font-weight: 700;
                font-size: 11px;
                padding: 5px 14px;
                border-radius: 5px;
                border: none;
            }
            QPushButton:hover {
                background: #059669;
                color: #FFFFFF;
            }
        """)
        self.btn_nest_all.clicked.connect(self.nest_all_requested.emit)
        hdr_layout.addWidget(self.btn_nest_all)

        self.lbl_job_count = QLabel("0 Active Jobs")
        self.lbl_job_count.setStyleSheet("""
            color: #38BDF8;
            background: rgba(56, 189, 248, 0.08);
            border: 1px solid rgba(56, 189, 248, 0.15);
            border-radius: 5px;
            font-weight: 700;
            font-size: 11px;
            padding: 3px 10px;
        """)
        hdr_layout.addWidget(self.lbl_job_count)
        outer_layout.addWidget(header)

        # ── Scrollable content area ────────────────────────
        self._scroll = QScrollArea()
        self._scroll.setWidgetResizable(True)
        self._scroll.setFrameShape(QFrame.NoFrame)
        self._scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self._scroll.setStyleSheet("""
            QScrollArea {
                background: #080C14;
                border: none;
            }
            QScrollBar:vertical {
                background: #0B0E17;
                width: 6px;
                border-radius: 3px;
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

        self._content = QWidget()
        self._content.setStyleSheet("background: #080C14;")
        self._content_layout = QVBoxLayout(self._content)
        self._content_layout.setContentsMargins(16, 16, 16, 16)
        self._content_layout.setSpacing(16)

        self._empty_state = self._build_empty_state()
        self._content_layout.addWidget(self._empty_state)

        self._grid_widget = QWidget()
        self._grid_layout = QGridLayout(self._grid_widget)
        self._grid_layout.setSpacing(12)
        self._content_layout.addWidget(self._grid_widget)
        self._grid_widget.hide()

        self._content_layout.addStretch(1)
        self._scroll.setWidget(self._content)
        outer_layout.addWidget(self._scroll, 1)

    def _build_empty_state(self) -> QWidget:
        w = QWidget()
        layout = QVBoxLayout(w)
        layout.setAlignment(Qt.AlignCenter)
        layout.setContentsMargins(0, 60, 0, 60)
        layout.setSpacing(12)

        icon_lbl = QLabel("📦")
        icon_lbl.setStyleSheet("font-size: 42px;")
        icon_lbl.setAlignment(Qt.AlignCenter)
        layout.addWidget(icon_lbl)

        h4 = QLabel("No Flat Patterns Available")
        h4.setStyleSheet("font-weight: 700; color: #CBD5E1; font-size: 14px;")
        h4.setAlignment(Qt.AlignCenter)
        layout.addWidget(h4)

        desc = QLabel(
            "Import 3D models and unfold them, or drag-and-drop 2D DXF profiles.\n"
            "Once flat patterns exist, they will appear here as nesting job queues."
        )
        desc.setStyleSheet("color: #475569; font-size: 11px; line-height: 1.5;")
        desc.setAlignment(Qt.AlignCenter)
        desc.setWordWrap(True)
        layout.addWidget(desc)

        return w

    # ─────────────────────────────────────────────────────────
    # Public API
    # ─────────────────────────────────────────────────────────
    def update_parts(self, parts: list, sheet_w: float = None, sheet_h: float = None):
        """
        Rebuilds the job-group grid from the latest parts list.
        Call this whenever the parts library changes.
        """
        self._parts = parts
        if sheet_w is not None:
            self._sheet_w = sheet_w
        if sheet_h is not None:
            self._sheet_h = sheet_h
        self._rebuild_grid()

    def set_sheet_size(self, w: float, h: float):
        self._sheet_w = w
        self._sheet_h = h
        self._rebuild_grid()

    # ─────────────────────────────────────────────────────────
    # Internal helpers
    # ─────────────────────────────────────────────────────────
    def _build_groups(self) -> list:
        """Aggregates parts into (material, thickness) job groups."""
        groups_map = {}

        DENSITY = JobGroupCard.MATERIAL_DENSITY

        for part in self._parts:
            if part.get("is_assembly"):
                continue
            if not part.get("is_sheet_metal", True):
                continue
            if not part.get("flat_pattern") and not part.get("polygon"):
                continue   # Only show groups with actual flat patterns / 2D polygons

            mat = part.get("material", "Mild Steel")
            try:
                thk = round(float(part.get("thickness", 2.0)), 2)
            except (TypeError, ValueError):
                thk = 2.0

            key = f"{mat}__{thk:.2f}"
            if key not in groups_map:
                groups_map[key] = {
                    "material": mat,
                    "thickness": thk,
                    "density": DENSITY.get(mat, 7850),
                    "elements": [],
                    "total_quantity": 0,
                    "total_weight_kg": 0.0,
                }

            grp = groups_map[key]
            qty = max(1, int(part.get("quantity", 1)))
            grp["elements"].append({
                "id": part.get("name", key),
                "name": part.get("name", "Part"),
                "quantity": qty,
            })
            grp["total_quantity"] += qty

            # Estimate blank weight from bounding box
            bounds = part.get("bounds", (0.0, 0.0, thk))
            w_m = bounds[0] / 1000.0
            h_m = bounds[1] / 1000.0
            t_m = thk / 1000.0
            grp["total_weight_kg"] += w_m * h_m * t_m * grp["density"] * qty

        return sorted(groups_map.values(), key=lambda g: (g["material"], g["thickness"]))

    def _rebuild_grid(self):
        """Clears and rebuilds the card grid."""
        # Remove all old cards from grid
        while self._grid_layout.count():
            item = self._grid_layout.takeAt(0)
            if item.widget():
                item.widget().deleteLater()

        groups = self._build_groups()

        if not groups:
            self._empty_state.show()
            self._grid_widget.hide()
            self.lbl_job_count.setText("0 Active Jobs")
            return

        self._empty_state.hide()
        self._grid_widget.show()
        self._group_cards = []
        for i, group in enumerate(groups):
            card = JobGroupCard(group, self._sheet_w, self._sheet_h, self)
            card.nest_requested.connect(self.nest_job_requested.emit)
            self._group_cards.append(card)
            row, col = divmod(i, 2)
            self._grid_layout.addWidget(card, row, col)

        # If odd number, fill last cell with stretch placeholder
        if len(groups) % 2 == 1:
            placeholder = QWidget()
            placeholder.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
            row = len(groups) // 2
            self._grid_layout.addWidget(placeholder, row, 1)
