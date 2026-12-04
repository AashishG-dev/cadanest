"""
broad_phase.py - R-tree Spatial Indexing for CADANEST Nesting Engine
====================================================================
Provides sub-millisecond candidate query using Shapely STRtree and
two-stage bounding box rejection before expensive polygon intersection.
"""

from typing import List, Tuple, Optional
from shapely.geometry import Polygon
from shapely.strtree import STRtree


class SpatialIndex:
    """Fast spatial acceleration structure for placed nesting polygons."""

    def __init__(self):
        self._polygons: List[Polygon] = []
        self._bounds: List[Tuple[float, float, float, float]] = []
        self._tree: Optional[STRtree] = None
        self._dirty: bool = False

    def insert(self, poly: Polygon):
        """Inserts a placed polygon and tracks its bounding box."""
        self._polygons.append(poly)
        self._bounds.append(poly.bounds)
        self._dirty = True

    def _rebuild_tree_if_needed(self):
        if self._dirty and self._polygons:
            self._tree = STRtree(self._polygons)
            self._dirty = False

    def query_candidates(self, query_poly: Polygon, query_bounds: Optional[Tuple[float, float, float, float]] = None) -> List[int]:
        """
        Returns indices of placed polygons that could potentially overlap with query_poly.
        Applies AABB pre-filtering followed by STRtree query.
        """
        if not self._polygons:
            return []

        q_minx, q_miny, q_maxx, q_maxy = query_bounds or query_poly.bounds

        # If few polygons, simple bounding box scan is faster than rebuilding STRtree
        if len(self._polygons) <= 10:
            candidates = []
            for i, (p_minx, p_miny, p_maxx, p_maxy) in enumerate(self._bounds):
                if q_minx >= p_maxx - 1e-4 or q_maxx <= p_minx + 1e-4 or q_miny >= p_maxy - 1e-4 or q_maxy <= p_miny + 1e-4:
                    continue
                candidates.append(i)
            return candidates

        self._rebuild_tree_if_needed()
        if self._tree is None:
            return []

        try:
            tree_matches = self._tree.query(query_poly)
            # Filter matches with exact AABB overlap check
            candidates = []
            for idx in tree_matches:
                p_minx, p_miny, p_maxx, p_maxy = self._bounds[idx]
                if q_minx >= p_maxx - 1e-4 or q_maxx <= p_minx + 1e-4 or q_miny >= p_maxy - 1e-4 or q_maxy <= p_miny + 1e-4:
                    continue
                candidates.append(idx)
            return candidates
        except Exception:
            return list(range(len(self._polygons)))

    @property
    def count(self) -> int:
        return len(self._polygons)

    @property
    def polygons(self) -> List[Polygon]:
        return self._polygons

    @property
    def bounds(self) -> List[Tuple[float, float, float, float]]:
        return self._bounds
