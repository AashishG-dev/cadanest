"""
optimizer.py - High-Performance 2D Multi-Sheet Nesting Engine for CADANEST
==========================================================================
Eliminates all temporary DXF disk I/O and provides:
  - Multi-sheet overflow packing
  - Material and thickness segregation
  - Advanced BLF placement with hole-in-hole nesting
  - Full drop-in compatibility with CADANEST JSON-RPC daemon and benchmark runner
"""

import os
import math
import time
import random
import logging
from dataclasses import dataclass, field
from typing import List, Dict, Any, Optional, Tuple

from shapely.geometry import Polygon
from shapely.affinity import translate, rotate

try:
    from backend.diagnostics.timing import Timer
except ImportError:
    from diagnostics.timing import Timer
from .geometry import NestingItem, create_nesting_item
from .broad_phase import SpatialIndex
from .blf import BottomLeftFiller
from .hole_packing import HolePacker

logger = logging.getLogger(__name__)


@dataclass
class PlacedPart:
    """A part successfully packed on a sheet."""
    item_id: str
    name: str
    x: float
    y: float
    rotation_rad: float
    rotation_deg: float
    polygon: Polygon
    area: float
    is_in_hole: bool = False

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.item_id,
            "name": self.name,
            "x": round(self.x, 3),
            "y": round(self.y, 3),
            "rotation_deg": round(self.rotation_deg, 2),
            "area": round(self.area, 2),
            "is_in_hole": self.is_in_hole,
        }


@dataclass
class SheetResult:
    """Nesting layout for an individual sheet."""
    sheet_index: int
    sheet_width: float
    sheet_height: float
    material: str
    thickness: float
    placed_parts: List[PlacedPart] = field(default_factory=list)
    utilization_pct: float = 0.0
    scrap_pct: float = 0.0
    dxf_path: str = ""
    pdf_path: str = ""
    gcode_path: str = ""
    svg_content: str = ""
    remnant_rect: Optional[Dict[str, Any]] = None

    def to_dict(self) -> Dict[str, Any]:
        return {
            "index": self.sheet_index,
            "sheet_width": self.sheet_width,
            "sheet_height": self.sheet_height,
            "material": self.material,
            "thickness": self.thickness,
            "utilization": round(self.utilization_pct, 1),
            "scrap_pct": round(self.scrap_pct, 1),
            "nested_count": len(self.placed_parts),
            "placed_count": len(self.placed_parts),
            "placed_parts": [p.to_dict() for p in self.placed_parts],
            "dxf_path": self.dxf_path,
            "pdf_path": self.pdf_path,
            "gcode_path": self.gcode_path,
            "svg_content": self.svg_content,
            "remnant": self.remnant_rect,
        }


@dataclass
class JobBatchResult:
    """Group of sheets sharing identical material and thickness."""
    batch_id: str
    material: str
    thickness: float
    sheets: List[SheetResult] = field(default_factory=list)
    total_parts: int = 0
    avg_utilization: float = 0.0

    def to_dict(self) -> Dict[str, Any]:
        return {
            "batch_id": self.batch_id,
            "material": self.material,
            "thickness": self.thickness,
            "sheet_count": len(self.sheets),
            "sheets": [s.to_dict() for s in self.sheets],
            "total_parts": self.total_parts,
            "avg_utilization": round(self.avg_utilization, 2),
        }


@dataclass
class NestingResult:
    """Overall result of multi-sheet nesting."""
    status: str  # "success" | "error"
    sheets: List[SheetResult] = field(default_factory=list)
    batches: List[JobBatchResult] = field(default_factory=list)
    unplaced_items: List[Dict[str, Any]] = field(default_factory=list)
    total_requested: int = 0
    total_placed: int = 0
    overall_utilization_pct: float = 0.0
    nesting_time_ms: float = 0.0
    warnings: List[str] = field(default_factory=list)
    error_message: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return {
            "status": self.status,
            "sheet_count": len(self.sheets),
            "sheets": [s.to_dict() for s in self.sheets],
            "batches": [b.to_dict() for b in self.batches],
            "skipped_parts": self.unplaced_items,
            "total_count": self.total_requested,
            "total_placed": self.total_placed,
            "utilization_pct": round(self.overall_utilization_pct, 2),
            "nesting_time_ms": round(self.nesting_time_ms, 2),
            "warnings": self.warnings,
            "error": self.error_message,
        }


class NestingEngine:
    """High-performance 2D nesting optimizer for CADANEST."""

    def __init__(
        self,
        sheet_w: float = 2500.0,
        sheet_h: float = 1250.0,
        margin: float = 5.0,
        spacing: float = 5.0,
        allow_hole_packing: bool = True,
        sheet_cutout_w: float = 0.0,
        sheet_cutout_h: float = 0.0,
    ):
        self.sheet_w = sheet_w
        self.sheet_h = sheet_h
        self.margin = margin
        self.spacing = spacing
        self.allow_hole_packing = allow_hole_packing
        self.sheet_cutout_w = sheet_cutout_w
        self.sheet_cutout_h = sheet_cutout_h
        self.placer = BottomLeftFiller(
            sheet_w, sheet_h, margin=margin, spacing=spacing,
            sheet_cutout_w=sheet_cutout_w, sheet_cutout_h=sheet_cutout_h
        )
        self.hole_packer = HolePacker()

    def nest_items(
        self,
        items: List[NestingItem],
        max_restarts: int = 4,
        time_budget_s: float = 4.0,
        progress_callback: Optional[Any] = None,
        preserve_order: bool = False,
    ) -> NestingResult:
        """
        Nests a list of NestingItem instances across one or more stock sheets.
        Groups items strictly by (material, thickness) before packing.
        If preserve_order is True, does not override caller's permutation ordering.
        """
        timer = Timer("nesting").start()

        if not items:
            return NestingResult(
                status="success",
                sheets=[],
                unplaced_items=[],
                total_requested=0,
                total_placed=0,
                nesting_time_ms=timer.stop(),
            )

        # 1. Expand items by quantity
        instances: List[NestingItem] = []
        for item in items:
            for _ in range(item.quantity):
                instances.append(item)

        total_requested = len(instances)

        # 2. Group instances by (material, thickness)
        groups: Dict[Tuple[str, float], List[NestingItem]] = {}
        for inst in instances:
            key = (inst.material, inst.thickness)
            groups.setdefault(key, []).append(inst)

        sheets_out: List[SheetResult] = []
        batches_out: List[JobBatchResult] = []
        unplaced_out: List[Dict[str, Any]] = []
        global_sheet_idx = 1

        for (mat, thick), group_instances in groups.items():
            if not preserve_order:
                # Sort instances descending by polygon area (with bounding area tie breaker)
                group_instances.sort(
                    key=lambda it: (it.polygon.area if hasattr(it.polygon, "area") else it.area, it.width * it.height),
                    reverse=True,
                )
            remaining = list(group_instances)
            batch_sheets: List[SheetResult] = []

            while remaining:
                sheet_res, unplaced_on_sheet = self._pack_single_sheet(
                    instances=remaining,
                    sheet_index=global_sheet_idx,
                    material=mat,
                    thickness=thick,
                    max_restarts=max_restarts,
                    time_budget_s=time_budget_s,
                    preserve_order=preserve_order,
                )

                if not sheet_res.placed_parts:
                    # Could not place even one part on a fresh sheet (e.g. part larger than sheet)
                    for item in remaining:
                        unplaced_out.append({
                            "id": item.id,
                            "name": item.name,
                            "reason": f"Part dimensions ({item.width:.1f}x{item.height:.1f}mm) exceed sheet usable area",
                        })
                    break

                sheets_out.append(sheet_res)
                batch_sheets.append(sheet_res)
                global_sheet_idx += 1
                remaining = unplaced_on_sheet

            if batch_sheets:
                b_parts = sum(len(s.placed_parts) for s in batch_sheets)
                b_total_area = sum(s.sheet_width * s.sheet_height for s in batch_sheets)
                b_util = (
                    sum(s.utilization_pct * (s.sheet_width * s.sheet_height) for s in batch_sheets)
                    / max(1.0, b_total_area)
                ) if b_total_area > 0 else 0.0
                safe_mat = mat.replace(" ", "_")
                batch_id = f"{safe_mat}_{thick:.1f}mm"
                batches_out.append(JobBatchResult(
                    batch_id=batch_id,
                    material=mat,
                    thickness=thick,
                    sheets=batch_sheets,
                    total_parts=b_parts,
                    avg_utilization=b_util,
                ))

        total_placed = sum(len(s.placed_parts) for s in sheets_out)
        overall_util = (
            sum(s.utilization_pct * (s.sheet_width * s.sheet_height) for s in sheets_out)
            / max(1.0, sum(s.sheet_width * s.sheet_height for s in sheets_out))
            if sheets_out else 0.0
        )

        elapsed_ms = timer.stop()

        return NestingResult(
            status="success",
            sheets=sheets_out,
            batches=batches_out,
            unplaced_items=unplaced_out,
            total_requested=total_requested,
            total_placed=total_placed,
            overall_utilization_pct=overall_util,
            nesting_time_ms=elapsed_ms,
        )

    def nest(self, *args, **kwargs) -> NestingResult:
        """Alias for nest_items."""
        return self.nest_items(*args, **kwargs)

    def _pack_single_sheet(
        self,
        instances: List[NestingItem],
        sheet_index: int,
        material: str,
        thickness: float,
        max_restarts: int = 4,
        time_budget_s: float = 4.0,
        preserve_order: bool = False,
    ) -> Tuple[SheetResult, List[NestingItem]]:
        """Packs as many instances as possible onto a single stock sheet using multi-pass heuristics."""
        best_placed: List[PlacedPart] = []
        best_unplaced: List[NestingItem] = list(instances)
        best_area = 0.0

        rng = random.Random()
        start_time = time.time()

        for attempt in range(1 if preserve_order else max(1, max_restarts)):
            if attempt > 0 and (time.time() - start_time) > time_budget_s:
                break

            current_instances = list(instances)
            if preserve_order:
                # Sequence strictly preserved from caller / simulated annealing optimizer
                pass
            elif attempt == 0:
                # Pass 1: Largest polygon area first (with bounding area tie breaker)
                current_instances.sort(
                    key=lambda it: (it.polygon.area if hasattr(it.polygon, "area") else it.area, it.width * it.height),
                    reverse=True,
                )
            elif attempt == 1:
                # Pass 2: Longest Max Dimension First
                current_instances.sort(key=lambda it: max(it.width, it.height), reverse=True)
            elif attempt == 2:
                # Pass 3: Compactness (Area / (Width + Height))
                current_instances.sort(key=lambda it: it.area / max(1.0, it.width + it.height), reverse=True)
            else:
                # Passes 4+: Stochastic simulated annealing permutation
                jitter = 0.30
                current_instances.sort(
                    key=lambda it: (it.polygon.area if hasattr(it.polygon, "area") else it.area) * (1.0 - jitter + rng.random() * jitter * 2.0),
                    reverse=True,
                )

            spatial_index = SpatialIndex()
            hole_spatial_index = SpatialIndex()
            available_holes: List[Polygon] = []
            placed_list: List[PlacedPart] = []
            unplaced_list: List[NestingItem] = []

            for item in current_instances:
                placed = False

                # 1. Try packing into interior holes if enabled
                if self.allow_hole_packing and available_holes:
                    h_res = self.hole_packer.try_pack_in_holes(item, available_holes, hole_spatial_index)
                    if h_res is not None:
                        hx, hy, htheta, hpoly = h_res
                        hole_spatial_index.insert(hpoly)
                        placed_list.append(PlacedPart(
                            item_id=item.id,
                            name=item.name,
                            x=hx,
                            y=hy,
                            rotation_rad=htheta,
                            rotation_deg=math.degrees(htheta),
                            polygon=hpoly,
                            area=item.area,
                            is_in_hole=True,
                        ))
                        placed = True

                # 2. Place on main sheet surface via Bottom-Left-Fill with adjacent anchors & compaction
                if not placed:
                    b_res = self.placer.find_best_placement(item, spatial_index)
                    if b_res is not None:
                        bx, by, btheta, bpoly = b_res
                        spatial_index.insert(bpoly)
                        placed_list.append(PlacedPart(
                            item_id=item.id,
                            name=item.name,
                            x=bx,
                            y=by,
                            rotation_rad=btheta,
                            rotation_deg=math.degrees(btheta),
                            polygon=bpoly,
                            area=item.area,
                            is_in_hole=False,
                        ))
                        # Register any interior holes of this placed part
                        if item.holes:
                            for h in item.holes:
                                th_hole = translate(
                                    rotate(h, btheta, origin=(0, 0), use_radians=True),
                                    bx,
                                    by,
                                )
                                available_holes.append(th_hole)
                        placed = True

                if not placed:
                    unplaced_list.append(item)

            sheet_placed_area = sum(p.area for p in placed_list)
            if sheet_placed_area > best_area:
                best_area = sheet_placed_area
                best_placed = placed_list
                best_unplaced = unplaced_list

        sheet_total_area = self.sheet_w * self.sheet_h
        utilization = (best_area / max(1.0, sheet_total_area)) * 100.0
        scrap = max(0.0, 100.0 - utilization)

        # Compute usable rectangular remnant drop cutoff
        # Formula: max(p.maxx for p in sheet.placed) + spacing + margin
        remnant_info = None
        if best_placed:
            margin = self.margin
            max_x = max((p.polygon.bounds[2] for p in best_placed), default=0.0)

            r_cut_x = max_x + self.spacing + margin
            r_w = max(0.0, self.sheet_w - r_cut_x - margin)
            r_h = max(0.0, self.sheet_h - 2.0 * margin)

            if r_cut_x < self.sheet_w - margin and r_w >= 100.0 and r_h >= 100.0:
                r_area = r_w * r_h
                remnant_info = {
                    "direction": "vertical",
                    "cut_x": round(r_cut_x, 1),
                    "cut_y": round(margin, 1),
                    "width": round(r_w, 1),
                    "height": round(r_h, 1),
                    "area_m2": round(r_area / 1e6, 3),
                }

        # Generate SVG preview string
        svg_preview = self._build_sheet_svg(best_placed)

        sheet_res = SheetResult(
            sheet_index=sheet_index,
            sheet_width=self.sheet_w,
            sheet_height=self.sheet_h,
            material=material,
            thickness=thickness,
            placed_parts=best_placed,
            utilization_pct=utilization,
            scrap_pct=scrap,
            svg_content=svg_preview,
            remnant_rect=remnant_info,
        )

        return sheet_res, best_unplaced

    def _build_sheet_svg(self, placed_parts: List[PlacedPart]) -> str:
        """Constructs vector SVG markup for the sheet layout."""
        svg_elements = [
            f'<rect x="0" y="0" width="{self.sheet_w}" height="{self.sheet_h}" '
            f'class="sheet-border" fill="none" stroke="#94A3B8" stroke-width="2.0" stroke-dasharray="10,6" />'
        ]

        for part in placed_parts:
            poly = part.polygon
            paths = []
            if hasattr(poly, "geoms"):
                geoms = list(poly.geoms)
            else:
                geoms = [poly]

            for g in geoms:
                if hasattr(g, "exterior") and g.exterior:
                    coords = list(g.exterior.coords)
                    d_str = "M " + " L ".join(f"{x:.1f},{y:.1f}" for x, y in coords) + " Z"
                    for interior in g.interiors:
                        icoords = list(interior.coords)
                        d_str += " M " + " L ".join(f"{x:.1f},{y:.1f}" for x, y in icoords) + " Z"
                    paths.append(d_str)

            color = "#C084FC" if part.is_in_hole else "#00A3FF"
            fill_color = "rgba(192,132,252,0.2)" if part.is_in_hole else "rgba(0,163,255,0.2)"
            for p_d in paths:
                svg_elements.append(
                    f'<path d="{p_d}" fill="{fill_color}" stroke="{color}" stroke-width="1.2" />'
                )

        svg = (
            f'<svg viewBox="0 0 {self.sheet_w} {self.sheet_h}" width="100%" height="100%" '
            f'xmlns="http://www.w3.org/2000/svg">'
            f'<g transform="scale(1,-1) translate(0,-{self.sheet_h})">{"".join(svg_elements)}</g>'
            f'</svg>'
        )
        return svg


def run_nesting_from_dict(config: dict) -> dict:
    """
    Drop-in replacement for CADANEST's old nester.run_nesting_from_dict.
    Eliminates all temporary DXF disk reads while keeping the exact response schema.
    """
    sheet_w = float(config.get("sheet_width", 2500))
    sheet_h = float(config.get("sheet_height", 1250))
    spacing = float(config.get("spacing", 5.0))
    margin = float(config.get("margin", 5.0))
    parts_list = config.get("parts") or config.get("items") or []
    export_dxf_path = config.get("export_dxf_path", "")

    engine = NestingEngine(
        sheet_w=sheet_w,
        sheet_h=sheet_h,
        margin=margin,
        spacing=spacing,
        allow_hole_packing=config.get("allow_part_in_part", True),
    )

    # Ingest parts directly
    nesting_items: List[NestingItem] = []
    errors = []

    # Check for pre-loaded DXF loader fallback only if raw DXF path passed
    from nester import load_polygon_from_dxf

    for p in parts_list:
        pid = p.get("id", "part_0")
        name = p.get("name", pid)
        qty = int(p.get("quantity", 1))
        mat = p.get("material", "Mild Steel")
        thick = float(p.get("thickness", 2.0))
        grain = p.get("grain_direction")

        poly = None
        # If part already has in-memory FlatPattern or Polygon
        if "flat_pattern" in p and p["flat_pattern"] is not None:
            poly = p["flat_pattern"].polygon
        elif "polygon" in p and p["polygon"] is not None:
            poly = p["polygon"]
        elif p.get("dxf_path") and os.path.exists(p["dxf_path"]):
            try:
                poly = load_polygon_from_dxf(p["dxf_path"])
            except Exception as e:
                errors.append(f"Could not load DXF for {name}: {e}")
        elif p.get("step_path") and os.path.exists(p["step_path"]):
            # Use new SheetMetalUnfolder directly in-memory!
            from cad.importer.step_importer import StepImporter
            from sheetmetal.unfolder import SheetMetalUnfolder

            imp = StepImporter().import_step(p["step_path"])
            if imp.success and imp.shape:
                unf = SheetMetalUnfolder().unfold_shape(imp.shape, k_factor=p.get("kfactor"))
                if unf.status == "success" and unf.flat_pattern:
                    poly = unf.flat_pattern.polygon
                    thick = unf.flat_pattern.thickness

        if poly is not None and not poly.is_empty:
            try:
                item = create_nesting_item(
                    item_id=pid,
                    polygon=poly,
                    name=name,
                    quantity=qty,
                    spacing=spacing,
                    material=mat,
                    thickness=thick,
                    grain_direction=grain,
                )
                nesting_items.append(item)
            except Exception as e:
                errors.append(f"Failed to create NestingItem for {name}: {e}")
        else:
            errors.append(f"Could not load geometry for part {name}")

    if not nesting_items:
        return {
            "status": "error",
            "error": "No valid parts available for nesting. " + "; ".join(errors),
        }

    # Run nesting
    res = engine.nest_items(nesting_items, max_restarts=config.get("max_restarts", 1))

    # Format sheets for export
    output_sheets = []
    base_path, ext = os.path.splitext(export_dxf_path or "nested_sheet.dxf")

    for sheet in res.sheets:
        s_dxf = f"{base_path}_sheet_{sheet.sheet_index}{ext}" if export_dxf_path else ""
        output_sheets.append({
            "index": sheet.sheet_index,
            "material": sheet.material,
            "thickness": sheet.thickness,
            "utilization": round(sheet.utilization_pct, 1),
            "scrap_pct": round(sheet.scrap_pct, 1),
            "nested_count": len(sheet.placed_parts),
            "placed_count": len(sheet.placed_parts),
            "dxf_path": s_dxf,
            "pdf_path": f"{base_path}_sheet_{sheet.sheet_index}.pdf" if export_dxf_path else "",
            "gcode_path": f"{base_path}_sheet_{sheet.sheet_index}.nc" if export_dxf_path else "",
            "svg_content": sheet.svg_content,
        })

    return {
        "status": "success",
        "sheets": output_sheets,
        "skipped_parts": res.unplaced_items,
        "total_count": res.total_requested,
        "auto_fill_sets": 0,
        "warnings": errors,
        "nesting_time_ms": round(res.nesting_time_ms, 2),
    }
