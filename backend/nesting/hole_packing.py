"""
hole_packing.py - Part-in-Part Interior Hole Packing for CADANEST
================================================================
Maximizes material utilization by packing smaller components inside large
internal cutouts / window openings of previously placed parts.
"""

from typing import List, Tuple, Optional, Dict, Any
from shapely.geometry import Polygon
from shapely.affinity import translate, rotate

from .geometry import NestingItem
from .broad_phase import SpatialIndex
from .collision import CollisionEngine


class HolePacker:
    """Detects nestable holes in placed parts and packs eligible smaller parts inside them."""

    def __init__(self, min_hole_area: float = 400.0):
        self.min_hole_area = min_hole_area

    def try_pack_in_holes(
        self,
        item: NestingItem,
        placed_holes: List[Polygon],
        hole_spatial_index: SpatialIndex,
    ) -> Optional[Tuple[float, float, float, Polygon]]:
        """
        Attempts to pack item inside any of the available interior holes.
        The placed item must be completely contained within the hole and not
        intersect any other item already nested inside that hole.
        """
        if not placed_holes:
            return None

        # Sort holes by area descending
        suitable_holes = [h for h in placed_holes if h.area >= item.area * 1.1]
        if not suitable_holes:
            return None

        base_poly = item.simplified_polygon

        for hole in suitable_holes:
            h_minx, h_miny, h_maxx, h_maxy = hole.bounds

            for theta in item.allowed_rotations:
                r_poly = rotate(base_poly, theta, origin=(0, 0), use_radians=True) if abs(theta) > 1e-4 else base_poly
                r_minx, r_miny, r_maxx, r_maxy = r_poly.bounds
                width = r_maxx - r_minx
                height = r_maxy - r_miny

                if width > (h_maxx - h_minx) or height > (h_maxy - h_miny):
                    continue

                # Probe anchor inside hole: bottom-left with margin
                dx = h_minx + 5.0 - r_minx
                dy = h_miny + 5.0 - r_miny

                t_poly = translate(r_poly, dx, dy)
                # Must be strictly within hole with at least 5mm clearance to hole walls
                buffered_t_poly = t_poly.buffer(5.0) if hasattr(t_poly, "buffer") else t_poly
                if hole.contains(buffered_t_poly) or (hole.contains(t_poly) and hole.distance(t_poly) >= 4.9):
                    tb = t_poly.bounds
                    # Check collision with other parts in holes with 5mm spacing
                    if not CollisionEngine.check_collision(t_poly, tb, hole_spatial_index, margin_buffer=5.0):
                        placed_exact = translate(
                            rotate(item.polygon, theta, origin=(0, 0), use_radians=True),
                            dx,
                            dy,
                        )
                        return dx, dy, theta, placed_exact

        return None
