"""
blf.py - Bottom-Left-Fill (BLF) Placement Heuristic for CADANEST
================================================================
Implements an accelerated Bottom-Left-Fill algorithm with:
  - Strict adjacent-only anchor generation (p.maxx + spacing, p.miny), (p.minx, p.maxy + spacing),
    and margin aligners (p.maxx + spacing, margin), (margin, p.maxy + spacing)
  - 4-way orthogonal rotation evaluation (0°, 90°, 180°, 270°) at every candidate anchor
  - Iterative leftward (-X) and downward (-Y) sliding compaction with multi-step precision (5mm -> 1mm -> 0.2mm)
  - Pre-buffered rotation footprints eliminating Shapely GIL contention
"""

import math
from typing import List, Tuple, Optional, Dict, Any, Set

from shapely.geometry import Polygon, Point, box
from shapely.affinity import translate, rotate

from .geometry import NestingItem, RotationVariant
from .broad_phase import SpatialIndex
from .collision import CollisionEngine


class BottomLeftFiller:
    """High-performance Bottom-Left-Fill nesting placer."""

    def __init__(
        self,
        sheet_w: float,
        sheet_h: float,
        margin: float = 5.0,
        spacing: float = 5.0,
        min_step: float = 1.0,
        sheet_cutout_w: float = 0.0,
        sheet_cutout_h: float = 0.0,
    ):
        self.sheet_w = float(sheet_w)
        self.sheet_h = float(sheet_h)
        self.margin = max(0.0, float(margin))
        self.spacing = max(0.0, float(spacing))
        self.min_step = float(min_step)
        self.sheet_cutout_w = float(sheet_cutout_w)
        self.sheet_cutout_h = float(sheet_cutout_h)
        self.usable_w = max(0.0, self.sheet_w - 2.0 * self.margin)
        self.usable_h = max(0.0, self.sheet_h - 2.0 * self.margin)
        sheet_box = box(self.margin, self.margin, self.sheet_w - self.margin, self.sheet_h - self.margin)
        if self.sheet_cutout_w > 0.0 and self.sheet_cutout_h > 0.0:
            cut_box = box(
                self.sheet_w - self.margin - self.sheet_cutout_w,
                self.sheet_h - self.margin - self.sheet_cutout_h,
                self.sheet_w,
                self.sheet_h,
            )
            self.prep_sheet = sheet_box.difference(cut_box)
        else:
            self.prep_sheet = sheet_box

    def build_candidate_anchors(
        self,
        spatial_index: SpatialIndex,
        hole_polygons: Optional[List[Polygon]] = None,
    ) -> List[Tuple[float, float]]:
        """
        Generates comprehensive candidate anchor (X, Y) points:
          1. Sheet origin: (margin, margin)
          2. For each placed part:
             - Bottom margin shelf: (p.maxx + spacing, margin)
             - Left margin shelf: (margin, p.maxy + spacing)
             - Adjacent right: (p.maxx + spacing, p.miny)
             - Adjacent top: (p.minx, p.maxy + spacing)
          3. Multi-part composite step corners (between every pair of placed parts):
             - (p_i.maxx + spacing, p_j.maxy + spacing)
             - (p_i.minx, p_j.maxy + spacing)
             - (p_i.maxx + spacing, p_j.miny)
          4. Reflex / concave pocket vertices of placed polygons
          5. Interior holes: (h.minx, h.miny)
        """
        anchors: Set[Tuple[float, float]] = set()
        anchors.add((self.margin, self.margin))

        sp = self.spacing
        bounds = spatial_index.bounds

        # Single-part anchors
        for minx, miny, maxx, maxy in bounds:
            anchors.add((maxx + sp, self.margin))
            anchors.add((self.margin, maxy + sp))
            anchors.add((maxx + sp, miny))
            anchors.add((minx, maxy + sp))

        # Multi-part composite step corners
        n_bounds = len(bounds)
        for i in range(n_bounds):
            bi_minx, bi_miny, bi_maxx, bi_maxy = bounds[i]
            for j in range(n_bounds):
                bj_minx, bj_miny, bj_maxx, bj_maxy = bounds[j]
                anchors.add((bi_maxx + sp, bj_maxy + sp))
                anchors.add((bi_minx, bj_maxy + sp))
                anchors.add((bi_maxx + sp, bj_miny))

        # Reflex vertices / concave pockets of placed polygons
        for poly in spatial_index.polygons:
            if hasattr(poly, "exterior") and poly.exterior:
                coords = list(poly.exterior.coords)
                n_coords = len(coords) - 1
                if n_coords >= 4:
                    for k in range(n_coords):
                        p_prev = coords[(k - 1) % n_coords]
                        p_curr = coords[k]
                        p_next = coords[(k + 1) % n_coords]
                        # Cross product to detect reflex (inward) vertices
                        cross = (p_curr[0] - p_prev[0]) * (p_next[1] - p_curr[1]) - (p_curr[1] - p_prev[1]) * (p_next[0] - p_curr[0])
                        if cross < -1e-3:  # Reflex corner
                            vx, vy = p_curr[0], p_curr[1]
                            anchors.add((vx + sp, vy + sp))
                            anchors.add((vx, vy + sp))
                            anchors.add((vx + sp, vy))

        if hole_polygons:
            for hole in hole_polygons:
                h_minx, h_miny, _, _ = hole.bounds
                anchors.add((h_minx, h_miny))

        # Filter out anchors that fall outside usable sheet limits
        valid_anchors = []
        for ax, ay in anchors:
            if (
                self.margin - 1e-4 <= ax <= self.sheet_w - self.margin + 1e-4
                and self.margin - 1e-4 <= ay <= self.sheet_h - self.margin + 1e-4
            ):
                valid_anchors.append((ax, ay))

        # Sort candidate anchors by bottom-left priority: (x + y, y, x)
        valid_anchors.sort(key=lambda pt: (pt[0] + pt[1], pt[1], pt[0]))
        return valid_anchors

    def build_anchor_points(
        self,
        spatial_index: SpatialIndex,
        hole_polygons: Optional[List[Polygon]] = None,
    ) -> Tuple[List[float], List[float]]:
        """
        Legacy projection interface returning (x_candidates, y_candidates).
        """
        anchors = self.build_candidate_anchors(spatial_index, hole_polygons)
        x_cands = sorted(list({pt[0] for pt in anchors}))
        y_cands = sorted(list({pt[1] for pt in anchors}))
        return x_cands, y_cands

    def find_best_placement(
        self,
        item: NestingItem,
        spatial_index: SpatialIndex,
        x_cands: Optional[List[float]] = None,
        y_cands: Optional[List[float]] = None,
        anchor_points: Optional[List[Tuple[float, float]]] = None,
    ) -> Optional[Tuple[float, float, float, Polygon]]:
        """
        Finds the optimal collision-free position for item on the sheet.
        Evaluates candidate anchors and all 4 orthogonal rotations (0°, 90°, 180°, 270°),
        minimizes overall layout bounding envelope, and applies sliding compaction.
        Returns: (best_x, best_y, best_rotation_rad, transformed_polygon) or None if no fit.
        """
        if anchor_points is None:
            anchor_points = self.build_candidate_anchors(spatial_index)

        best_x: Optional[float] = None
        best_y: Optional[float] = None
        best_theta: Optional[float] = None
        best_poly: Optional[Polygon] = None
        best_score = float("inf")

        sp = self.spacing

        # Evaluate 4 orthogonal rotations unless grain locked
        if getattr(item, "grain_locked", False):
            eval_rotations = [0.0, math.pi] if 0.0 in item.allowed_rotations else item.allowed_rotations
        else:
            eval_rotations = [0.0, math.pi / 2, math.pi, 3 * math.pi / 2]

        cur_maxx = max([b[2] for b in spatial_index.bounds], default=0.0)
        cur_maxy = max([b[3] for b in spatial_index.bounds], default=0.0)

        # Buffer spacing tolerance: use sp - 0.05 to prevent floating-point false-positives
        buf_sp = max(0.0, sp - 0.05)

        for ax, ay in anchor_points:
            for theta in eval_rotations:
                # Instant lookup of pre-buffered rotation footprint from cache
                variant = item.get_rotation_variant(theta, buf_sp)
                r_poly = variant.polygon
                r_buffered = variant.buffered_polygon
                width = variant.width
                height = variant.height
                r_minx, r_miny, _, _ = variant.bounds

                # Sheet capacity check
                if ax + width > self.sheet_w - self.margin + 1e-3:
                    continue
                if ay + height > self.sheet_h - self.margin + 1e-3:
                    continue

                dx = ax - r_minx
                dy = ay - r_miny

                # Clearance check with pre-buffered footprint
                t_buf = translate(r_buffered, dx, dy)
                if CollisionEngine.check_collision(t_buf, t_buf.bounds, spatial_index, margin_buffer=0.0):
                    continue

                # Iterative leftward (-X) and downward (-Y) sliding compaction
                sq_x, sq_y, sq_poly = self._compact_slide(r_poly, r_buffered, dx, dy, spatial_index)
                sq_bounds = sq_poly.bounds

                # Metric: minimize overall layout bounding envelope
                # Keeps parts clustered tightly into a compact block at bottom-left
                env_w = max(cur_maxx, sq_bounds[2])
                env_h = max(cur_maxy, sq_bounds[3])
                envelope_area = env_w * env_h

                # Score: primary is envelope area, secondary is bottom-left position
                score = envelope_area + 0.05 * (sq_bounds[2] + sq_bounds[3]) + 0.01 * (sq_bounds[1] * 1.5 + sq_bounds[0])

                if score < best_score:
                    best_score = score
                    best_x, best_y, best_theta = sq_x, sq_y, theta
                    best_poly = sq_poly

        if best_theta is not None and best_x is not None and best_y is not None:
            placed_exact = translate(
                rotate(item.polygon, best_theta, origin=(0, 0), use_radians=True),
                best_x,
                best_y,
            )
            return best_x, best_y, best_theta, placed_exact

        return None

    def _compact_slide(
        self,
        r_poly: Polygon,
        r_buffered: Polygon,
        dx: float,
        dy: float,
        spatial_index: SpatialIndex,
    ) -> Tuple[float, float, Polygon]:
        """
        Slides placed polygon towards (margin, margin) as far as clearance permits.
        Performs iterative sliding steps: move -X by 5.0mm, 1.0mm, 0.2mm increments until narrow-phase collision,
        then step back one increment. Repeats for -Y.
        """
        if spatial_index.count == 0:
            b = r_poly.bounds
            off_x = self.margin - b[0]
            off_y = self.margin - b[1]
            return off_x, off_y, translate(r_poly, off_x, off_y)

        cur_x, cur_y = dx, dy
        min_allowed_x = self.margin - r_poly.bounds[0]
        min_allowed_y = self.margin - r_poly.bounds[1]

        # Multi-scale sliding along -X, then -Y (5.0mm -> 1.0mm -> 0.2mm)
        step_sizes = [5.0, 1.0, 0.2]

        for _ in range(2):
            # 1. Slide Left (-X)
            for step in step_sizes:
                while cur_x - step >= min_allowed_x - 1e-4:
                    test_x = cur_x - step
                    t_buf = translate(r_buffered, test_x, cur_y)
                    if CollisionEngine.check_collision(t_buf, t_buf.bounds, spatial_index, margin_buffer=0.0):
                        break  # Narrow-phase collision: step back and stop this step size
                    cur_x = test_x

            # 2. Slide Down (-Y)
            for step in step_sizes:
                while cur_y - step >= min_allowed_y - 1e-4:
                    test_y = cur_y - step
                    t_buf = translate(r_buffered, cur_x, test_y)
                    if CollisionEngine.check_collision(t_buf, t_buf.bounds, spatial_index, margin_buffer=0.0):
                        break  # Narrow-phase collision: step back and stop this step size
                    cur_y = test_y

        final_poly = translate(r_poly, cur_x, cur_y)
        return cur_x, cur_y, final_poly
