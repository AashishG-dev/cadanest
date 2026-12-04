"""
flat_pattern.py - In-Memory Flat Pattern Data Model for CADANEST
================================================================
Eliminates the DXF file round-trip by providing a canonical in-memory representation:
  - Outer boundary: Shapely Polygon (exact 2D contour)
  - Internal cutouts: List of Shapely Polygons (holes, slots, cutouts)
  - Bend lines: Centerlines with angle, radius, and UP/DOWN bending direction
  - Directly consumable by the Nesting Engine without re-parsing from disk!
"""

from dataclasses import dataclass, field
from typing import List, Tuple, Dict, Any, Optional

from shapely.geometry import Polygon, LineString
from .kfactor import KFactorDecision


@dataclass
class BendLine:
    """A 2D bend line in flat pattern space."""
    start_point: Tuple[float, float]
    end_point: Tuple[float, float]
    angle_deg: float
    radius: float
    direction: str = "UP"  # "UP" or "DOWN"
    bend_allowance: float = 0.0
    bend_id: str = ""

    @property
    def length(self) -> float:
        dx = self.end_point[0] - self.start_point[0]
        dy = self.end_point[1] - self.start_point[1]
        return (dx*dx + dy*dy) ** 0.5

    def to_dict(self) -> Dict[str, Any]:
        return {
            "start": [round(v, 3) for v in self.start_point],
            "end": [round(v, 3) for v in self.end_point],
            "angle_deg": round(self.angle_deg, 2),
            "radius": round(self.radius, 3),
            "direction": self.direction,
            "bend_allowance": round(self.bend_allowance, 3),
            "length": round(self.length, 3),
            "bend_id": self.bend_id,
        }


@dataclass
class FlatPattern:
    """Canonical in-memory flat pattern model."""
    outer_polygon: Polygon
    holes: List[Polygon] = field(default_factory=list)
    bend_lines: List[BendLine] = field(default_factory=list)
    thickness: float = 2.0
    k_factor: float = 0.44
    k_decision: Optional[KFactorDecision] = None
    source_file: str = ""
    part_id: str = ""
    outer_polygons: List[Polygon] = field(default_factory=list)

    @property
    def all_outer_polygons(self) -> List[Polygon]:
        if self.outer_polygons:
            return self.outer_polygons
        if hasattr(self.outer_polygon, "geoms"):
            return [g for g in self.outer_polygon.geoms if isinstance(g, Polygon)]
        elif self.outer_polygon:
            return [self.outer_polygon]
        return []

    @property
    def width(self) -> float:
        minx, miny, maxx, maxy = self.outer_polygon.bounds
        return round(maxx - minx, 3)

    @property
    def height(self) -> float:
        minx, miny, maxx, maxy = self.outer_polygon.bounds
        return round(maxy - miny, 3)

    @property
    def area(self) -> float:
        return round(self.outer_polygon.area, 2)

    @property
    def perimeter(self) -> float:
        if hasattr(self.outer_polygon, "exterior"):
            return round(self.outer_polygon.exterior.length, 2)
        elif hasattr(self.outer_polygon, "geoms"):
            return round(sum(p.exterior.length for p in self.outer_polygon.geoms if hasattr(p, "exterior")), 2)
        return 0.0

    @property
    def hole_count(self) -> int:
        return len(self.holes)

    @property
    def polygon(self) -> Polygon:
        """Returns the full Shapely Polygon with all holes."""
        return self.to_shapely_with_holes()

    def to_shapely_with_holes(self):
        """Returns a single Shapely Polygon or MultiPolygon with all internal holes punch-cut into it."""
        if hasattr(self.outer_polygon, "geoms"):
            from shapely.ops import unary_union
            punched = []
            for g in self.outer_polygon.geoms:
                g_holes = [h.exterior.coords for h in self.holes if h and not h.is_empty and (g.contains(h.centroid) or g.intersects(h))]
                p = Polygon(g.exterior.coords, holes=g_holes if g_holes else None)
                if not p.is_valid:
                    p = p.buffer(0)
                punched.append(p)
            return unary_union(punched)
        else:
            interior_rings = [h.exterior.coords for h in self.holes if h and not h.is_empty]
            poly = Polygon(self.outer_polygon.exterior.coords, holes=interior_rings if interior_rings else None)
            if not poly.is_valid:
                poly = poly.buffer(0)
            return poly

    def to_dict(self) -> Dict[str, Any]:
        return {
            "part_id": self.part_id,
            "source_file": self.source_file,
            "width": self.width,
            "height": self.height,
            "area": self.area,
            "perimeter": self.perimeter,
            "hole_count": self.hole_count,
            "bend_lines_count": len(self.bend_lines),
            "thickness": self.thickness,
            "k_factor": self.k_factor,
            "k_decision": self.k_decision.to_dict() if self.k_decision else None,
            "bend_lines": [bl.to_dict() for bl in self.bend_lines],
        }
