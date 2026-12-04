"""
dxf.py - Production DXF Generation for CADANEST
================================================
Generates standard AutoCAD R2010 DXF drawings with:
  - Millimeter units ($INSUNITS = 4)
  - Clean standardized layer hierarchy (Outer, Inner, Bend Up, Bend Down, Etch)
  - Closed LWPOLYLINE contours for laser/plasma CNC machine controllers
"""

import os
import math
import logging
from typing import Optional, List, Tuple

import ezdxf
from shapely.geometry import Polygon

from .flat_pattern_model import ExportPackage, STANDARD_LAYERS

logger = logging.getLogger(__name__)


class DxfExporter:
    """Exports sheet metal flat patterns and nested sheets to DXF format."""

    @staticmethod
    def export_package(
        package: ExportPackage,
        output_path: str,
        bend_line_style: str = "full",
        tick_length: float = 3.0,
        tick_strategy: str = "boundary",
        boundary_offset: float = 0.0,
        exclude_bend_lines: bool = False,
    ) -> bool:
        """Exports a single flat pattern ExportPackage to a DXF file."""
        os.makedirs(os.path.dirname(os.path.abspath(output_path)), exist_ok=True)

        doc = ezdxf.new("R2010")
        doc.header["$INSUNITS"] = 4  # Millimeters
        msp = doc.modelspace()

        # 1. Setup Standard Layers
        for layer_cfg in STANDARD_LAYERS.values():
            if layer_cfg.name not in doc.layers:
                doc.layers.add(
                    name=layer_cfg.name,
                    color=layer_cfg.color,
                    linetype=layer_cfg.linetype,
                )
        if "ETCH_MARKS" not in doc.layers:
            doc.layers.add(name="ETCH_MARKS", color=4)

        # 2. Outer Profile (Closed LWPOLYLINE)
        poly = package.outer_polygon
        if poly and not poly.is_empty:
            polys = list(poly.geoms) if hasattr(poly, "geoms") else [poly]
            for p in polys:
                if hasattr(p, "exterior") and p.exterior:
                    coords = [(round(x, 4), round(y, 4)) for x, y in p.exterior.coords]
                    # Drop duplicate closing point since close=True closes it
                    if len(coords) > 1 and coords[0] == coords[-1]:
                        coords = coords[:-1]
                    msp.add_lwpolyline(coords, close=True, dxfattribs={"layer": "OUTER_PROFILE"})

        # 3. Inner Holes / Cutouts (AutoCAD CIRCLEs for true circular holes, closed LWPOLYLINEs for contours)
        for hole in package.holes:
            if hole and not hole.is_empty and hasattr(hole, "exterior") and hole.exterior:
                is_circ = False
                coords = list(hole.exterior.coords)
                pts = coords[:-1] if len(coords) > 1 and coords[0] == coords[-1] else coords

                if len(pts) >= 12:
                    minx, miny, maxx, maxy = hole.bounds
                    w = maxx - minx
                    h = maxy - miny
                    if w > 0 and h > 0 and abs(w - h) <= 0.03 * max(w, h):
                        cx = (minx + maxx) / 2.0
                        cy = (miny + maxy) / 2.0
                        radii = [math.hypot(x - cx, y - cy) for x, y in pts]
                        mean_r = sum(radii) / len(radii)
                        if mean_r >= 0.1:
                            max_dev = max(abs(r - mean_r) for r in radii)
                            expected_area = math.pi * mean_r * mean_r
                            # Strict circularity: max radius deviation <= 0.05mm or <= 1.5% of radius,
                            # AND actual area matches pi * r^2 within 3%
                            if (max_dev <= 0.05 or (max_dev / mean_r) <= 0.015) and abs(hole.area - expected_area) <= 0.03 * expected_area:
                                msp.add_circle((round(cx, 4), round(cy, 4)), round(mean_r, 4), dxfattribs={"layer": "INNER_CUTS"})
                                is_circ = True

                if not is_circ:
                    c_pts = [(round(x, 4), round(y, 4)) for x, y in pts]
                    msp.add_lwpolyline(c_pts, close=True, dxfattribs={"layer": "INNER_CUTS"})

        # 4. Bend Lines
        if not exclude_bend_lines:
            for b in package.bend_lines:
                dir_str = b.direction.upper() if hasattr(b, "direction") else "UP"
                layer_name = "BEND_UP" if dir_str == "UP" else "BEND_DOWN"
                x1, y1 = getattr(b, "start_point", (0, 0))
                x2, y2 = getattr(b, "end_point", (0, 0))

                if bend_line_style in ("tick", "ticks"):
                    dx = x2 - x1
                    dy = y2 - y1
                    L = math.hypot(dx, dy)
                    if L > 1e-4:
                        ux = dx / L
                        uy = dy / L
                        t_len = min(tick_length, L / 2.5)
                        etch_layer = "ETCH_MARKS" if "ETCH_MARKS" in doc.layers else layer_name

                        if tick_strategy == "interior":
                            # Centered tick mark in the interior of the line
                            mx = (x1 + x2) / 2.0
                            my = (y1 + y2) / 2.0
                            s_x = mx - ux * (t_len / 2.0)
                            s_y = my - uy * (t_len / 2.0)
                            e_x = mx + ux * (t_len / 2.0)
                            e_y = my + uy * (t_len / 2.0)
                            msp.add_line((s_x, s_y), (e_x, e_y), dxfattribs={"layer": etch_layer})
                        else:
                            # Boundary ends with optional gap offset
                            off = min(boundary_offset, L / 4.0)
                            # Start tick: from (x1 + off) to (x1 + off + t_len)
                            s1_x = x1 + ux * off
                            s1_y = y1 + uy * off
                            e1_x = s1_x + ux * t_len
                            e1_y = s1_y + uy * t_len
                            msp.add_line((s1_x, s1_y), (e1_x, e1_y), dxfattribs={"layer": etch_layer})

                            # End tick: from (x2 - off) to (x2 - off - t_len)
                            s2_x = x2 - ux * off
                            s2_y = y2 - uy * off
                            e2_x = s2_x - ux * t_len
                            e2_y = s2_y - uy * t_len
                            msp.add_line((s2_x, s2_y), (e2_x, e2_y), dxfattribs={"layer": etch_layer})
                else:
                    # Full centerline
                    msp.add_line((x1, y1), (x2, y2), dxfattribs={"layer": layer_name})

        # 5. Sheet Boundary (if nesting sheet)
        if package.sheet_width and package.sheet_height:
            w, h = package.sheet_width, package.sheet_height
            sheet_coords = [(0, 0), (w, 0), (w, h), (0, h)]
            msp.add_lwpolyline(sheet_coords, close=True, dxfattribs={"layer": "SHEET_BORDER"})

        doc.saveas(output_path)
        return True

    @staticmethod
    def export_nested_sheet(sheet_data: dict, output_path: str) -> bool:
        """Exports a full nested sheet layout with parts and sheet boundaries to DXF."""
        os.makedirs(os.path.dirname(os.path.abspath(output_path)), exist_ok=True)
        doc = ezdxf.new("R2010")
        doc.header["$INSUNITS"] = 4
        msp = doc.modelspace()

        if hasattr(sheet_data, "sheet_width"):
            w = float(sheet_data.sheet_width)
            h = float(sheet_data.sheet_height)
            raw_placements = sheet_data.placed_parts
            remnant = getattr(sheet_data, "remnant_rect", None)
        else:
            w = float(sheet_data.get("sheet_width", 2500.0))
            h = float(sheet_data.get("sheet_height", 1250.0))
            raw_placements = sheet_data.get("placements") or sheet_data.get("placed_parts") or []
            remnant = sheet_data.get("remnant")

        # Layers
        if "SHEET_BORDER" not in doc.layers:
            doc.layers.add(name="SHEET_BORDER", color=7)
        if "OUTER_PROFILE" not in doc.layers:
            doc.layers.add(name="OUTER_PROFILE", color=4)
        if "INNER_CUTS" not in doc.layers:
            doc.layers.add(name="INNER_CUTS", color=1)
        if "PART_LABELS" not in doc.layers:
            doc.layers.add(name="PART_LABELS", color=2)

        # Sheet outline
        sheet_pts = [(0, 0), (w, 0), (w, h), (0, h)]
        msp.add_lwpolyline(sheet_pts, close=True, dxfattribs={"layer": "SHEET_BORDER"})

        for p in raw_placements:
            if hasattr(p, "polygon"):
                poly = p.polygon
                part_id = p.name or p.item_id
            else:
                poly = p.get("polygon")
                part_id = str(p.get("part_id") or p.get("name", "PART"))

            coords = []
            holes = []
            if hasattr(poly, "exterior") and poly.exterior:
                coords = [(round(pt[0], 4), round(pt[1], 4)) for pt in poly.exterior.coords]
                holes = [[(round(pt[0], 4), round(pt[1], 4)) for pt in ring.coords] for ring in poly.interiors]
            elif isinstance(poly, (list, tuple)):
                coords = [(round(x, 4), round(y, 4)) for x, y in poly]
                if isinstance(p, dict):
                    holes = p.get("holes", [])

            if coords:
                if len(coords) > 1 and coords[0] == coords[-1]:
                    coords = coords[:-1]
                msp.add_lwpolyline(coords, close=True, dxfattribs={"layer": "OUTER_PROFILE"})

            for hole in holes:
                if len(hole) >= 3:
                    h_coords = [(round(x, 4), round(y, 4)) for x, y in hole]
                    if len(h_coords) > 1 and h_coords[0] == h_coords[-1]:
                        h_coords = h_coords[:-1]
                    msp.add_lwpolyline(h_coords, close=True, dxfattribs={"layer": "INNER_CUTS"})

            if coords:
                cx = sum(pt[0] for pt in coords) / len(coords)
                cy = sum(pt[1] for pt in coords) / len(coords)
                msp.add_text(part_id, dxfattribs={"layer": "PART_LABELS", "height": 12.0}).set_placement((cx, cy))

        # Remnant cut line (if present)
        if remnant:
            if "REMNANT_CUT" not in doc.layers:
                doc.layers.add(name="REMNANT_CUT", color=5)  # Cyan
            direction = remnant.get("direction")
            if direction == "vertical":
                cut_x = float(remnant.get("cut_x", 0.0))
                msp.add_line((cut_x, 0.0), (cut_x, h), dxfattribs={"layer": "REMNANT_CUT"})
                msp.add_text(
                    f"REMNANT CUT X={cut_x:.1f} ({remnant.get('width', 0):.0f}x{remnant.get('height', 0):.0f}mm, {remnant.get('area_m2', 0):.2f}m2)",
                    dxfattribs={"layer": "REMNANT_CUT", "height": 10.0}
                ).set_placement((cut_x + 10.0, 20.0))
            elif direction == "horizontal":
                cut_y = float(remnant.get("cut_y", 0.0))
                msp.add_line((0.0, cut_y), (w, cut_y), dxfattribs={"layer": "REMNANT_CUT"})
                msp.add_text(
                    f"REMNANT CUT Y={cut_y:.1f} ({remnant.get('width', 0):.0f}x{remnant.get('height', 0):.0f}mm, {remnant.get('area_m2', 0):.2f}m2)",
                    dxfattribs={"layer": "REMNANT_CUT", "height": 10.0}
                ).set_placement((20.0, cut_y + 10.0))

        doc.saveas(output_path)
        return True

