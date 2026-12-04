"""
backend/domain/sheetmetal.py - Strongly-Typed Sheet Metal Domain Models
======================================================================
Reverse-engineered 1:1 from Siemens Solid Edge SheetMetal Type Library:
  - SolidEdgePart.SheetMetalDocument
  - SolidEdgePart.FlatPattern & FlatPatternModels
  - SolidEdgeConstants.FeatureTypeConstants (igNormalBendFeature, igJogFeature, etc.)
  - SolidEdgeConstants.SheetMetalConstants (igDelSystemRelief = 190)

Defines kinematic graph nodes, analytical curve loops, and deformation models
for zero-boolean mid-surface unfolding and direct CAM serialization.
"""

from dataclasses import dataclass, field
from enum import Enum
from typing import List, Tuple, Dict, Any, Optional
import math


class BendDirection(str, Enum):
    """Bending direction relative to the sheet reference normal."""
    UP = "UP"
    DOWN = "DOWN"
    FLAT = "FLAT"


class FeatureType(str, Enum):
    """
    Sheet metal feature classifications matching Solid Edge FeatureTypeConstants.
    Reference: documentation/solid_edge_flattening_deep_dive/raw_dll_code/SolidEdge_Constants_and_Enums.cs
    """
    NORMAL_BEND = "igNormalBendFeature"       # Standard cylindrical bend (90, acute, obtuse)
    JOG = "igJogFeature"                       # Dual opposing bend step
    HEM = "igHemFeature"                       # Folded hem (closed, open, teardrop, curl)
    LOFTED_FLANGE = "igLoftedFlangeFeature"   # Rule-based developable lofted bend
    RELIEF_PATCH = "igReliefPatchFeature"     # Corner / bend relief feature
    DIMPLE = "igDimpleFeature"                 # Non-developable formed emboss
    LOUVER = "igLouverFeature"                 # Slit and formed airflow vent
    BEAD = "igBeadFeature"                     # Stiffener rib / bead
    DRAWN_CUTOUT = "igDrawnCutoutFeature"     # Deformed hole / extrusion


class ReliefType(str, Enum):
    """Relief geometry types matching Solid Edge parametric relief features."""
    CORNER_RELIEF = "CORNER_RELIEF"
    BEND_RELIEF_TEAR = "BEND_RELIEF_TEAR"
    BEND_RELIEF_RECT = "BEND_RELIEF_RECT"
    BEND_RELIEF_ROUND = "BEND_RELIEF_ROUND"


class CurveType(str, Enum):
    """Exact analytical 2D curve geometry."""
    LINE_SEGMENT = "LINE"
    CIRCULAR_ARC = "ARC"
    FULL_CIRCLE = "CIRCLE"
    ELLIPSE = "ELLIPSE"
    SPLINE = "SPLINE"


class LoopType(str, Enum):
    """
    Boundary classification matching Solid Edge FlatPattern.GetClosedLoops(Layer):
      - Layer 1 = OUTER_BOUNDARY (external blank boundary)
      - Layer 2 = INTERNAL_CUTOUT (interior pierced cutouts, slots, holes)
      - Layer 3 = FORMING_ETCH (etched boundaries of non-developable forms)
    """
    OUTER_BOUNDARY = "OUTER_BOUNDARY"    # Solid Edge Layer 1
    INTERNAL_CUTOUT = "INTERNAL_CUTOUT"  # Solid Edge Layer 2
    FORMING_ETCH = "FORMING_ETCH"        # Solid Edge CAM Etch Layer


@dataclass
class AnalyticalCurve:
    """Exact analytical 2D geometric primitive (Zero chordal faceting)."""
    curve_type: CurveType
    start_point: Tuple[float, float]
    end_point: Tuple[float, float]
    center_point: Optional[Tuple[float, float]] = None
    radius: Optional[float] = None
    start_angle_deg: Optional[float] = None
    end_angle_deg: Optional[float] = None
    clockwise: bool = False

    @property
    def length(self) -> float:
        if self.curve_type == CurveType.LINE_SEGMENT:
            return math.hypot(self.end_point[0] - self.start_point[0], self.end_point[1] - self.start_point[1])
        elif self.curve_type in (CurveType.CIRCULAR_ARC, CurveType.FULL_CIRCLE) and self.radius is not None:
            if self.curve_type == CurveType.FULL_CIRCLE:
                return 2.0 * math.pi * self.radius
            sweep = ((self.end_angle_deg or 0.0) - (self.start_angle_deg or 0.0)) % 360.0
            return math.radians(sweep) * self.radius
        return math.hypot(self.end_point[0] - self.start_point[0], self.end_point[1] - self.start_point[1])

    def to_points(self, tolerance_mm: float = 0.05) -> List[Tuple[float, float]]:
        """Discretizes curve into polyline points only when needed by legacy polygon APIs."""
        if self.curve_type == CurveType.LINE_SEGMENT:
            return [self.start_point, self.end_point]
        elif self.curve_type in (CurveType.CIRCULAR_ARC, CurveType.FULL_CIRCLE) and self.center_point and self.radius:
            cx, cy = self.center_point
            r = self.radius
            if self.curve_type == CurveType.FULL_CIRCLE:
                steps = max(24, int(2.0 * math.pi * r / tolerance_mm))
                return [(cx + r * math.cos(2 * math.pi * i / steps),
                         cy + r * math.sin(2 * math.pi * i / steps)) for i in range(steps + 1)]
            
            s_deg = self.start_angle_deg or 0.0
            e_deg = self.end_angle_deg or 360.0
            sweep = (e_deg - s_deg) % 360.0
            steps = max(8, int(math.radians(sweep) * r / tolerance_mm))
            pts = []
            if not self.clockwise:
                # Step CCW from s_deg to e_deg
                for i in range(steps + 1):
                    cur_ang = math.radians(s_deg + sweep * (i / steps))
                    pts.append((cx + r * math.cos(cur_ang), cy + r * math.sin(cur_ang)))
            else:
                # Step CW from e_deg to s_deg
                for i in range(steps + 1):
                    cur_ang = math.radians(e_deg - sweep * (i / steps))
                    pts.append((cx + r * math.cos(cur_ang), cy + r * math.sin(cur_ang)))
            return pts
        return [self.start_point, self.end_point]

    def to_dict(self) -> Dict[str, Any]:
        return {
            "curve_type": self.curve_type.value,
            "start": [round(v, 4) for v in self.start_point],
            "end": [round(v, 4) for v in self.end_point],
            "center": [round(v, 4) for v in self.center_point] if self.center_point else None,
            "radius": round(self.radius, 4) if self.radius is not None else None,
            "start_angle_deg": round(self.start_angle_deg, 2) if self.start_angle_deg is not None else None,
            "end_angle_deg": round(self.end_angle_deg, 2) if self.end_angle_deg is not None else None,
            "clockwise": self.clockwise,
            "length": round(self.length, 4)
        }


@dataclass
class LoopModel:
    """A closed 2D boundary loop composed of analytical curves."""
    loop_type: LoopType
    curves: List[AnalyticalCurve] = field(default_factory=list)
    is_closed: bool = True

    @property
    def total_length(self) -> float:
        return sum(c.length for c in self.curves)

    def to_polyline_coords(self) -> List[Tuple[float, float]]:
        """Converts to polyline coordinates for rendering or bounding-box computation."""
        pts: List[Tuple[float, float]] = []
        for c in self.curves:
            sub = c.to_points()
            if not pts:
                pts.extend(sub)
            else:
                pts.extend(sub[1:])
        return pts

    def bounds(self) -> Tuple[float, float, float, float]:
        """Calculates (min_x, min_y, max_x, max_y)."""
        pts = self.to_polyline_coords()
        if not pts:
            return (0.0, 0.0, 0.0, 0.0)
        xs = [p[0] for p in pts]
        ys = [p[1] for p in pts]
        return (min(xs), min(ys), max(xs), max(ys))

    def to_dict(self) -> Dict[str, Any]:
        return {
            "loop_type": self.loop_type.value,
            "curves_count": len(self.curves),
            "total_length": round(self.total_length, 4),
            "bounds": [round(v, 3) for v in self.bounds()],
            "curves": [c.to_dict() for c in self.curves]
        }


@dataclass
class BendLineAnnotation:
    """Exact 2D bend centerline and tangent boundary lines in flat pattern space."""
    start_point: Tuple[float, float]
    end_point: Tuple[float, float]
    angle_deg: float
    radius: float
    direction: BendDirection
    bend_allowance: float
    bend_deduction: float = 0.0
    k_factor: float = 0.44
    bend_id: str = ""
    feature_type: FeatureType = FeatureType.NORMAL_BEND
    tangent_in_start: Optional[Tuple[float, float]] = None
    tangent_in_end: Optional[Tuple[float, float]] = None
    tangent_out_start: Optional[Tuple[float, float]] = None
    tangent_out_end: Optional[Tuple[float, float]] = None

    @property
    def length(self) -> float:
        dx = self.end_point[0] - self.start_point[0]
        dy = self.end_point[1] - self.start_point[1]
        return math.hypot(dx, dy)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "bend_id": self.bend_id,
            "start": [round(v, 4) for v in self.start_point],
            "end": [round(v, 4) for v in self.end_point],
            "angle_deg": round(self.angle_deg, 2),
            "radius": round(self.radius, 4),
            "direction": self.direction.value,
            "bend_allowance": round(self.bend_allowance, 4),
            "bend_deduction": round(self.bend_deduction, 4),
            "k_factor": round(self.k_factor, 4),
            "length": round(self.length, 4),
            "feature_type": self.feature_type.value
        }


@dataclass
class FlangeNode:
    """Planar sheet metal flange in the kinematic adjacency graph."""
    face_id: int
    topo_face: Any = None                   # TopoDS_Face
    area: float = 0.0
    normal: Tuple[float, float, float] = (0.0, 0.0, 1.0)
    origin: Tuple[float, float, float] = (0.0, 0.0, 0.0)
    vx: Tuple[float, float, float] = (1.0, 0.0, 0.0)
    vy: Tuple[float, float, float] = (0.0, 1.0, 0.0)
    boundary_loops: List[LoopModel] = field(default_factory=list)
    is_root: bool = False
    parent_bend_id: Optional[int] = None
    children_bends: List[int] = field(default_factory=list)
    accumulated_transform: Any = None        # gp_Trsf


@dataclass
class BendJoint:
    """Cylindrical/conical developable bend connecting two flanges."""
    bend_id: int
    topo_face: Any = None                    # TopoDS_Face
    flange_in_id: int = -1
    flange_out_id: int = -1
    axis_origin: Tuple[float, float, float] = (0.0, 0.0, 0.0)
    axis_direction: Tuple[float, float, float] = (0.0, 0.0, 1.0)
    bend_angle_rad: float = math.pi / 2.0
    bend_angle_deg: float = 90.0
    bend_radius: float = 1.0
    direction: BendDirection = BendDirection.UP
    k_factor: float = 0.44
    bend_allowance: float = 0.0
    bend_deduction: float = 0.0
    unfold_transform: Any = None             # gp_Trsf
    feature_type: FeatureType = FeatureType.NORMAL_BEND


@dataclass
class ReliefPatch:
    """Parametric corner/bend relief feature matching Solid Edge igDelSystemRelief."""
    relief_id: int
    topo_face: Any = None
    relief_type: ReliefType = ReliefType.CORNER_RELIEF
    adjoining_flange_ids: List[int] = field(default_factory=list)


@dataclass
class FormingFeature:
    """Non-developable formed shape projected onto flat pattern CAM etch layer."""
    feature_id: int
    feature_type: FeatureType
    center_3d: Tuple[float, float, float]
    center_2d: Tuple[float, float]
    etch_loops: List[LoopModel] = field(default_factory=list)


@dataclass
class FlatPatternResult:
    """
    Complete canonical result of 1:1 Solid Edge Flat Pattern Unfolding.
    Completely zero boolean union; 100% exact analytical B-Rep loops.
    """
    status: str                              # "success" | "error" | "unsupported"
    outer_boundary: Optional[LoopModel] = None
    internal_cutouts: List[LoopModel] = field(default_factory=list)
    bend_lines: List[BendLineAnnotation] = field(default_factory=list)
    forming_etches: List[LoopModel] = field(default_factory=list)
    thickness: float = 2.0
    material: str = "Steel"
    k_factor: float = 0.44
    k_factor_mode: str = "DIN_6935"
    unfold_time_ms: float = 0.0
    error_message: str = ""
    validation_warnings: List[str] = field(default_factory=list)

    @property
    def success(self) -> bool:
        return self.status == "success" and self.outer_boundary is not None

    @property
    def bounds(self) -> Tuple[float, float, float, float]:
        if not self.outer_boundary:
            return (0.0, 0.0, 0.0, 0.0)
        return self.outer_boundary.bounds()

    @property
    def width(self) -> float:
        minx, miny, maxx, maxy = self.bounds
        return round(maxx - minx, 4)

    @property
    def height(self) -> float:
        minx, miny, maxx, maxy = self.bounds
        return round(maxy - miny, 4)

    @property
    def hole_count(self) -> int:
        return len(self.internal_cutouts)

    def to_flat_pattern(self) -> Any:
        """
        Converts the analytical FlatPatternResult to the in-memory FlatPattern dataclass
        expected by the PySide6 UI and Nesting Engine without disk I/O.
        """
        from shapely.geometry import Polygon
        from sheetmetal.flat_pattern import FlatPattern, BendLine

        outer_pts = self.outer_boundary.to_polyline_coords() if self.outer_boundary else []
        if len(outer_pts) >= 3:
            outer_poly = Polygon(outer_pts)
            if not outer_poly.is_valid:
                outer_poly = outer_poly.buffer(0)
        else:
            outer_poly = Polygon()

        if hasattr(outer_poly, "geoms"):
            all_outers = [g for g in outer_poly.geoms if isinstance(g, Polygon)]
            main_outer = max(all_outers, key=lambda p: p.area) if all_outers else Polygon()
        else:
            all_outers = [outer_poly] if outer_poly and not outer_poly.is_empty else []
            main_outer = outer_poly

        hole_polys = []
        for h_loop in self.internal_cutouts:
            pts = h_loop.to_polyline_coords()
            if len(pts) >= 3:
                if pts[0] != pts[-1]:
                    pts.append(pts[0])
                h_poly = Polygon(pts)
                if not h_poly.is_valid:
                    h_poly = h_poly.buffer(0)
                if hasattr(h_poly, "geoms"):
                    for g in h_poly.geoms:
                        if isinstance(g, Polygon) and g.area > 0.01:
                            hole_polys.append(g)
                elif isinstance(h_poly, Polygon) and h_poly.area > 0.01:
                    hole_polys.append(h_poly)

        b_lines = []
        for b in self.bend_lines:
            bl = BendLine(
                start_point=b.start_point,
                end_point=b.end_point,
                angle_deg=b.angle_deg,
                radius=b.radius,
                direction=b.direction.value if hasattr(b.direction, "value") else str(b.direction),
                bend_allowance=b.bend_allowance,
                bend_id=b.bend_id
            )
            b_lines.append(bl)

        return FlatPattern(
            outer_polygon=main_outer,
            holes=hole_polys,
            bend_lines=b_lines,
            thickness=self.thickness,
            k_factor=self.k_factor,
            outer_polygons=all_outers
        )

    def to_dict(self) -> Dict[str, Any]:
        return {
            "status": self.status,
            "success": self.success,
            "error_message": self.error_message,
            "unfold_time_ms": round(self.unfold_time_ms, 2),
            "thickness": round(self.thickness, 4),
            "material": self.material,
            "k_factor": round(self.k_factor, 4),
            "k_factor_mode": self.k_factor_mode,
            "width": self.width,
            "height": self.height,
            "bounds": [round(v, 4) for v in self.bounds],
            "holes_count": self.hole_count,
            "bends_count": len(self.bend_lines),
            "outer_boundary": self.outer_boundary.to_dict() if self.outer_boundary else None,
            "internal_cutouts": [h.to_dict() for h in self.internal_cutouts],
            "bend_lines": [b.to_dict() for b in self.bend_lines],
            "forming_etches": [f.to_dict() for f in self.forming_etches],
            "validation_warnings": self.validation_warnings
        }
