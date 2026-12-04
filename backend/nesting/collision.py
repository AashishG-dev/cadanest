"""
collision.py - Collision Detection and Clearance Verification for CADANEST
===========================================================================
Ensures placed parts strictly observe:
  - Part-to-part minimum spacing (laser beam clearance)
  - Sheet margin clamp (parts never protrude past usable sheet envelope)
  - Multi-tier fast-fail checks (AABB -> Coarse Poly -> Exact Poly)
"""

from typing import Tuple, List, Optional
from shapely.geometry import Polygon
from .broad_phase import SpatialIndex


class CollisionEngine:
    """Rigorous collision and boundary validation engine."""

    @staticmethod
    def is_within_sheet(
        poly_bounds: Tuple[float, float, float, float],
        sheet_w: float,
        sheet_h: float,
        margin: float,
    ) -> bool:
        """Fast AABB check to confirm part is entirely within usable sheet margins."""
        minx, miny, maxx, maxy = poly_bounds
        if minx < margin - 1e-4 or miny < margin - 1e-4:
            return False
        if maxx > sheet_w - margin + 1e-4 or maxy > sheet_h - margin + 1e-4:
            return False
        return True

    @staticmethod
    def check_collision(
        candidate_poly: Polygon,
        candidate_bounds: Tuple[float, float, float, float],
        spatial_index: SpatialIndex,
        margin_buffer: float = 0.0,
    ) -> bool:
        """
        True if candidate_poly intersects any already placed polygon.
        Uses broad-phase AABB query followed by narrow-phase Shapely intersection.
        """
        check_poly = candidate_poly if margin_buffer <= 1e-4 else candidate_poly.buffer(margin_buffer)
        check_bounds = candidate_bounds if margin_buffer <= 1e-4 else check_poly.bounds

        candidate_indices = spatial_index.query_candidates(check_poly, check_bounds)
        if not candidate_indices:
            return False

        placed_polys = spatial_index.polygons
        for idx in candidate_indices:
            placed = placed_polys[idx]
            # If candidate intersects placed polygon and does not merely touch edge-to-edge
            if check_poly.intersects(placed) and not check_poly.touches(placed):
                return True

        return False
