"""
dxf_importer.py - Native 2D DXF Importer for Direct Nesting & Flat Profile Inspection
====================================================================================
Parses 2D DXF CAD drawings (LINE, ARC, CIRCLE, LWPOLYLINE, POLYLINE, SPLINE)
using ezdxf, reconstructs closed outer boundary polygons and interior holes
via Shapely, and extracts bend lines for immediate nesting and flat pattern display.
"""

import os
import math
from typing import Dict, List, Tuple, Optional, Any
import ezdxf
from shapely.geometry import Polygon, MultiPolygon, LineString, Point, box
from shapely.ops import polygonize, unary_union, linemerge


def _discretize_arc(center: Tuple[float, float], radius: float, start_deg: float, end_deg: float, num_segments: int = 24) -> List[Tuple[float, float]]:
    """Discretizes an arc into points along circumference."""
    start_rad = math.radians(start_deg)
    end_rad = math.radians(end_deg)
    if end_rad < start_rad:
        end_rad += 2.0 * math.pi
    
    sweep = end_rad - start_rad
    steps = max(4, int(num_segments * (sweep / (2.0 * math.pi))))
    pts = []
    for i in range(steps + 1):
        ang = start_rad + (sweep * i / steps)
        pts.append((center[0] + radius * math.cos(ang), center[1] + radius * math.sin(ang)))
    return pts


def _discretize_circle(center: Tuple[float, float], radius: float, num_segments: int = 36) -> List[Tuple[float, float]]:
    """Discretizes a full circle into closed polygon coordinates."""
    pts = []
    for i in range(num_segments):
        ang = 2.0 * math.pi * i / num_segments
        pts.append((center[0] + radius * math.cos(ang), center[1] + radius * math.sin(ang)))
    pts.append(pts[0])
    return pts


class Dxf2DImporter:
    """Imports 2D DXF drawings and extracts outer boundary polygon, holes, and bend lines."""

    def __init__(self, tolerance_mm: float = 0.05):
        self.tolerance_mm = tolerance_mm

    def import_dxf(self, filepath: str, default_thickness: float = 2.0, default_material: str = "Mild Steel") -> Dict[str, Any]:
        """
        Parses a 2D DXF file and returns a complete CADANEST flat pattern dictionary.
        """
        if not os.path.exists(filepath):
            return {"success": False, "error": f"File not found: {filepath}"}

        try:
            doc = ezdxf.readfile(filepath)
        except Exception as e:
            return {"success": False, "error": f"Failed to read DXF: {e}"}

        msp = doc.modelspace()

        cut_lines: List[LineString] = []
        closed_polys: List[Polygon] = []
        raw_bend_lines: List[Dict[str, Any]] = []

        BEND_KEYWORDS = {"BEND", "BENDS", "BEND_UP", "BEND_DOWN", "BENDLINE", "UP", "DOWN", "CENTER", "CENTERLINE"}

        for entity in msp:
            layer = entity.dxf.layer.upper() if hasattr(entity.dxf, "layer") else ""
            is_bend = any(kw in layer for kw in BEND_KEYWORDS)

            etype = entity.dxftype()

            if is_bend:
                if etype == "LINE":
                    p1 = (float(entity.dxf.start.x), float(entity.dxf.start.y))
                    p2 = (float(entity.dxf.end.x), float(entity.dxf.end.y))
                    direction = "DOWN" if "DOWN" in layer else "UP"
                    raw_bend_lines.append({
                        "p1": p1,
                        "p2": p2,
                        "angle": 90.0,
                        "direction": direction,
                        "radius": default_thickness,
                        "length": math.hypot(p2[0] - p1[0], p2[1] - p1[1])
                    })
                continue

            if etype == "LINE":
                p1 = (float(entity.dxf.start.x), float(entity.dxf.start.y))
                p2 = (float(entity.dxf.end.x), float(entity.dxf.end.y))
                if math.hypot(p2[0] - p1[0], p2[1] - p1[1]) > 0.001:
                    cut_lines.append(LineString([p1, p2]))

            elif etype == "ARC":
                c = (float(entity.dxf.center.x), float(entity.dxf.center.y))
                r = float(entity.dxf.radius)
                s_ang = float(entity.dxf.start_angle)
                e_ang = float(entity.dxf.end_angle)
                pts = _discretize_arc(c, r, s_ang, e_ang)
                for i in range(len(pts) - 1):
                    cut_lines.append(LineString([pts[i], pts[i+1]]))

            elif etype == "CIRCLE":
                c = (float(entity.dxf.center.x), float(entity.dxf.center.y))
                r = float(entity.dxf.radius)
                c_pts = _discretize_circle(c, r)
                closed_polys.append(Polygon(c_pts))

            elif etype in ("LWPOLYLINE", "POLYLINE"):
                try:
                    pts = []
                    if hasattr(entity, "get_points"):
                        raw_pts = entity.get_points(format="xy")
                        pts = [(float(p[0]), float(p[1])) for p in raw_pts]
                    elif hasattr(entity, "vertices"):
                        pts = [(float(v.dxf.location.x), float(v.dxf.location.y)) for v in entity.vertices]

                    if len(pts) >= 2:
                        is_closed = entity.is_closed if hasattr(entity, "is_closed") else False
                        if is_closed and len(pts) >= 3:
                            if pts[0] != pts[-1]:
                                pts.append(pts[0])
                            closed_polys.append(Polygon(pts))
                        else:
                            for i in range(len(pts) - 1):
                                if math.hypot(pts[i+1][0] - pts[i][0], pts[i+1][1] - pts[i][1]) > 0.001:
                                    cut_lines.append(LineString([pts[i], pts[i+1]]))
                except Exception:
                    pass

            elif etype == "SPLINE":
                try:
                    ctrl = [(float(p[0]), float(p[1])) for p in entity.control_points]
                    if len(ctrl) >= 2:
                        for i in range(len(ctrl) - 1):
                            cut_lines.append(LineString([ctrl[i], ctrl[i+1]]))
                except Exception:
                    pass

        polygons_found = list(closed_polys)
        if cut_lines:
            merged = linemerge(cut_lines)
            poly_gen = list(polygonize(merged))
            polygons_found.extend(poly_gen)

        if not polygons_found:
            return {
                "success": False,
                "error": "No closed 2D profiles found in DXF file. Ensure geometry forms closed loops."
            }

        valid_polys = [p for p in polygons_found if p.is_valid and p.area > 1.0]
        if not valid_polys:
            valid_polys = [p.buffer(0) for p in polygons_found if p.area > 1.0]
            valid_polys = [p for p in valid_polys if p.is_valid and p.area > 1.0]

        if not valid_polys:
            return {"success": False, "error": "Could not form valid 2D planar polygon from DXF geometry."}

        valid_polys.sort(key=lambda p: p.area, reverse=True)
        outer_poly = valid_polys[0]

        holes = []
        for p in valid_polys[1:]:
            if outer_poly.contains(p) or outer_poly.intersects(p):
                holes.append(list(p.exterior.coords))

        for interior in outer_poly.interiors:
            holes.append(list(interior.coords))

        outer_coords = list(outer_poly.exterior.coords)
        min_x, min_y, max_x, max_y = outer_poly.bounds
        dx = max_x - min_x
        dy = max_y - min_y

        base_name = os.path.splitext(os.path.basename(filepath))[0]

        flat_pattern_dict = {
            "boundary_polygon": outer_coords,
            "holes": holes,
            "bend_lines": raw_bend_lines,
            "thickness": default_thickness,
            "k_factor": 0.33
        }

        part_dict = {
            "id": f"dxf_{base_name}",
            "name": f"{base_name}.dxf",
            "shape": None,
            "flat_pattern": flat_pattern_dict,
            "is_sheet_metal": True,
            "is_dxf": True,
            "is_assembly": False,
            "quantity": 1,
            "thickness": default_thickness,
            "material": default_material,
            "bounds": (round(dx, 2), round(dy, 2), round(default_thickness, 2)),
            "bend_count": len(raw_bend_lines),
            "weight_kg": round(outer_poly.area * default_thickness * 7.85e-6, 4)
        }

        return {
            "success": True,
            "part": part_dict,
            "flat_pattern": flat_pattern_dict
        }
